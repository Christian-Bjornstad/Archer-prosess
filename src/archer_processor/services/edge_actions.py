"""Bounded display operations for the four VPM result editors."""
from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from .survey import SURVEY_LABELS, SURVEY_SCRIPT, apply_survey
from .capture_areas import CLINVAR_DEFAULT, EXAMPLES, LayoutChanged, area_slots, check_record_url

_ACTIONS = Path(__file__).with_name("edge_controls.js").read_text(encoding="utf-8")
MAX_STEPS = 6
_LABEL = re.compile(r"[\wÆØÅæøå][\w .,:()&/+'’–-]{0,69}")
BASE_ACTIONS = {"open": "Åpne", "close": "Lukk", "tab": "Fane", "wait": "Vent på"}
ACTION_NAMES = {prefix + key: title + name
                for prefix, title in [("", ""), ("off:", "Av · "), ("maybe:", "Hvis synlig · ")]
                for key, name in BASE_ACTIONS.items()}


def valid_steps(steps):
    return isinstance(steps, list) and len(steps) <= MAX_STEPS and all(
        isinstance(step, list) and len(step) == 2 and isinstance(step[0], str)
        and step[0] in ACTION_NAMES and isinstance(step[1], str)
        and _LABEL.fullmatch(step[1]) and step[1] == " ".join(step[1].split())
        for step in steps
    )


def valid_actions(actions, areas):
    if not isinstance(actions, dict):
        return False
    for db, options in actions.items():
        if (db not in EXAMPLES or not isinstance(options, dict) or set(options) - {"survey"} != {"reject", "steps"}
                or ("survey" in options and options["survey"] not in SURVEY_LABELS)
                or type(options["reject"]) is not bool or not isinstance(options["steps"], dict)):
            return False
        slots = {str(i) for i, slot in enumerate(area_slots(db), 1) if slot in areas}
        if any(k not in slots or not steps or not valid_steps(steps)
               for k, steps in options["steps"].items()):
            return False
    return True


def _run(page, url, op, data=None):
    # Page-side checks and the operation share one JS turn. Never interpret a
    # label as a selector, a URL or code, even if the profile came from a file.
    args = json.dumps([url, op, data])
    return page.evaluate(f"() => ({_ACTIONS})(...{args})")


def reject_optional(page, database):
    """An absent banner is normal. An unresolved banner must not cover evidence."""
    url = page.url
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc != urlsplit(EXAMPLES[database]).netloc:
        return False
    if database == "ClinVar" and not parsed.path.startswith("/clinvar/"):
        return False
    if database == "COSMIC" and not parsed.path.startswith("/cosmic/"):
        return False
    status = _run(page, url, "reject")
    if status == "absent":
        return False
    if status == "clicked":
        for _ in range(10):
            page.wait_for_timeout(150)
            if _run(page, url, "banner") == "absent":
                return True
    raise LayoutChanged("Informasjonskapsler må avklares i Edge.")


def run_steps(page, database, url, steps, cancelled=lambda: False):
    if not steps:
        return
    check_record_url(database, url)
    if not valid_steps(steps):
        raise ValueError("Ugyldige bildetrinn.")
    skipped = []
    for number, (command, label) in enumerate(steps, 1):
        mode, _, action = command.rpartition(":")
        if mode == "off":
            continue
        step = [action, label]
        clicked = False
        for _ in range(20):
            if cancelled():
                raise InterruptedError("Avbrutt")
            status = _run(page, url, "check" if clicked else "apply", step)
            if status == "missing" and mode == "maybe" and not clicked and page.url == url:
                skipped.append(number)
                status = "ready"
            if status == "ready":
                break
            if status not in ("missing", "clicked", "waiting"):
                break
            clicked |= status == "clicked"
            page.wait_for_timeout(150)
        if status != "ready" or page.url != url:
            raise LayoutChanged(f"Trinn {number} · {ACTION_NAMES[step[0]]} «{step[1]}» kunne ikke bekreftes.")
        if clicked:
            page.wait_for_timeout(350)
            if _run(page, url, "check", step) != "ready":
                raise LayoutChanged(f"Trinn {number} · «{step[1]}» endret seg.")

    return skipped


def install_editor(page, url, database, number, keys, steps, reject, notice="", more=False):
    from .capture_areas import SECTIONS_JS

    options = dict(url=url, source=database, number=number, keys=keys, steps=steps,
                   surveyLabels=SURVEY_LABELS, maxSteps=MAX_STEPS, reject=reject, notice=notice, more=more)
    editor = Path(__file__).with_name("edge_editor.js").read_text(encoding="utf-8")
    if not page.evaluate(f"() => ({editor})({json.dumps(options)}, {SECTIONS_JS}, {_ACTIONS}, {SURVEY_SCRIPT})"):
        raise LayoutChanged("Kunne ikke åpne redigering på eksempelsiden.")


