"""Select stable, visible page sections from fixed public examples in Edge."""
from __future__ import annotations

import hashlib
import math
import re
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from .browser_popups import dismiss_known_overlays
from .capture_validation import CaptureValidation, IncompleteCaptureError


EXAMPLES = {
    "Franklin": "https://franklin.genoox.com/clinical-db/variant/snpTumor/chr17-7578406-C-T",
    "COSMIC": "https://cancer.sanger.ac.uk/cosmic/search?q=COSM476",
    "ClinVar": "https://www.ncbi.nlm.nih.gov/clinvar/variation/12374/",
    "OncoKB": "https://www.oncokb.org/gene/BRAF/somatic/V600E",
}

# No user-provided selector or script ever reaches Edge. Only compare keys
# against the list produced by this same fixed script on each result page.
_KEY = re.compile(r"(?:#|(?:div|section|article|aside|table|header|main|figure|h[1-4])\.)[A-Za-z][A-Za-z0-9_-]{1,79}")
SECTIONS_JS = r"""(readRecord = true) => {
  const root = document.documentElement;
  const boxes = [];
  const obstacles = [];
  const clinvar = location.hostname === "www.ncbi.nlm.nih.gov" &&
                  location.pathname.startsWith("/clinvar/variation/");
  if (clinvar) {
    // Keep the source text intact, including long HGVS names in narrow windows.
    const title = document.querySelector('main div.functions-container > h2.blue-box');
    if (title && !document.getElementById('vpm-clinvar-wrap')) {
      const style = document.createElement('style');
      style.id = 'vpm-clinvar-wrap';
      style.textContent = `main div.functions-container > h2.blue-box {
        white-space: normal !important; overflow-wrap: anywhere !important;
        height: auto !important; max-height: none !important;
      }`;
      document.head.append(style);
    }
    if (readRecord) {
      // The floating table of contents can slide over the right edge when
      // Chromium temporarily switches to full-document capture.
      const toc = document.querySelector('main > #sidetoc');
      if (toc) toc.style.setProperty('visibility', 'hidden', 'important');
      for (const node of document.querySelectorAll('dialog,[role=dialog],[aria-modal=true],div,aside,header,iframe,section')) {
        const css = getComputedStyle(node);
        if (!node.matches('dialog[open],[role=dialog],[aria-modal=true]') &&
            !['fixed','sticky'].includes(css.position)) continue;
        const r = node.getBoundingClientRect();
        if (r.width >= 80 && r.height >= 24 && css.visibility === 'visible' && css.opacity !== '0')
          obstacles.push(r.toJSON());
      }
      if (title && (title.scrollWidth > title.clientWidth + 1 || title.scrollHeight > title.clientHeight + 1))
        obstacles.push(title.getBoundingClientRect().toJSON());
    }
  }
  const token = /^[a-z][a-z0-9_-]{1,79}$/i;
  for (const node of document.querySelectorAll('div,section,article,aside,table,header,main,figure,h1,h2,h3,h4')) {
    if (node.closest('nav,footer,[role=dialog],[hidden],[aria-hidden=true]')) continue;
    const r = node.getBoundingClientRect();
    if (r.width < 120 || r.height < 22 || r.height > 4400) continue;
    const style = getComputedStyle(node);
    if (style.visibility !== 'visible' || style.opacity === '0' || style.position === 'fixed') continue;
    const name = node.tagName.toLowerCase();
    const keys = Array.from(node.classList).filter(c => token.test(c)).map(c => name+'.'+c);
    if (token.test(node.id)) keys.unshift('#'+node.id);
    const heading = node.querySelector('h1,h2,h3,h4')?.textContent.trim();
    if (name === 'section' && ['Overview','Tissue distribution','Samples'].includes(heading)) {
      keys.unshift('section.vpm-' + heading.replaceAll(' ', '-'));
    }
    const kind = [name, node.getAttribute('role') || '', node.closest('main,article,aside')?.tagName || '',
                  ...['table','h1,h2,h3,h4','canvas,svg'].map(q => Number(!!node.querySelector(q)))].join(':');
    for (const key of keys) {
      boxes.push({key, kind, x:r.x, y:r.y, width:r.width, height:r.height});
    }
  }
  const record = readRecord && location.hostname === "www.ncbi.nlm.nih.gov"
    ? document.body.innerText.match(/\bVariation ID\s*:?\s*(\d+)\b/i)?.[1] : null;
  return {width:root.scrollWidth, height:root.scrollHeight, boxes, record, obstacles};
}"""


CLINVAR_DEFAULT = ("div.functions-container", "#germline-somatic-info")
MAX_AREAS = 5


def area_slots(database: str) -> list[str]:
    # Preserve the original setting for the first picture.
    return [database, *(f"{database}:{i}" for i in range(2, MAX_AREAS + 1))]


def areas_for(values: dict[str, list[str]], database: str) -> list[list[str]]:
    return [values[key] for key in area_slots(database) if key in values]


