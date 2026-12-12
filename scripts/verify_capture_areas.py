"""Reproduce a moving section in real Edge, entirely offline."""
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

from PIL import Image

from archer_processor.services.capture_areas import area_clip, read_sections, structure_signature
from archer_processor.services.edge_cdp import sync_edge_cdp


def main():
    with TemporaryDirectory(prefix="vpm-areas-") as folder, sync_edge_cdp() as runtime:
        context = runtime.chromium.launch_persistent_context(
            str(Path(folder) / "profile"), background=True, accept_downloads=False,
        )
        page = context.new_page()
        page.goto("data:text/html," + quote("""
        <body style="margin:0;height:1800px">
        <header id="title" style="width:720px;height:120px;background:teal">Synthetic record</header>
        <section class="summary" style="width:720px;height:180px;background:navy">Summary</section>
        <div id="dup" style="height:80px">A</div><div id="dup" style="height:80px">B</div>
        </body>"""))
        keys = ["#title", "section.summary"]
        layout = read_sections(page)
        assert "#dup" not in layout["boxes"]
        assert area_clip(layout, keys)["height"] == 300
        with Image.open(BytesIO(page.preview_png(layout["width"], layout["height"]))) as preview:
            assert abs(preview.width / preview.height - layout["width"] / layout["height"]) < .005
        page.evaluate("document.querySelector('section').style.marginTop = '130px'")
        clip = area_clip(read_sections(page), keys)
        assert clip["height"] == 430
        before = structure_signature(layout, keys)
        assert structure_signature(read_sections(page), keys) == before
        page.evaluate("document.querySelector('section').setAttribute('role', 'alert')")
        assert structure_signature(read_sections(page), keys) != before
        path = Path(folder) / "area.png"
        page.screenshot(path=str(path), clip=clip)
        with Image.open(path) as image:
            assert abs(image.width / image.height - 720 / 430) < .01
            assert min(image.convert("RGB").getpixel((10, image.height // 2))) > 220
            assert max(image.convert("RGB").getpixel((10, image.height - 10))) < 190
        print("PASS Edge preview, duplicate rejection and moved section crop")


if __name__ == "__main__":
    main()