def wait_for_editor(page, url, cancelled):
    for _ in range(3000):
        if cancelled():
            raise InterruptedError("Avbrutt")
        result = page.evaluate("""() => {
            const editor = document.getElementById("vpm-edge-editor");
            if (!editor) return {command:"missing"};
            if (!editor.answer) return null;
            const answer = editor.answer;
            editor.remove();
            return answer;
        }""")
        if result is None:
            page.wait_for_timeout(200)
            continue
        if not isinstance(result, dict) or page.url != url:
            raise LayoutChanged("Edge har forlatt eksempelsiden.")
        if result.get("command") == "cancel":
            raise InterruptedError("Avbrutt")
        if result.get("command") == "reset":
            return None
        if result.get("command") == "survey" and result.get("label") in SURVEY_LABELS:
            return result
        if result.get("command") not in ("apply", "next"):
            raise LayoutChanged("Redigeringen ble avbrutt.")
        return result
    raise InterruptedError("Redigeringen ble avsluttet etter ti minutter.")


def _check_image(page, database, url, keys, signature, number):
    from tempfile import TemporaryDirectory
    from .capture_areas import capture_selected
    from .capture_validation import validate_capture

    if page.url != url:
        raise LayoutChanged("Edge har forlatt eksempelsiden.")
    with TemporaryDirectory(prefix="vpm-example-") as directory:
        target = Path(directory) / f"test-{number}.png"
        capture_selected(page, database, keys, target, validate_capture, signature)
        return target.read_bytes()


def example_session(profile, database, areas, signatures, options, index, cancelled, *, test=False, through=None, on_preview=None, on_check=None):
    """Record one frame or exercise the complete pipeline without patient data."""
    from .capture_areas import (areas_for, prepare_example, read_sections, structure_signature,
                                valid_areas, area_clip)
    from .edge_cdp import sync_edge_cdp

    slots = area_slots(database)
    groups = areas_for(areas, database)
    if test and database == "ClinVar" and not groups:
        groups = [list(CLINVAR_DEFAULT)]
    steps = dict(options.get("steps", {}))
    reject = options.get("reject", False)
    if not (0 <= index < len(slots)) or index > len(groups):
        raise ValueError("Ugyldig bildenummer.")
    with sync_edge_cdp() as runtime:
        context = runtime.chromium.launch_persistent_context(
            str(profile), accept_downloads=False, background=False,
            viewport={"width":1440, "height":1000})
        page = context.new_page()
        reset = False
        batch = []
        reload_page = True
        while not cancelled():
            if reload_page:
                url = prepare_example(page, database, cancelled, editing=not test, reject=reject, on_check=on_check)
                if test:
                    apply_survey(page, database, options.get("survey"))
                for i, keys in enumerate(groups if test else groups[:index]):
                    if cancelled():
                        raise InterruptedError("Avbrutt")
                    try:
                        commands = steps.get(str(i + 1), [])
                        if through is not None and index == i:
                            skipped = run_steps(page, database, url, commands[:through], cancelled)
                            return "Ikke synlig · hoppet over" if through in skipped else f"Trinn {through} OK"
                        run_steps(page, database, url, commands, cancelled)
                        if test:
                            if reject:
                                reject_optional(page, database)
                            png = _check_image(page, database, url, keys, signatures.get(slots[i], ""), i+1)
                            if on_preview and not cancelled():
                                on_preview(i, png)
                    except (RuntimeError, ValueError) as exc:
                        raise LayoutChanged(f"Bilde {i + 1} · {exc}") from exc
                if test:
                    return len(groups)
            current = [] if reset else steps.get(str(index + 1), [])
            initial = [] if reset else areas.get(slots[index], [])
            notice = ""
            try:
                run_steps(page, database, url, current, cancelled)
            except LayoutChanged:
                if page.url != url:
                    raise
                current, initial = [], []
                notice = "Et trinn mangler. Velg «Start på nytt» for å ta det opp igjen."
            more = len(groups) <= index + 1 < len(slots)
            install_editor(page, url, database, index + 1, initial, current, reject, notice, more=more)
            result = wait_for_editor(page, url, cancelled)
            if result is None:
                reset = reload_page = True
                continue
            if result.get("command") == "survey":
                if batch or result.get("label") not in SURVEY_LABELS:
                    raise ValueError("Ugyldig svar på spørreundersøkelsen.")
                return {"survey": result["label"]}
            keys = result.get("keys")
            if (not valid_areas({database: keys}) or not valid_steps(result.get("steps"))
                    or type(result.get("reject")) is not bool):
                raise ValueError("Ugyldig valg i Edge.")
            if result["reject"]:
                reject_optional(page, database)
            apply_survey(page, database, options.get("survey"))
            page.evaluate("window.scrollTo(0,0)")
            page.wait_for_timeout(500)
            layout = read_sections(page)
            area_clip(layout, keys)
            signature = structure_signature(layout, keys)
            _check_image(page, database, url, keys, signature, index + 1)
            reject = result["reject"]
            batch.append((keys, signature, result["steps"], reject))
            if result["command"] == "apply":
                return batch
            if not more:
                raise ValueError("Velg et eksisterende bilde for å erstatte det.")
            groups[index:index + 1] = [keys]
            steps[str(index + 1)] = result["steps"]
            index += 1
            reset = reload_page = False
        raise InterruptedError("Avbrutt")
