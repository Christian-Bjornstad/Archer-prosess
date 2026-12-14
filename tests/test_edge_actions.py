import json
from pathlib import Path

import pytest

from archer_processor.core.models import DatabaseEvidence, VariantRecord
from archer_processor.services.browser_review import BrowserReviewService
from archer_processor.services.settings import AppSettings
from archer_processor.services.source_profiles import decode_profile, encode_profile

AREAS = {"ClinVar": ["#first"], "ClinVar:2": ["#second"]}
ACTIONS = {"ClinVar": {"reject": True, "steps": {"2": [["open", "Evidence"]]}}}


def variant():
    return VariantRecord(Path("demo.tsv"), 1, "PRIVATE", "GENE", "NM_111.1:c.10dup",
                         genomic_location="chr17:1000", ref_allele="G", alt_allele="GG")


def test_actions_and_search_order_survive_restart_export_and_workers(tmp_path, qt_app):
    from archer_processor.gui.app import BrowserReviewWorker, DatabaseWorker
    prefs = {"ClinVar:dup":"transcript", "ClinVar:dup:next":"gene_cdna"}
    settings = AppSettings(capture_areas=AREAS, edge_actions=ACTIONS, search_preferences=prefs)
    settings.save()
    loaded = AppSettings.load()
    assert loaded.edge_actions == ACTIONS
    data = encode_profile(prefs, AREAS, {}, loaded.edge_actions)
    assert decode_profile(data) == (prefs, AREAS, {}, ACTIONS)
    assert "PRIVATE" not in data and "password" not in data
    common = dict(variants=[variant()], settings=loaded, artifact_root=tmp_path)
    a = DatabaseWorker(api_databases=[], browser_databases=["ClinVar"], **common)
    b = BrowserReviewWorker(databases=["ClinVar"], **common)
    for service in (a._browser_service(), b._build_service()):
        assert service.edge_actions == ACTIONS
        assert service.query_plan("ClinVar", variant())[:2] == ["NM_111.1:c.10dup", "GENE c.10dup"]


@pytest.mark.parametrize("bad", [
    {"ClinVar":{"reject": "true", "steps":{}}},
    {"MTBP":{"reject": True, "steps":{}}},
    {"ClinVar":{"reject": False, "steps":{"3":[["open","More"]]}}},
    {"ClinVar":{"reject": False, "steps":{"1":[["click","Delete"]]}}},
    {"ClinVar":{"reject": False, "steps":{"1":[["tab","<script>"]]}}},
    {"ClinVar":{"reject": False, "steps":{"1":[["open","More"]]*9}}},
    {"ClinVar":{"reject": True, "steps":{}, "url":"https://invalid.example"}},
    {"ClinVar":{"reject": True, "steps":{"1":[{"label":"tab"}]}}},
])
def test_rules_reject_untrusted_or_unbound_operations(bad):
    with pytest.raises(ValueError):
        BrowserReviewService(capture_areas=AREAS, edge_actions=bad)
    with pytest.raises(ValueError):
        encode_profile({}, AREAS, {}, bad)


def test_action_source_reset_and_renumbering(qt_app):
    from archer_processor.gui.widgets.search_plan import SearchPlanDialog
    dialog = SearchPlanDialog(AppSettings(capture_areas=AREAS, edge_actions=ACTIONS), [variant()], {})
    assert dialog.reject_box.isChecked()
    dialog.remove_slot()
    assert dialog.actions["ClinVar"]["steps"] == {"1":[["open", "Evidence"]]}
    assert "Evidence" in dialog.steps_info.text()
    dialog.clear_area()
    assert dialog.actions["ClinVar"] == {"reject":True, "steps":{}}
    dialog.reset_source()
    assert not dialog.actions
    assert ACTIONS["ClinVar"]["steps"]["2"]
    dialog.reject()


def test_second_choice_in_editor_and_reset(qt_app):
    from archer_processor.gui.widgets.search_plan import SearchPlanDialog
    dialog = SearchPlanDialog(AppSettings(), [variant()], {})
    dialog.choice.setCurrentIndex(dialog.choice.findData("transcript"))
    dialog.next_choice.setCurrentIndex(dialog.next_choice.findData("gene_cdna"))
    assert dialog.plan.toPlainText().splitlines()[1] == "2. GENE c.10dup"
    dialog.save()
    saved = AppSettings.load()
    assert saved.search_preferences["ClinVar:dup:next"] == "gene_cdna"
    dialog = SearchPlanDialog(saved, [variant()], {})
    assert dialog.next_choice.currentData() == "gene_cdna"
    dialog.reset_source()
    assert not dialog.preferences
    dialog.reject()


