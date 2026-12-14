from types import SimpleNamespace
import json

from archer_processor.core.models import DatabaseEvidence
from archer_processor.services.source_check import check_source
from archer_processor.services.support_report import support_report, RunProgress


def test_source_check_does_not_submit_mtbp_or_query_without_access(tmp_path):
    class Review:
        def search_variants(self, variants, databases, root):
            assert variants[0].sample == "VPM-TEST"
            assert databases == ["ClinVar"]
            return {"test": [DatabaseEvidence("ClinVar","found",raw={"screenshot":str(root/"blank.png")})]}
    access = SimpleNamespace(check=lambda db: SimpleNamespace(status="login_required" if db=="Franklin" else "authenticated"))
    assert check_source(Review(),access,"MTBP") == ("Innlogget","Kun tilgang","–")
    assert check_source(Review(),access,"Franklin")[1] == "Ikke kjørt"
    assert check_source(Review(),access,"ClinVar")[2] == "Sjekk bilde"


def test_strict_anonymous_report():
    raw = {"failed_step":3,"run_retries":1,"run_seconds":3.4,"failed_frame":"SECRET",
           "url":"SECRET","layout_warning":"SECRET","screenshots":["SECRET"],"password":"SECRET"}
    evidence = {"SECRET":[DatabaseEvidence("ClinVar","partial_capture","SECRET",raw=raw),
                          DatabaseEvidence("SECRET","SECRET"),DatabaseEvidence("OncoKB","SECRET")]}
    report = support_report(evidence,5,"SECRET")
    text = json.dumps(report)
    assert "SECRET" not in text and "ClinVar" in text and "partial_capture" in text
    assert report["setup_revision"] == 5 and report["incidents"][0]["step"] == 3


def test_progress_deduplicates_and_projects_remaining_time():
    progress = RunProgress({("A","ClinVar"),("B","ClinVar"),("C","ClinVar")},0)
    progress.source("ClinVar",True,0)
    for _ in range(2):
        progress.record({"A":[DatabaseEvidence("ClinVar","found")]})
    assert "1/3" in progress.summary(10)
    assert "20 s" in progress.summary(10)
    assert "ClinVar" in progress.details(10)
    progress.source("ClinVar",False,12)
    assert "12 s" in progress.details(18)


def test_source_dialog_thread_never_receives_patient_variants(qt_app,monkeypatch):
    from archer_processor.gui.widgets import source_check as ui
    from archer_processor.services.browser_sessions import BrowserSessionStatus
    from archer_processor.gui.app import MainWindow
    w = MainWindow()
    seen = []
    def check(review, access, db, on_access):
        seen.append(db)
        on_access(BrowserSessionStatus(db,"authenticated",""))
        return "Innlogget","Kun tilgang","–"
    def run(dialog):
        dialog.start()
        assert dialog.worker.wait(2000)
        qt_app.processEvents()
        assert dialog.table.item(0,1).text()=="Innlogget"
        return 1
    monkeypatch.setattr(ui,"check_source",check)
    monkeypatch.setattr(ui.SourceCheckDialog,"exec",run)
    w._check_sources()
    assert seen==w.databases
    assert all(label.text()=="Innlogget" for label in w.session_status_labels.values())
    assert not w.evidence
    w.close()


def test_single_source_preserves_other_results(qt_app, monkeypatch):
    from archer_processor.gui.widgets import source_check as ui
    calls = []
    def check(review, access, db, on_access):
        calls.append(db)
        return "Innlogget", "Treff", "1 bilde OK"
    monkeypatch.setattr(ui, "check_source", check)
    dialog = ui.SourceCheckDialog(["Franklin", "OncoKB"], SimpleNamespace(), None)
    dialog.set_result(0, ("Innlogget", "Treff", "18 bilder OK"))
    dialog.table.setCurrentCell(1, 0)
    dialog.retry_btn.click()
    assert dialog.worker.wait(2000)
    qt_app.processEvents()
    assert calls == ["OncoKB"]
    assert dialog.table.item(0, 3).text() == "18 bilder OK"
    assert dialog.table.item(1, 3).text() == "1 bilde OK"
    dialog.reject()


def test_source_test_reports_recaptcha_on_example_even_after_public_access():
    from archer_processor.services.browser_review import CLINVAR_PROMPT
    events = []
    access = SimpleNamespace(check=lambda db: SimpleNamespace(status="public"),
                             on_verification=lambda item: events.append(item.status))

    def search(variants, databases, folder, progress):
        progress(CLINVAR_PROMPT)
        return {"test": [DatabaseEvidence("ClinVar", "verification_required", "")]}

    row = check_source(SimpleNamespace(search_variants=search), access, "ClinVar")
    assert row == ("Bekreft i Edge", "Utsatt", "–")
    assert events == ["verification_required"]
