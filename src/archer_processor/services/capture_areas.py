"""Select stable, visible page sections from fixed public examples in Edge."""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from .browser_popups import dismiss_known_overlays
from .capture_validation import CaptureValidation, IncompleteCaptureError


EXAMPLES = {
    "ClinVar": "https://www.ncbi.nlm.nih.gov/clinvar/variation/12374/",
    "OncoKB": "https://www.oncokb.org/gene/BRAF/somatic/V600E",
}

# No user-provided selector or script ever reaches Edge. Only compare keys
# against the list produced by this same fixed script on each result page.
_KEY = re.compile(r"(?:#|(?:div|section|article|aside|table|header|main|figure|h[1-4])\.)[A-Za-z][A-Za-z0-9_-]{1,79}")
SECTIONS_JS = r"""() => {
  const root = document.documentElement;
  const boxes = [];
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
    for (const key of keys) {
      boxes.push({key, x:r.x, y:r.y, width:r.width, height:r.height});
    }
  }
  return {width:root.scrollWidth, height:root.scrollHeight, boxes};
}"""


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


def check_record_url(database: str, url: str) -> None:
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.netloc != urlsplit(EXAMPLES[database]).netloc
            or not parsed.path.startswith(("/clinvar/variation/",) if database == "ClinVar"
                                          else ("/gene/", "/hgvsg/"))):
        raise ValueError("Edge viser ikke en resultatside fra valgt kilde.")


def read_sections(page: Any) -> dict:
    layout = page.evaluate(SECTIONS_JS)
    counts: dict[str, int] = {}
    for box in layout["boxes"]:
        key = box["key"]
        counts[key] = counts.get(key, 0) + 1
    return {
        "width": layout["width"], "height": layout["height"],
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
                     validator: Callable[[Path], CaptureValidation]) -> None:
    url = page.url
    check_record_url(database, url)
    clip = area_clip(read_sections(page), keys)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".pending.png")
    try:
        page.screenshot(path=str(temporary), clip=clip)
        if page.url != url or area_clip(read_sections(page), keys) != clip:
            raise ValueError("Innholdet flyttet seg under opptaket. Prøv igjen.")
        validation = validator(temporary)
        if not validation.valid:
            raise IncompleteCaptureError(validation)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def preview_sections(
    profile: Path, database: str, cancelled: Callable[[], bool] = lambda: False,
) -> tuple[bytes, dict]:
    """Retrieve only a fixed example. Never open a URL from a saved result."""
    from .edge_cdp import sync_edge_cdp

    with sync_edge_cdp() as runtime:
        context = runtime.chromium.launch_persistent_context(
            str(profile), accept_downloads=False, background=False,
            viewport={"width": 1440, "height": 1000},
        )
        page = context.new_page()
        page.goto(EXAMPLES[database], wait_until="domcontentloaded", timeout=30_000)
        page.bring_to_front()
        ready = r"Variation ID|VCV\d+" if database == "ClinVar" else r"Variant Overview|Oncogenicity"
        # Allow staff to complete a browser check in the visible Edge window.
        for _ in range(225):
            if cancelled():
                raise InterruptedError("Avbrutt")
            if re.search(ready, page.locator("body").inner_text(timeout=2000), re.I):
                break
            page.wait_for_timeout(400)
        else:
            raise ValueError("Fant ikke resultatet. Kontroller tilgang og innlogging i Edge.")
        if page.url.rstrip("/") != EXAMPLES[database].rstrip("/"):
            raise ValueError("Edge har forlatt eksempelsiden. Prøv på nytt.")
        dismiss_known_overlays(page)
        page.evaluate("window.scrollTo(0,0)")
        page.wait_for_timeout(600)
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
        if page.url.rstrip("/") != EXAMPLES[database].rstrip("/"):
            raise ValueError("Edge har forlatt eksempelsiden. Prøv på nytt.")
        return image, layout