def test_stale_button_stops_before_screenshot_and_preserves_retry(tmp_path):
    class Page:
        url = "https://www.ncbi.nlm.nih.gov/clinvar/variation/123/"
        def evaluate(self, script):
            return "ambiguous"
        def wait_for_timeout(self, ms):
            pass
    prefs = {"ClinVar": {"reject":False,"steps":{"1":[["open","Evidence"]]}}}
    service = BrowserReviewService(capture_areas=AREAS, edge_actions=prefs)
    result = service._capture_chosen_area(Page(), variant(),
        DatabaseEvidence("ClinVar","found",url=Page.url), tmp_path)
    assert result.status == "partial_capture"
    assert result.raw["layout_warning"] and "Evidence" in result.summary
    assert not list(tmp_path.iterdir())


def wait_editor(qt_app, dialog):
    import time
    end = time.monotonic() + 5
    while dialog.worker and time.monotonic() < end:
        qt_app.processEvents()
        time.sleep(.01)
    assert dialog.worker is None


def test_edit_multiple_in_one_session_test_save_reopen(qt_app, monkeypatch):
    from archer_processor.gui.widgets import search_plan as ui
    calls = []
    def fake(profile, db, areas, signatures, options, index, cancelled, *, test, on_preview, on_check):
        calls.append((db, test, index))
        on_check(True)
        on_check(False)
        if test:
            assert areas == AREAS and options == ACTIONS[db]
            return 2
        return [(["#first"], "a"*64, [], True), (["#second"], "b"*64, [["open", "Evidence"]], True)]
    monkeypatch.setattr(ui, "example_session", fake)
    settings = AppSettings(clinvar_api_key="", franklin_email="test", franklin_password="test-only")
    dialog = ui.SearchPlanDialog(settings, [variant()], {})
    assert not dialog.test_button.isHidden()
    assert dialog.slot_choice.currentIndex() == 0
    dialog.pick_button.click()
    wait_editor(qt_app, dialog)
    assert dialog.slot_choice.currentIndex() == 1 and dialog.save_button.isEnabled()
    assert not settings.edge_actions and not settings.capture_areas
    dialog.test_button.click()
    wait_editor(qt_app, dialog)
    assert "2 av 2" in dialog.capture_info.text() and len(calls) == 2
    monkeypatch.setattr("archer_processor.services.credentials.save_password",
                        lambda *a: pytest.fail("Editing pictures must not update saved passwords"))
    dialog.save_button.click()
    saved = AppSettings.load()
    assert saved.edge_actions == ACTIONS and saved.capture_areas == AREAS
    assert saved.capture_signatures == {"ClinVar":"a"*64, "ClinVar:2":"b"*64}
    assert "test-only" not in saved.config_path().read_text()
    again = ui.SearchPlanDialog(saved, [variant()], {})
    again.slot_choice.setCurrentIndex(1)
    assert "Evidence" in again.steps_info.text() and again.reject_box.isChecked()
    again.reject()


def test_action_sequence_executes_once_and_stops_on_navigation():
    from archer_processor.services.edge_actions import run_steps, reject_optional
    from archer_processor.services.capture_areas import LayoutChanged
    class Page:
        url = "https://www.ncbi.nlm.nih.gov/clinvar/variation/123/"
        def __init__(self):
            self.responses = iter(["clicked", "absent", "clicked", "waiting", "ready", "ready", "navigated"])
            self.calls = []
        def evaluate(self, script):
            self.calls.append(script.split("...")[-1])
            return next(self.responses)
        def wait_for_timeout(self, ms):
            pass
    page = Page()
    assert reject_optional(page,"ClinVar")
    run_steps(page,"ClinVar",page.url,[["open","Evidence"]])
    assert sum('"apply"' in call for call in page.calls) == 1
    with pytest.raises(LayoutChanged):
        run_steps(page,"ClinVar",page.url,[["tab","Summary"]])
    page.url = "https://unrelated.example/clinvar/variation/123/"
    assert not reject_optional(page, "ClinVar")


def test_legacy_settings_and_damaged_actions():
    path = AppSettings.config_path()
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(dict(capture_areas=AREAS)))
    assert AppSettings.load().capture_areas == AREAS
    path.write_text(json.dumps(dict(capture_areas=AREAS, edge_actions={"ClinVar":{"steps": "bad"}})))
    loaded = AppSettings.load()
    assert loaded.load_warnings and not loaded.capture_areas and not loaded.edge_actions


