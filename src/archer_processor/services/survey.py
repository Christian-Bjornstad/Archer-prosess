"""A source-specific survey opt-out. Never save page content or arbitrary selectors."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote, urlsplit

from .capture_areas import EXAMPLES, LayoutChanged

SURVEY_LABELS = ("No thanks", "Maybe later", "Not now", "Nei takk", "Kanskje senere", "Ikke nå")
SURVEY_SCRIPT = Path(__file__).with_name("survey.js").read_text(encoding="utf-8")
_PATHS = {"ClinVar": ("/clinvar/",), "COSMIC": ("/cosmic/",),
          "OncoKB": ("/gene/", "/hgvsg/"), "Franklin": ("/clinical-db/variant/",)}


def _operate(page, url, label, check_only=False):
    args = json.dumps([url, label, check_only])
    return page.evaluate(f"() => ({SURVEY_SCRIPT})(...{args})")


def dismiss_survey(page, database, label, *, check_only=False):
    if not label:
        return False
    if database not in EXAMPLES or label not in SURVEY_LABELS:
        raise ValueError("Ugyldig regel for spørreundersøkelse.")
    url = page.url
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.netloc != urlsplit(EXAMPLES[database]).netloc
            or not parsed.path.startswith(_PATHS[database])):
        return False
    result = _operate(page, url, label, check_only)
    if result == "absent":
        return False
    if result == "clicked":
        for _ in range(10):
            page.wait_for_timeout(150)
            state = _operate(page, url, label, True)
            if state == "absent":
                return True
            if state == "navigated":
                break
    raise LayoutChanged(f"Kontroller spørreundersøkelsen i Edge. Kunne ikke bekrefte «{label}».")


def apply_survey(page, database, label):
    if not label:
        return
    # Repeat at capture time for delayed dialogs and later subpages.
    page.survey_rule = (database, label)
    dismiss_survey(page, database, label)


def try_survey(label, cancelled):
    """Run the same matcher in a disposable Edge window, without a database login."""
    from .edge_cdp import sync_edge_cdp

    if label not in SURVEY_LABELS:
        raise ValueError("Velg en knapp for spørreundersøkelsen.")
    html = """<!doctype html><meta charset=utf-8><title>VPM – Øvelsesside</title>
    <style>body{margin:6%;font:20px system-ui;color:#15364b;background:#eef4f8}
    dialog{top:24%;border:1px solid #adbfcd;border-radius:14px;padding:32px;background:white;
    box-shadow:0 10px 30px #1233;color:inherit}button{padding:12px 25px;border-radius:7px;
    font:600 18px system-ui;color:#12394c;background:white;border:1px solid #abc;margin-right:12px}
    h2{margin-top:0}strong{color:#007859}</style>
    <b>VPM / Øvelsesside</b><p id=state>Venter på spørreundersøkelsen …</p>
    <dialog open><h2>Spørreundersøkelse</h2><p>Vil du fortelle oss om besøket ditt?</p>
    <button onclick="this.parentNode.close();document.querySelector('strong').textContent='Valgt: '+this.innerText">
    LABEL</button><button disabled>Start undersøkelsen</button></dialog><strong></strong>""".replace("LABEL", label)
    with TemporaryDirectory() as folder, sync_edge_cdp() as runtime:
        context = runtime.chromium.launch_persistent_context(
            folder, accept_downloads=False, background=False, viewport={"width": 960, "height": 600})
        page = context.new_page()
        url = "data:text/html;charset=utf-8," + quote(html)
        page.goto(url)
        page.bring_to_front()
        def wait():
            for _ in range(10):
                if cancelled():
                    raise InterruptedError("Avbrutt")
                page.wait_for_timeout(150)
        wait()
        if (_operate(page, url, label) != "clicked" or _operate(page, url, label, True) != "absent"
                or page.evaluate("document.querySelector('strong').innerText") != "Valgt: " + label):
            raise LayoutChanged("Kunne ikke bekrefte valget på øvelsessiden.")
        page.evaluate("document.getElementById('state').textContent='Spørreundersøkelsen er lukket.'")
        wait()