def valid_areas(values: object) -> bool:
    if not isinstance(values, dict):
        return False
    expected = set()
    for db in EXAMPLES:
        groups = areas_for(values, db)
        expected.update(area_slots(db)[:len(groups)])
    return values.keys() == expected and all(
        isinstance(keys, list) and 1 <= len(keys) <= 2
        and all(isinstance(k, str) and _KEY.fullmatch(k) for k in keys)
        and len(set(keys)) == len(keys)
        for keys in values.values()
    )


def valid_signatures(values, areas):
    return isinstance(values, dict) and all(
        key in areas and isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)
        for key, value in values.items()
    )


def structure_signature(layout, keys):
    # Ignore coordinates, text, patient data and dynamically generated content.
    parts = [key + ":" + layout["boxes"][key].get("kind", "") for key in keys]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


class LayoutChanged(ValueError):
    pass


def check_record_url(database: str, url: str) -> None:
    parsed = urlsplit(url)
    paths = {
        "ClinVar": ("/clinvar/variation/",),
        "OncoKB": ("/gene/", "/hgvsg/"),
        "Franklin": ("/clinical-db/variant/snpTumor/", "/clinical-db/variant/snp/"),
        "COSMIC": ("/cosmic/mutation/overview",),
    }
    if (parsed.scheme != "https" or parsed.netloc != urlsplit(EXAMPLES[database]).netloc
            or not parsed.path.startswith(paths[database])):
        raise ValueError("Edge viser ikke en resultatside fra valgt kilde.")


def read_sections(page: Any) -> dict:
    layout = page.evaluate(SECTIONS_JS)
    counts: dict[str, int] = {}
    for box in layout["boxes"]:
        key = box["key"]
        counts[key] = counts.get(key, 0) + 1
    return {
        "obstacles": layout.get("obstacles", []),
        "width": layout["width"], "height": layout["height"], "record": layout.get("record"),
        "boxes": {b["key"]: b for b in layout["boxes"]
                  if counts[b["key"]] == 1 and _KEY.fullmatch(b["key"])},
    }


def area_clip(layout: dict, keys: list[str]) -> dict[str, float]:
    try:
        boxes = [layout["boxes"][key] for key in keys]
    except KeyError as exc:
        raise ValueError("En valgt boks mangler eller finnes flere ganger. Velg utsnitt på nytt.") from exc
    if len(boxes) == 2 and boxes[0]["y"] > boxes[1]["y"]:
        raise ValueError("Boksene har endret rekkefølge. Velg den øverste først.")
    left = min(b["x"] for b in boxes)
    top = min(b["y"] for b in boxes)
    right = max(b["x"] + b["width"] for b in boxes)
    bottom = max(b["y"] + b["height"] for b in boxes)
    width, height = right - left, bottom - top
    if not (all(math.isfinite(v) for v in (left, top, width, height))
            and 200 <= width <= 3000 and 80 <= height <= 4400):
        raise ValueError("Utsnittet er for lite eller for stort. Velg et tydelig felt med innhold.")
    return dict(x=left, y=top, width=width, height=height)


def capture_selected(page: Any, database: str, keys: list[str], path: Path,
                     validator: Callable[[Path], CaptureValidation], signature: str = "") -> None:
    url = page.url
    check_record_url(database, url)

    def checked_clip():
        if page.url != url:
            raise LayoutChanged("Resultatsiden er endret.")
        layout = read_sections(page)
        if database == "ClinVar" and layout.get("record"):
            expected = urlsplit(url).path.rstrip("/").split("/")[-1]
            if expected.isdecimal() and layout["record"] != expected:
                raise LayoutChanged("ClinVar viser en annen variant enn adressen.")
        try:
            box = area_clip(layout, keys)
        except ValueError as exc:
            raise LayoutChanged(str(exc)) from exc
        if signature and structure_signature(layout, keys) != signature:
            raise LayoutChanged("Oppbygningen av utsnittet er endret. Kontroller boksene på nytt.")
        if database == "ClinVar":
            for other in layout["obstacles"]:
                if (other["x"] < box["x"] + box["width"] and box["x"] < other["x"] + other["width"]
                        and other["y"] < box["y"] + box["height"] and box["y"] < other["y"] + other["height"]):
                    return None
        return box

    clip = checked_clip()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".pending.png")
    try:
        delay = 750
        for attempt in range(3):
            if attempt:
                page.wait_for_timeout(delay)
                clip = checked_clip()
            if clip is None:
                if attempt == 2 or not hasattr(page, "wait_for_timeout"):
                    raise LayoutChanged("ClinVar-utsnittet er dekket eller navnet er avkortet. Kontroller i Edge.")
                continue
            if attempt:
                page.wait_for_timeout(300)
                if checked_clip() != clip:
                    continue
            temporary.unlink(missing_ok=True)
            page.screenshot(path=str(temporary), clip=clip)
            if checked_clip() != clip:
                if not hasattr(page, "wait_for_timeout"):
                    raise LayoutChanged("Innholdet flyttet seg under opptaket.")
                delay = 750
                continue
            validation = validator(temporary)
            if validation.valid:
                break
            if validation.reason != "low_content" or attempt == 2 or not hasattr(page, "wait_for_timeout"):
                raise IncompleteCaptureError(validation)
            delay = 1500
        else:
            raise LayoutChanged("Innholdet flyttet seg under opptaket. Prøv igjen.")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def preview_sections(
    profile: Path, database: str, cancelled: Callable[[], bool] = lambda: False, *, reject=False, on_check=None, survey=None,
) -> tuple[bytes, dict]:
    """Retrieve only a fixed example. Never open a URL from a saved result."""
    from .edge_cdp import sync_edge_cdp

    with sync_edge_cdp() as runtime:
        context = runtime.chromium.launch_persistent_context(
            str(profile), accept_downloads=False, background=False,
            viewport={"width": 1440, "height": 1000},
        )
        page = context.new_page()
        expected_url = prepare_example(page, database, cancelled, reject=reject, on_check=on_check)
        from .survey import apply_survey
        apply_survey(page, database, survey)
        layout = read_sections(page)
        # Keep the preview in memory and bound its size even on very long pages.
        layout["width"] = min(layout["width"], 2400)
        layout["height"] = min(layout["height"], 8000)
        layout["boxes"] = {k: b for k, b in layout["boxes"].items()
                           if b["x"] >= 0 and b["y"] >= 0
                           and b["x"] + b["width"] <= layout["width"] + 1
                           and b["y"] + b["height"] <= layout["height"] + 1}
        if not layout["boxes"]:
            raise ValueError("Ingen entydige bokser ble funnet på eksempelsiden.")
        image = page.preview_png(layout["width"], layout["height"])
        if page.url.rstrip("/") != expected_url.rstrip("/"):
            raise ValueError("Edge har forlatt eksempelsiden. Prøv på nytt.")
        return image, layout