def test_live_batch_uses_one_navigation_and_tests_both_images(monkeypatch, tmp_path):
    from contextlib import contextmanager
    from archer_processor.services import edge_actions as engine, capture_areas, edge_cdp

    class Browser:
        url = capture_areas.EXAMPLES["ClinVar"]
        def launch_persistent_context(self,*a,**k):
            return self
        def new_page(self):
            return self
        def evaluate(self, script):
            return None
        def wait_for_timeout(self, ms):
            pass
    @contextmanager
    def runtime():
        b = Browser()
        b.chromium = b
        yield b
    visits, checked = [], []
    def load(page,*a,**kw):
        visits.append(page.url)
        return page.url
    results = iter([dict(command=command,keys=[key],steps=[],reject=False)
                    for command,key in [("next","#first"),("apply","#second")]])
    layout = dict(boxes={k:dict(x=20,y=10,width=400,height=200) for k in ("#first","#second")})
    monkeypatch.setattr(edge_cdp, "sync_edge_cdp", runtime)
    monkeypatch.setattr(capture_areas, "prepare_example", load)
    monkeypatch.setattr(capture_areas, "read_sections", lambda page:layout)
    monkeypatch.setattr(engine, "install_editor",lambda *a,**kw:None)
    monkeypatch.setattr(engine, "wait_for_editor",lambda *a:next(results))
    monkeypatch.setattr(engine, "_check_image",lambda *args:checked.append(args[-1]))
    batch = engine.example_session(tmp_path,"ClinVar",{},{},{},0,lambda:False)
    assert [frame[0] for frame in batch] == [["#first"],["#second"]]
    assert len(visits) == 1 and checked == [1,2]

    defaults = {}
    frames = []
    monkeypatch.setattr(engine, "_check_image", lambda *args: frames.append(args[3]))
    assert engine.example_session(tmp_path, "ClinVar", defaults, {}, {}, 0, lambda: False, test=True) == 1
    assert frames == [["div.functions-container", "#germline-somatic-info"]]
    assert not defaults


def test_cancelled_editor_never_updates_existing_choice(qt_app, monkeypatch):
    import time
    from archer_processor.gui.widgets import search_plan as ui
    def fake(profile, db, areas, signatures, options, index, cancelled, **kwargs):
        for _ in range(40):
            if cancelled():
                break
            time.sleep(.005)
        return [(["#new"], "a"*64, [], False)]
    monkeypatch.setattr(ui, "example_session", fake)
    dialog = ui.SearchPlanDialog(AppSettings(capture_areas=AREAS, edge_actions=ACTIONS), [variant()], {})
    dialog.pick_button.click()
    assert not dialog.save_button.isEnabled() and not dialog.database.isEnabled()
    dialog.pick_button.click()
    wait_editor(qt_app, dialog)
    assert dialog.actions == ACTIONS and dialog.areas == AREAS
    assert dialog.database.isEnabled() and not dialog.save_button.isEnabled()
    dialog.reject()


def test_custom_steps_run_between_images_and_do_not_leak_to_next_source(tmp_path, monkeypatch):
    from archer_processor.services import browser_review as browser
    calls = []
    def capture(page, db, keys, path, *args):
        calls.append((db, keys[0]))
    monkeypatch.setattr(browser, "capture_selected", capture)
    class Page:
        url = "https://www.ncbi.nlm.nih.gov/clinvar/variation/123/"
        def evaluate(self, script):
            if '"reject"' in script.split("...")[-1]:
                calls.append("cookies")
                return "absent"
            calls.append("step")
            return "ready"
    service = BrowserReviewService(capture_areas={**AREAS, "Franklin":["#other"]}, edge_actions=ACTIONS)
    for db in ("ClinVar", "Franklin"):
        page = Page()
        if db == "Franklin":
            page.url = "https://franklin.genoox.com/clinical-db/variant/snpTumor/chr17-1000-G-GG"
        item = service._capture_chosen_area(page, variant(), DatabaseEvidence(db,"found",url=page.url), tmp_path)
        assert item.status == "found"
    assert calls == ["cookies", ("ClinVar","#first"), "step", "cookies",
                     ("ClinVar","#second"), ("Franklin","#other")]


def test_bad_secondary_and_duplicates_rejected_and_missing_method_skipped():
    for prefs in ({"ClinVar:next":"protein"}, {"Franklin":"genomic","Franklin:next":"genomic"},
                  {"OncoKB":"gene","OncoKB:next":"genomic"}):
        with pytest.raises(ValueError):
            BrowserReviewService(search_preferences=prefs)
    service = BrowserReviewService(search_preferences={"ClinVar:dup":"protein","ClinVar:dup:next":"position"})
    queries = service.query_plan("ClinVar",variant())
    assert queries[0].endswith("[chrpos37]") and len(queries) == len(set(queries))


