"""Exercise survey matching in Edge without visiting a database."""
import json
from tempfile import TemporaryDirectory
from urllib.parse import quote

from archer_processor.services.edge_actions import install_editor, wait_for_editor
from archer_processor.services.edge_cdp import sync_edge_cdp
from archer_processor.services.survey import SURVEY_LABELS, _operate


def main(snapshot=None):
    with TemporaryDirectory() as folder, sync_edge_cdp() as runtime:
        context = runtime.chromium.launch_persistent_context(
            folder, background=True, accept_downloads=False, viewport={"width": 980, "height": 660})
        page = context.new_page()
        page.goto("data:text/html;charset=utf-8," + quote("<!doctype html><body></body>"))
        url = page.url

        def show(html):
            page.evaluate("document.body.innerHTML=" + json.dumps(html))
            page.evaluate("""() => {
              window.clicked = 0;
              document.onclick = event => {
                window.clicked++;
                event.target.closest('dialog')?.close();
              }
            }""")

        for label in SURVEY_LABELS:
            show(f"<dialog open>Survey<button>{label}</button></dialog>")
            assert _operate(page, url, label, True) == "blocked"
            assert _operate(page, url, label) == "clicked"
            assert _operate(page, url, label) == "absent"
            assert page.evaluate("window.clicked") == 1
        button = "<button>No thanks</button>"
        for html in [
            button, "<dialog open>Sign in " + button + "</dialog>",
            "<dialog open>Survey cookies " + button + "</dialog>",
            "<dialog open>Survey " + button * 2 + "</dialog>",
            "<dialog open>Survey <form>" + button + "</form></dialog>",
            "<dialog open>Survey <button disabled>No thanks</button></dialog>",
            "<dialog open>Survey <button aria-label='Subscribe'>No thanks</button></dialog>",
            "<dialog open>Survey <a href='#'>No thanks</a></dialog>",
            "<dialog open>Survey <button>Maybe later</button></dialog>",
            "<dialog open>Survey <button>No thanks to notifications</button></dialog>",
            "<dialog open>Survey <input type=password>" + button + "</dialog>",
            "<dialog open>Survey " + button + "</dialog>" + "<div role=dialog>Survey "+button+"</div>",
        ]:
            show(html)
            assert _operate(page, url, "No thanks") in ("absent", "blocked"), html
            assert page.evaluate("window.clicked") == 0
        show("<dialog open>Please tell us about your visit<button>No, thanks!</button></dialog>")
        assert _operate(page, url + "#other", "No thanks") == "navigated"
        assert _operate(page, url, "No thanks") == "clicked"
        show("""<style>body{background:#edf3f7;color:#163445;padding:32px;font:18px system-ui}
          dialog{margin:0;top:130px;left:40px;padding:24px;border:1px solid #bcd;border-radius:12px;
          width:430px;color:#163445}button{font:16px system-ui;padding:12px 22px;border-radius:6px;
          background:white;color:#163445;border:1px solid #abc;margin-right:12px}</style>
          <b>VPM / Øvelsesside</b><dialog open><h2>Spørreundersøkelse</h2>
          <p>Vil du fortelle oss om besøket ditt?</p>
          <button>No thanks</button><button>Start undersøkelsen</button></dialog>""")
        install_editor(page, url, "ClinVar", 1, [], [], False)
        page.evaluate("document.querySelector('dialog button').click()")
        page.wait_for_timeout(350)
        assert page.evaluate("window.clicked") == 0
        if snapshot:
            page.screenshot(path=str(snapshot))
        page.evaluate("document.querySelector('#vpm-edge-editor').shadowRoot.getElementById('remember-survey').click()")
        assert page.evaluate("!!document.querySelector('#vpm-edge-editor').answer")
        result = wait_for_editor(page, url, lambda: False)
        assert result == {"command": "survey", "label": "No thanks"}
        assert _operate(page, url, result["label"]) == "clicked"
        assert page.evaluate("window.clicked") == 1
        print("PASS: six survey labels, ambiguous controls, unrelated actions and navigation")


if __name__ == "__main__":
    main()