def prepare_example(page, database, cancelled, *, editing=False, reject=False, on_check=None):
    """The same fixed example and view for live editing and test playback."""
    from .edge_actions import reject_optional

    page.goto(EXAMPLES[database], wait_until="domcontentloaded", timeout=30_000)
    page.bring_to_front()
    if reject:
        reject_optional(page, database)
    ready = {
        "ClinVar": r"Variation ID|VCV\d+", "OncoKB": r"Variant Overview|Oncogenicity",
        "Franklin": r"Suggested classification|Somatic Clinical Evidence", "COSMIC": r"\bCOSM476\b",
    }[database]
    if database == "COSMIC":
        from .browser_review import BrowserReviewService
        from archer_processor.core.models import VariantRecord
        service = BrowserReviewService(stop_requested=cancelled, navigation_timeout_ms=15000)
        example = VariantRecord(Path("example.tsv"), 1, "Example", "BRAF", "", cosmic_id="COSM476")
        service._resolve_cosmic_mutation_page(page, example)
        cosmic_url = page.url
        check_record_url(database, cosmic_url)
        # Do not require the old Overview and Tissue headings to edit their replacements.
        service._cosmic_section(page, "Samples").locator("input[type='search']").wait_for(
            state="visible", timeout=15000
        )
        section = service._cosmic_section(page, "Samples")
        section.locator("input[type='search']").fill("lymphoid")
        page.wait_for_timeout(1200)
    # Keep the same tab open. A verification page can quote the requested VCV.
    polls = 225
    waiting = False
    while polls:
        if cancelled():
            raise InterruptedError("Avbrutt")
        if database == "ClinVar":
            checking = page.evaluate("/recaptcha/i.test(document.title)") is True
            if checking != waiting:
                waiting = checking
                if on_check:
                    on_check(waiting)
            if checking:
                page.wait_for_timeout(400)
                continue
        polls -= 1
        if re.search(ready, page.locator("body").inner_text(timeout=2000), re.I):
            break
        page.wait_for_timeout(400)
    else:
        raise ValueError(f"{database} · Eksempelsiden ble ikke klar. Kontroller siden i Edge.")
    check_record_url(database, page.url)
    if database == "Franklin":
        from .browser_review import BrowserReviewService
        if urlsplit(page.url).path.rstrip("/") != urlsplit(EXAMPLES[database]).path.rstrip("/"):
            raise ValueError("Franklin har forlatt eksempelsiden.")
        BrowserReviewService().prepare_franklin_area(page)
        check_record_url(database, page.url)
        if urlsplit(page.url).path.rstrip("/") != urlsplit(EXAMPLES[database]).path.rstrip("/"):
            raise ValueError("Franklin har forlatt eksempelsiden.")
    expected_url = EXAMPLES[database]
    if database == "COSMIC":
        expected_url = cosmic_url
    elif database == "Franklin":
        expected_url = page.url
    if page.url.rstrip("/") != expected_url.rstrip("/"):
        raise ValueError("Edge har forlatt eksempelsiden. Prøv på nytt.")
    if reject:
        reject_optional(page, database)
    elif not editing:
        dismiss_known_overlays(page)
    if database == "ClinVar" and editing:
        page.evaluate(f"() => ({SECTIONS_JS})(false)")
    page.evaluate("window.scrollTo(0,0)")
    page.wait_for_timeout(600)
    return page.url