def test_optional_disabled_wait_and_ambiguity(monkeypatch):
    from archer_processor.services import edge_actions as actions
    from archer_processor.services.capture_areas import EXAMPLES, LayoutChanged
    class Page:
        url = EXAMPLES["ClinVar"]
        def wait_for_timeout(self, ms):
            pass
    seen = []
    def run(page, url, op, step):
        seen.append(step)
        return {"open":"missing", "wait":"ready", "close":"ambiguous"}[step[0]]
    monkeypatch.setattr(actions, "_run", run)
    steps = [["off:close","Gene"], ["maybe:open","Panel"], ["wait","Evidence"]]
    actions.run_steps(Page(), "ClinVar", Page.url, steps)
    assert seen == [["open","Panel"], ["wait","Evidence"]]
    with pytest.raises(LayoutChanged):
        actions.run_steps(Page(), "ClinVar", Page.url, [["maybe:close","Gene"]])
    assert not actions.valid_steps([["maybe:click","Secret"]])


def test_step_list_edit_reorder_and_disable(qt_app):
    from archer_processor.gui.widgets.step_editor import StepEditor
    dialog = StepEditor([["open","Gene"],["tab","Summary"]], lambda *args: None)
    dialog.steps.setCurrentRow(1)
    dialog.mode.setCurrentIndex(2)
    dialog.apply_change()
    dialog.move(-1)
    assert dialog.commands() == [["off:tab","Summary"], ["open","Gene"]]
    dialog.reject()


def test_step_button_exercises_current_edits(qt_app):
    from archer_processor.gui.widgets.step_editor import StepEditor
    calls = []
    def test(commands, i, stop):
        calls.append((commands, i))
        return "OK"
    dialog = StepEditor([["open","Gene"]],test)
    dialog.field.setText("Variant")
    dialog.try_step()
    assert dialog.worker.wait(2000)
    qt_app.processEvents()
    assert calls == [([["open","Variant"]],0)]
    assert dialog.message.text() == "OK"
    dialog.reject()


def test_review_middle_frame_and_require_retest_for_shared_change(qt_app, monkeypatch, tmp_path):
    from io import BytesIO
    from PIL import Image
    from archer_processor.gui.widgets import search_plan as ui

    images = []
    for w in (430, 500, 620):
        stream = BytesIO()
        Image.new("RGB", (w, 200), "yellow").save(stream, "PNG")
        images.append(stream.getvalue())

    def fake(*args, on_preview, **kwargs):
        for i, data in enumerate(images):
            on_preview(i, data)
        return len(images)

    def inspect(review):
        review.show()
        qt_app.processEvents()
        review.buttons[1].click()
        review.zoom.click()
        assert review.image.pixmap().width() == 500
        review.hide()
        return 0

    monkeypatch.setattr(ui, "example_session", fake)
    monkeypatch.setattr(ui.ImageReview, "exec", inspect)
    dialog = ui.SearchPlanDialog(AppSettings(setup_folder=str(tmp_path), capture_areas=AREAS), [variant()], {})
    dialog.slot_choice.setCurrentIndex(2)
    dialog.apply_area(["#third"])
    dialog.test_button.click()
    wait_editor(qt_app, dialog)
    assert dialog.slot_choice.currentIndex() == 1 and dialog.images == images
    assert dialog.tested["ClinVar"] == dialog.image_settings("ClinVar")
    dialog.apply_area(["#changed"])
    assert not dialog.images and dialog.review_btn.isHidden()
    assert dialog.areas == {"ClinVar":["#first"], "ClinVar:2":["#changed"], "ClinVar:3":["#third"]}
    warnings = []
    monkeypatch.setattr(ui.QMessageBox, "information", lambda *args: warnings.append(args[-1]))
    dialog.save()
    assert warnings and "ClinVar" in warnings[0]
    dialog.reject()


def test_example_dialogs_fit_reduced_work_area(qt_app, monkeypatch):
    from types import SimpleNamespace
    from PyQt6.QtCore import QRect
    from PyQt6.QtWidgets import QWidget
    from archer_processor.gui.widgets.search_plan import SearchPlanDialog

    parent = QWidget()
    desktop = QRect(0, 0, 1152, 565)
    monkeypatch.setattr(parent, "screen", lambda: SimpleNamespace(availableGeometry=lambda: desktop))
    dialog = SearchPlanDialog(AppSettings(capture_areas=AREAS), [variant()], {}, parent)
    dialog.move(-2000, 540)
    dialog.show()
    qt_app.processEvents()
    assert desktop.contains(dialog.frameGeometry())
    assert dialog.save_button.isVisible() and dialog.test_button.isVisible()
    dialog.reject()
