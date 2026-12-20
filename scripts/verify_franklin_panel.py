"""Exercise Franklin's delayed, fixed-height graph pattern in Edge without network access."""
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

from PIL import Image

from archer_processor.services.browser_review import BrowserReviewService, _FRANKLIN_PANEL
from archer_processor.services.edge_cdp import sync_edge_cdp


DOCUMENT = """<!doctype html>
<style>
body {font:20px system-ui; background:white}
.section {width:640px;height:340px}
gnx-graph-widget {display:block;height:236px}
.widget-data-column-bar {background:#006699;width:100px;height:160px;transition:height 0.6s}
.gray {background:gray;height:0}
</style>
<div class="section"><h1>Predictions</h1>
<gnx-graph-widget><div class="widget-data-column">
<div class="widget-data-column-bar gray"></div>
<div class="widget-data-column-info">Example score</div>
</div></gnx-graph-widget></div>"""


def main():
    with TemporaryDirectory() as folder, sync_edge_cdp() as runtime:
        context = runtime.chromium.launch_persistent_context(
            str(Path(folder) / "profile"), background=True, accept_downloads=False,
            viewport={"width": 1270, "height": 780},
        )
        page = context.new_page()
        page.goto("data:text/html;charset=utf-8," + quote(DOCUMENT))
        section = page.locator("div.section")
        heading = page.locator("h1")
        page.evaluate("document.querySelector('div.section').setAttribute('aria-busy','true')")
        assert section.evaluate(_FRANKLIN_PANEL) is None
        page.evaluate("document.querySelector('div.section').removeAttribute('aria-busy')")
        before = section.evaluate(_FRANKLIN_PANEL)
        assert before["pending"]
        page.evaluate("setTimeout(()=>document.querySelector('.gray').classList.remove('gray'), 5500)")
        path = Path(folder) / "panel.png"
        BrowserReviewService()._capture_franklin_panel(page, section, heading, "Predictions", page.url, path)
        after = section.evaluate(_FRANKLIN_PANEL)
        assert before["height"] == after["height"] and before["text"] == after["text"]
        assert not after["pending"]
        with Image.open(path) as image:
            colors = image.convert("RGB").getcolors(100000)
            # Edge color management and display scaling vary across workstations.
            blue = sum(count for count, (r, g, b) in colors if b > g + 25 and g > r + 25)
            assert 0.060 < blue / (image.width * image.height) < 0.075
        page.evaluate("document.querySelector('gnx-graph-widget').remove()")
        assert section.evaluate(_FRANKLIN_PANEL) is None
        page.evaluate("document.querySelector('.section').insertAdjacentHTML('beforeend','<p>No predictions available</p>')")
        assert not section.evaluate(_FRANKLIN_PANEL)["pending"]
        print("OK: busy, delayed bars, rendered pixels, heading only, explicit empty state")


if __name__ == "__main__":
    main()
