"""Exercise live editing on a local synthetic DOM using VPM's Edge adapter."""
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

from archer_processor.services.edge_actions import _run, install_editor, wait_for_editor
from archer_processor.services.edge_cdp import sync_edge_cdp
from archer_processor.services.capture_areas import read_sections, area_clip

DOCUMENT = """<!doctype html><meta charset="utf-8">
<style>body{font:22px system-ui;color:#163445;background:#f3f7f9;margin:40px}
section,details,header{width:720px;padding:22px 32px;background:white;margin:20px;border-radius:12px}
header{background:#0b2f43;color:white;font-weight:600} p{font-size:18px}
article{background:#e6f2f5;padding:20px;margin-top:20px}
#banner{position:fixed;top:8px;background:white;padding:16px;left:8px}
button{font:18px system-ui;padding:10px}</style>
<header id="heading">VPM &nbsp; / &nbsp; Lokal øvelsesside</header>
<section id="variant"><strong>GENE &nbsp; NM_999999.1:c.10dup</strong><p>Syntetisk eksempel</p></section>
<details><summary>Evidence</summary><article id="result"><strong>Resultat</strong>
<p>Innholdet blir synlig når du åpner feltet.</p></article></details>
<section id="other">Kilder<p>Denne delen skal ikke være med.</p></section>
<div role="dialog" id="banner">Informasjonskapsler
<button onclick="window.accepted=true">Godta alle</button>
<button onclick="this.parentElement.remove()">Avvis valgfrie</button></div>
<div style="margin-top:500px">
<form><button aria-expanded="false" aria-controls="other">Submit</button></form>
<button id="tab" role="tab" aria-selected="false" aria-controls="result"
 onclick="this.setAttribute('aria-selected','true')">Summary</button>
</div>"""


def button(page, name):
    page.evaluate(f'document.getElementById("vpm-edge-editor").shadowRoot.getElementById("{name}").click()')


def select(page, target):
    page.evaluate("""() => {
      const el = document.querySelector('%s'), r = el.getBoundingClientRect();
      el.dispatchEvent(new MouseEvent('click',{bubbles:true,composed:true,cancelable:true,
                                               clientX:r.x+28,clientY:r.y+24}));
    }""" % target)


def main(preview=None):
    with TemporaryDirectory() as folder, sync_edge_cdp() as runtime:
        ctx = runtime.chromium.launch_persistent_context(str(Path(folder)/"profile"),
            background=True, accept_downloads=False, viewport={"width": 1270, "height": 780})
        page = ctx.new_page()
        page.goto("data:text/html;charset=utf-8," + quote(DOCUMENT))
        url = page.url
        install_editor(page, url, "ClinVar", 1, [], [], False, more=True)
        button(page, "cookie")
        assert page.evaluate("!document.querySelector('#banner') && !window.accepted")
        button(page, "step")
        select(page, "summary")
        page.wait_for_timeout(400)
        assert page.evaluate("document.querySelector('details').open")
        select(page, "#variant")
        select(page, "#result")
        page.evaluate("document.body.insertAdjacentHTML('afterbegin', '<button id=survey>No thanks</button>')")
        page.evaluate("document.querySelector('#survey').onclick = function(){this.remove()}; true")
        button(page, "pause")
        assert page.evaluate("document.querySelector('#vpm-edge-editor').shadowRoot.getElementById('save').disabled")
        select(page, "#survey")
        assert page.evaluate("!document.querySelector('#survey')")
        button(page, "pause")
        button(page, "clear")
        button(page, "undo")
        if preview:
            page.screenshot(path=str(preview))
        button(page, "next")
        result = wait_for_editor(page, url, lambda: False)
        assert result == dict(command="next", keys=["#variant","#result"],
                              steps=[["open","Evidence"]], reject=True), result
        assert not page.evaluate("!!document.getElementById('vpm-edge-editor')")
        install_editor(page, url, "ClinVar", 2, [], [], True)
        button(page, "step")
        select(page, "#tab")
        assert page.evaluate("document.querySelector('#tab').getAttribute('aria-selected')") == "true"
        select(page, "#other")
        button(page, "save")
        result2 = wait_for_editor(page, url, lambda: False)
        assert result2 == dict(command="apply", keys=["#other"],
                               steps=[["tab","Summary"]], reject=True), result2
        page.goto(url)
        page.wait_for_timeout(400)
        assert _run(page, url, "reject") == "clicked"
        assert _run(page, url, "reject") == "absent"
        assert _run(page, url, "apply", result["steps"][0]) == "clicked"
        assert _run(page, url, "apply", result["steps"][0]) == "ready"
        assert _run(page, url, "apply", ["open","Submit"]) == "missing"
        assert _run(page, url, "apply", ["wait","Evidence"]) == "ready"
        assert _run(page, url, "apply", ["wait","Missing field"]) == "missing"
        assert _run(page, url, "apply", result2["steps"][0]) == "clicked"
        assert _run(page, url, "apply", result2["steps"][0]) == "ready"
        assert area_clip(read_sections(page), result["keys"])["height"] > 200
        page.evaluate("document.body.append(document.querySelector('details').cloneNode(true))")
        assert _run(page, url, "apply", ["close","Evidence"]) == "ambiguous"
        assert _run(page, url+"x", "apply", ["close","Evidence"]) == "navigated"
        page.evaluate("""() => {
            const dialog = document.createElement('div');
            dialog.setAttribute("role","dialog");
            dialog.textContent="Cookies";
            const b=document.createElement('button');
            b.onclick=()=>{window.accepted=true};
            b.textContent="Accept all";
            dialog.append(b);
            document.body.append(dialog);
        }""")
        assert _run(page, url, "reject") == "ambiguous"
        assert not page.evaluate("Boolean(window.accepted)")
        page.evaluate("""() => {
            const dialog=document.querySelector('[role=dialog]');
            const settings=document.createElement('button');
            settings.innerText="Manage preferences";
            settings.onclick=()=>{
                settings.remove();
                const reject=document.createElement('button');
                reject.innerText="Reject all";
                reject.onclick=()=>dialog.remove();
                setTimeout(()=>dialog.append(reject),180);
            };
            dialog.append(settings);
        }""")
        assert _run(page, url, "reject") == "clicked"
        assert _run(page, url, "banner") == "absent"
        assert not page.evaluate("Boolean(window.accepted)")
        print("PASS Edge batch editing, cookie rejection, tab and section replay, duplicate and form controls")


if __name__ == "__main__":
    main()
