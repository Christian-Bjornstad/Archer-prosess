from copy import deepcopy
import time
from types import SimpleNamespace

import pytest
from PyQt6.QtCore import QObject, pyqtSignal

from archer_processor.gui import app
from archer_processor.services.browser_sessions import BrowserSessionStatus
from archer_processor.services.credentials import CredentialStoreError
from archer_processor.services.settings import AppSettings


@pytest.fixture
def window(qt_app, monkeypatch, tmp_path):
    monkeypatch.setattr(AppSettings, "load", classmethod(lambda cls: cls(default_output_dir=str(tmp_path))))
    monkeypatch.setattr(AppSettings, "save", lambda self: None)
    value = app.MainWindow()
    yield value
    value.close()


def wait_for_recovery(window, qt_app):
    deadline = time.monotonic() + 3
    while (window._operation_active or window.browser_thread is not None
           or window.session_check_thread is not None) and time.monotonic() < deadline:
        qt_app.processEvents()
        time.sleep(0.005)
    assert not window._operation_active
    assert window.browser_thread is None
    assert window.session_check_thread is None


@pytest.mark.parametrize("database", ["COSMIC", "OncoKB", "Franklin", "MTBP"])
def test_confirmed_login_is_shown_as_green_without_an_extra_check(window, qt_app, monkeypatch, database):
    class Login(QObject):
        finished = pyqtSignal(str)
        failed = pyqtSignal(str)
        status = pyqtSignal(str)

        def __init__(self, database, settings):
            super().__init__()
            self.login_confirmed = True

        def run(self):
            self.finished.emit("Synthetic authentication confirmed")

    monkeypatch.setattr(app, "BrowserLoginWorker", Login)
    window._start_browser_login(database)
    window.browser_database_combo.setCurrentText("ClinVar")
    wait_for_recovery(window, qt_app)
    assert window._session_results[database].status == "authenticated"
    label = window.session_status_labels[database]
    assert label.text() == "Innlogget"
    assert app.Palette.pale_green in label.styleSheet()
    assert app.Palette.green in label.styleSheet()
    assert "bekreftet" in window.session_check_summary.text()


def test_login_worker_preserves_structured_confirmation(qt_app, monkeypatch):
    def login(service, database):
        service.login_confirmed = True
        return "Synthetic success"
    monkeypatch.setattr(app.BrowserReviewService, "open_login", login)
    worker = app.BrowserLoginWorker("Franklin", AppSettings())
    worker.run()
    assert worker.login_confirmed


def test_login_saves_browser_options_despite_disconnected_and_unsaved_reference_paths(window, qt_app, monkeypatch, tmp_path):
    saved, logins, warnings = [], [], []
    monkeypatch.setattr(AppSettings, "save", lambda self: saved.append(deepcopy(self)))
    monkeypatch.setattr(app.QMessageBox, "warning", lambda *args: warnings.append(args))

    class Login(QObject):
        finished = pyqtSignal(str)
        failed = pyqtSignal(str)
        status = pyqtSignal(str)

        def __init__(self, database, settings):
            super().__init__()
            self.database = database
            logins.append((database, deepcopy(settings)))

        def run(self):
            self.finished.emit("Synthetic sign-in finished")

    monkeypatch.setattr(app, "BrowserLoginWorker", Login)
    window.settings.default_output_dir = str(tmp_path / "disconnected-report-share")
    window.settings.who_driver_genes_path = str(tmp_path / "disconnected-who.xlsx")
    window.settings.artifact_rules_path = str(tmp_path / "disconnected-artifacts.xlsx")
    previous_rules = deepcopy(window.settings.artifact_rules)
    window.output_dir_edit.setText(str(tmp_path / "unsaved-output"))
    window.who_genes_edit.setText(str(tmp_path / "unsaved-who.xlsx"))
    window.artifact_path_edit.setText(str(tmp_path / "unsaved-artifacts.xlsx"))
    window.cosmic_email_edit.setText("synthetic@example.invalid")
    window.cosmic_password_edit.setText("synthetic-password")
    window.browser_delay_spin.setValue(4)
    window.browser_delay_max_spin.setValue(2)
    window.browser_background_check.setChecked(False)
    window.mtbp_timeout_spin.setValue(9)
    window.mtbp_cancer_type_edit.setText("Synthetic type")
    window.browser_database_combo.setCurrentText("COSMIC")

    window._start_browser_login()
    wait_for_recovery(window, qt_app)

    assert not warnings
    assert len(logins) == len(saved) == 1
    settings = saved[0]
    assert logins[0][0] == "COSMIC"
    assert settings.cosmic_email == "synthetic@example.invalid"
    assert settings.cosmic_password == "synthetic-password"
    assert (settings.browser_delay_seconds, settings.browser_delay_max_seconds) == (4, 4)
    assert settings.browser_background is False
    assert settings.mtbp_timeout_minutes == 9
    assert settings.mtbp_cancer_type == "Synthetic type"
    assert settings.default_output_dir == str(tmp_path / "disconnected-report-share")
    assert settings.who_driver_genes_path == str(tmp_path / "disconnected-who.xlsx")
    assert settings.artifact_rules_path == str(tmp_path / "disconnected-artifacts.xlsx")
    assert settings.artifact_rules == previous_rules
    assert window.who_genes_edit.text() == str(tmp_path / "unsaved-who.xlsx")


@pytest.mark.parametrize("error", [OSError("Synthetic settings failure"), CredentialStoreError("Synthetic credentials failure")])
def test_browser_setting_save_failure_keeps_previous_settings_and_does_not_start_login(window, monkeypatch, error):
    original = window.settings
    warnings = []
    window.cosmic_email_edit.setText("unsaved@example.invalid")
    monkeypatch.setattr(app.QMessageBox, "warning", lambda *args: warnings.append(args))

    def fail_save(self):
        raise error

    monkeypatch.setattr(AppSettings, "save", fail_save)
    monkeypatch.setattr(app, "BrowserLoginWorker", lambda *args: pytest.fail("Cannot start after save failure"))

    window._start_browser_login("COSMIC")

    assert window.settings is original
    assert window.settings.cosmic_email == ""
    assert window.browser_thread is None
    assert not window._operation_active
    assert str(error) in warnings[0][2]


def test_single_provider_recheck_preserves_other_results_and_does_not_save_settings(window, qt_app, monkeypatch):
    from archer_processor.services import browser_sessions

    prior = BrowserSessionStatus("ClinVar", "public", "Synthetic prior access")
    window._session_checked(prior)
    checked = []

    class Checker:
        def __init__(self, review):
            pass

        def check(self, database):
            checked.append(database)
            return BrowserSessionStatus(database, "login_required", "Synthetic login needed")

        def check_all(self, **kwargs):
            pytest.fail("A single-provider retry must not start every profile")

    monkeypatch.setattr(browser_sessions, "BrowserSessionCheckService", Checker)
    monkeypatch.setattr(AppSettings, "save", lambda self: pytest.fail("Checking access must not persist settings"))

    window._check_browser_sessions("Franklin")
    wait_for_recovery(window, qt_app)

    assert checked == ["Franklin"]
    assert window._session_results["ClinVar"] is prior
    assert window.session_status_labels["ClinVar"].text() == "Offentlig tilgang"
    assert window.session_status_labels["Franklin"].text() == "Ikke innlogget"
    assert "Franklin" in window.session_check_summary.text()


def test_single_provider_worker_failure_leaves_untargeted_statuses_intact(window, qt_app, monkeypatch):
    from archer_processor.services import browser_sessions

    window._session_checked(BrowserSessionStatus("ClinVar", "public", "Synthetic prior access"))
    cosmic_label = window.session_status_labels["COSMIC"].text()

    class Checker:
        def __init__(self, review):
            pass

        def check(self, database):
            raise RuntimeError("Synthetic worker failure")

    monkeypatch.setattr(browser_sessions, "BrowserSessionCheckService", Checker)
    window._check_browser_sessions("Franklin")
    wait_for_recovery(window, qt_app)

    assert window.session_status_labels["Franklin"].text() == "Kunne ikke sjekke"
    assert window.session_status_labels["COSMIC"].text() == cosmic_label
    assert window.session_status_labels["ClinVar"].text() == "Offentlig tilgang"


@pytest.mark.parametrize("method", ["_start_browser_login", "_check_browser_sessions"])
@pytest.mark.parametrize("thread_name", ["database_thread", "browser_thread", "session_check_thread", "workbook_write_thread"])
def test_recovery_cannot_launch_while_an_existing_worker_is_still_running(window, monkeypatch, method, thread_name):
    monkeypatch.setattr(window, thread_name, SimpleNamespace(isRunning=lambda: True))
    monkeypatch.setattr(AppSettings, "save", lambda self: pytest.fail("Do not save while a worker owns the operation"))
    monkeypatch.setattr(app, "BrowserLoginWorker", lambda *args: pytest.fail("Do not start a second login"))
    monkeypatch.setattr(app, "BrowserSessionCheckWorker", lambda *args: pytest.fail("Do not start a second check"))

    getattr(window, method)("Franklin")

    assert not window._operation_active
    setattr(window, thread_name, None)


def test_session_terminal_result_keeps_busy_until_its_thread_exits(window):
    window._set_busy("Checking browser sessions")
    window.session_check_thread = SimpleNamespace(isRunning=lambda: True)
    window._session_check_finished([BrowserSessionStatus("ClinVar", "public", "Synthetic access")])
    assert window._operation_active
    assert not window.check_sessions_btn.isEnabled()
    window.session_check_thread = None
    window._set_ready()


def test_login_completion_invalidates_the_actual_provider_after_combo_changes(window, qt_app, monkeypatch):
    window._session_checked(BrowserSessionStatus("COSMIC", "authenticated", "Synthetic prior access"))
    prior = BrowserSessionStatus("ClinVar", "public", "Synthetic prior access")
    window._session_checked(prior)

    class Login(QObject):
        finished = pyqtSignal(str)
        failed = pyqtSignal(str)
        status = pyqtSignal(str)

        def __init__(self, database, settings):
            super().__init__()
            self.database = database

        def run(self):
            self.finished.emit("Synthetic login finished")

    monkeypatch.setattr(app, "BrowserLoginWorker", Login)
    window._start_browser_login("COSMIC")
    window.browser_database_combo.setCurrentText("ClinVar")
    wait_for_recovery(window, qt_app)

    assert "COSMIC" not in window._session_results
    assert window.session_status_labels["COSMIC"].text() == "Sjekk på nytt"
    assert window._session_results["ClinVar"] is prior
    assert window.session_status_labels["ClinVar"].text() == "Offentlig tilgang"


def test_login_failure_invalidates_only_its_provider_and_releases_worker(window, qt_app, monkeypatch):
    previous = BrowserSessionStatus("ClinVar", "public", "Synthetic prior access")
    window._session_checked(previous)
    window._session_checked(BrowserSessionStatus("COSMIC", "authenticated", "Synthetic prior access"))
    errors = []
    monkeypatch.setattr(app.QMessageBox, "critical", lambda *args: errors.append(args))

    class Login(QObject):
        finished = pyqtSignal(str)
        failed = pyqtSignal(str)
        status = pyqtSignal(str)

        def __init__(self, database, settings):
            super().__init__()
            self.database = database

        def run(self):
            self.failed.emit("Synthetic policy block")

    monkeypatch.setattr(app, "BrowserLoginWorker", Login)
    window._start_browser_login("COSMIC")
    wait_for_recovery(window, qt_app)

    assert "COSMIC" not in window._session_results
    assert window._session_results["ClinVar"] is previous
    assert window.session_status_labels["COSMIC"].text() == "Sjekk på nytt"
    assert errors[0][2] == "Synthetic policy block"


def test_existing_signin_button_uses_selected_provider_with_qt_checked_argument(window, qt_app, monkeypatch):
    logins = []

    class Login(QObject):
        finished = pyqtSignal(str)
        failed = pyqtSignal(str)
        status = pyqtSignal(str)

        def __init__(self, database, settings):
            super().__init__()
            self.database = database
            logins.append(database)

        def run(self):
            self.finished.emit("Synthetic sign-in completed")

    monkeypatch.setattr(app, "BrowserLoginWorker", Login)
    window.browser_database_combo.setCurrentText("Franklin")
    window.browser_signin_btn.click()
    wait_for_recovery(window, qt_app)
    assert logins == ["Franklin"]


@pytest.mark.parametrize('database', ['MTBP', 'Franklin', 'OncoKB', 'COSMIC'])
@pytest.mark.parametrize('status', [None, 'unknown', 'error', 'login_required', 'authenticated'])
def test_source_login_matches_advanced_login_for_every_access_state(
    window, qt_app, monkeypatch, tmp_path, database, status,
):
    from archer_processor.services.browser_review import BrowserReviewService

    chosen_root = tmp_path / 'selected-profiles'
    window.browser_profile_root_edit.setText(str(chosen_root))
    window.franklin_email_edit.setText('synthetic@example.invalid')
    observed = []
    def login(service, provider):
        observed.append((provider, service.profile_root, service.franklin_email))
        return 'Synthetic sign-in completed'
    monkeypatch.setattr(BrowserReviewService, 'open_login', login)
    monkeypatch.setattr(window, '_check_browser_sessions', lambda *args: pytest.fail('Logg inn must use the login workflow'))
    if status is not None:
        window._session_checked(BrowserSessionStatus(database, status, 'Synthetic access state'))
    window.browser_database_combo.setCurrentText('ClinVar')
    window.source_login_buttons[database].click()
    wait_for_recovery(window, qt_app)
    window.browser_database_combo.setCurrentText(database)
    window.browser_signin_btn.click()
    wait_for_recovery(window, qt_app)
    expected = (database, chosen_root, 'synthetic@example.invalid')
    assert observed == [expected, expected]
    assert window.settings.browser_profile_root == str(chosen_root)
    assert not chosen_root.exists()


def test_source_check_never_changes_into_a_login_action(window, monkeypatch):
    calls = []
    monkeypatch.setattr(window, '_check_browser_sessions', lambda database: calls.append(database))
    monkeypatch.setattr(window, '_start_browser_login', lambda *args: pytest.fail('Sjekk must remain a check'))
    window._session_checked(BrowserSessionStatus('Franklin', 'login_required', 'Synthetic login needed'))
    button = window.source_access_buttons['Franklin']
    assert button.text() == 'Sjekk'
    button.click()
    assert calls == ['Franklin']


def test_source_login_controls_follow_operation_ownership(window):
    assert 'ClinVar' not in window.source_login_buttons
    window._set_busy('Searching')
    assert all(not button.isEnabled() for button in window.source_login_buttons.values())
    assert all(not button.isEnabled() for button in window.source_access_buttons.values())
    window._set_ready()
    assert all(button.isEnabled() for button in window.source_login_buttons.values())


@pytest.mark.parametrize('background', [False, True])
def test_session_worker_honors_saved_browser_visibility(qt_app, monkeypatch, background):
    from archer_processor.services.browser_sessions import BrowserSessionCheckService
    observed = []
    def check(checker, database):
        observed.append(checker.review_service.browser_background)
        return BrowserSessionStatus(database, 'public', 'Synthetic access')
    monkeypatch.setattr(BrowserSessionCheckService, 'check', check)
    app.BrowserSessionCheckWorker('ClinVar', AppSettings(browser_background=background)).run()
    assert observed == [background]


def test_session_worker_receives_all_saved_login_credentials(qt_app, monkeypatch):
    from archer_processor.services.browser_sessions import BrowserSessionCheckService

    credentials = {
        f"{provider}_{field}": f"synthetic-{provider}-{field}"
        for provider in ("cosmic", "oncokb", "franklin", "mtbp")
        for field in ("email", "password")
    }
    observed = []

    def check(checker, database):
        observed.append({name: getattr(checker.review_service, name) for name in credentials})
        return BrowserSessionStatus(database, "authenticated", "Synthetic confirmed session")

    monkeypatch.setattr(BrowserSessionCheckService, "check", check)
    app.BrowserSessionCheckWorker("COSMIC", AppSettings(**credentials)).run()

    assert observed == [credentials]


def test_session_check_shows_actual_login_results_below_each_database(window, qt_app, monkeypatch):
    from archer_processor.services.browser_sessions import BrowserSessionCheckService

    expected = {"COSMIC": "authenticated", "OncoKB": "login_required",
                "Franklin": "unknown", "ClinVar": "public", "MTBP": "error"}
    monkeypatch.setattr(BrowserSessionCheckService, "check", lambda self, name:
                        BrowserSessionStatus(name, expected[name], "Synthetic session result"))

    window.check_sessions_btn.click()
    wait_for_recovery(window, qt_app)

    assert {name: label.text() for name, label in window.session_status_labels.items()} == {
        "COSMIC": "Innlogget", "OncoKB": "Ikke innlogget", "Franklin": "Ikke bekreftet",
        "ClinVar": "Offentlig tilgang", "MTBP": "Kunne ikke sjekke",
    }


def test_all_login_controls_unlock_when_the_owning_worker_exits(window, monkeypatch):
    thread = SimpleNamespace(isRunning=lambda: True)
    window.browser_thread = thread
    window._set_ready()
    assert not window.browser_signin_btn.isEnabled()
    assert not window.check_sessions_btn.isEnabled()
    assert all(not b.isEnabled() for b in window.source_login_buttons.values())
    monkeypatch.setattr(window, 'sender', lambda: thread)
    window._worker_thread_finished()
    assert window.browser_thread is None
    assert window.browser_signin_btn.isEnabled()
    assert window.check_sessions_btn.isEnabled()
    assert all(b.isEnabled() for b in window.source_login_buttons.values())


def test_all_login_controls_unlock_after_a_background_workbook_save(window):
    window.workbook_write_thread = SimpleNamespace(isRunning=lambda: True)
    window._set_ready()
    assert not window.browser_signin_btn.isEnabled()
    assert all(not b.isEnabled() for b in window.source_login_buttons.values())
    window._background_workbook_thread_finished()
    assert window.workbook_write_thread is None
    assert window.browser_signin_btn.isEnabled()
    assert all(b.isEnabled() for b in window.source_login_buttons.values())


@pytest.mark.parametrize("method", ["_start_browser_login", "_check_browser_sessions"])
def test_invalid_gui_provider_is_rejected_before_settings_or_browser_side_effects(window, monkeypatch, method):
    monkeypatch.setattr(AppSettings, "save", lambda self: pytest.fail("Unknown provider must not save settings"))
    with pytest.raises(ValueError, match="Unknown evidence provider"):
        getattr(window, method)("Unexpected")
    assert window.browser_thread is None
    assert window.session_check_thread is None
    assert not window._operation_active


def test_unconfirmed_sources_named_after_session_check(window):
    window._session_check_scope = ("ClinVar", "COSMIC", "Franklin")
    results = [BrowserSessionStatus(db, status, "demo") for db, status in
               [("ClinVar", "public"), ("COSMIC", "login_required"), ("Franklin", "unknown")]]
    window._session_check_finished(results)
    summary = window.session_check_summary.text()
    assert "COSMIC" in summary and "Franklin" in summary and "1/3" in summary
    assert "ClinVar" not in summary


def test_post_run_offer_is_scoped_and_does_not_replay_completed_rows(window, monkeypatch, tmp_path):
    from archer_processor.core.models import ProcessingResult, DatabaseEvidence, VariantRecord
    from archer_processor.services.browser_review import BrowserReviewService
    from PyQt6.QtCore import QTimer

    path = tmp_path / "example.tsv"
    rows = [VariantRecord(path, i, "Test", "GENE", f"NM_999999.1:c.{i}dup") for i in range(1, 6)]
    window.result = ProcessingResult(path, tmp_path / "result.xlsx", "2026-12-14", rows, [])
    keys = list(map(BrowserReviewService.variant_key, rows))
    items = {k: [DatabaseEvidence("ClinVar", status, "", raw={"failure_stage": "browser_verification"})]
             for k, status in zip(keys, ["verification_required", "deferred", "found", "error"])}
    window.evidence = items
    assert window._collect_clinvar_offer(items, ["Test"])
    original = window._clinvar_dialog
    def choose(count, reports):
        assert count == 2 and reports == ["Test"]
        box, resume = original(count, reports)
        QTimer.singleShot(0, resume.click)
        return box, resume

    monkeypatch.setattr(window, "_clinvar_dialog", choose)
    monkeypatch.setattr(window, "_start_run_journal", lambda *args: None)
    monkeypatch.setattr(app.QThread, "start", lambda *args: None)
    window._offer_clinvar_recovery()
    worker = window.database_worker
    assert worker.variants == rows[:2] and worker.browser_databases == ["ClinVar"]
    assert worker._browser_service().clinvar_interactive
    assert window._active_search_report_patient_ids == ["Test"]
    assert window._clinvar_offer is None


def test_clinvar_offer_later_or_changed_workbook_does_not_start_search(window, monkeypatch):
    from archer_processor.core.models import DatabaseEvidence
    from PyQt6.QtCore import QTimer

    window.result = object()
    items = {"test": [DatabaseEvidence("ClinVar", "verification_required", "",
                                      raw={"failure_stage": "browser_verification"})]}
    assert window._collect_clinvar_offer(items, [])
    original = window._clinvar_dialog
    seen = []
    def later(count, reports):
        box, resume = original(count, reports)
        seen.append(count)
        QTimer.singleShot(0, box.reject)
        return box, resume
    monkeypatch.setattr(window, "_clinvar_dialog", later)
    monkeypatch.setattr(window, "_start_database_search", lambda **kw: pytest.fail("unexpected search"))
    window._offer_clinvar_recovery()
    assert window._collect_clinvar_offer(items, [])
    window.result = object()
    window._offer_clinvar_recovery()
    assert seen == [1] and window._clinvar_offer is None


def test_clinvar_offer_waits_for_workbook_before_priority_reports(window, qt_app, tmp_path, monkeypatch):
    from archer_processor.core.models import DatabaseEvidence, ProcessingResult, VariantRecord
    from PyQt6.QtCore import QTimer

    path = tmp_path / "synthetic.tsv"
    target = tmp_path / "review.xlsx"
    row = VariantRecord(path, 1, "DEMO", "GENE", "NM_999999.1:c.10dup")
    key = app.BrowserReviewService.variant_key(row)
    window.result = ProcessingResult(path, target, "2026-12-14", [row], [])
    window._active_search_report_patient_ids = ["DEMO"]
    window._set_busy("Searching")
    observed = []
    original = window._clinvar_dialog

    def later(count, reports):
        observed.append(("offer", count, target.is_file(), window.workbook_write_thread is None))
        box, resume = original(count, reports)
        QTimer.singleShot(0, box.reject)
        return box, resume

    monkeypatch.setattr(window, "_clinvar_dialog", later)
    monkeypatch.setattr(window, "_start_patient_reports", lambda ids: observed.append(("reports", ids)))
    window._database_finished({key: [DatabaseEvidence("ClinVar", "verification_required", "",
                                                     raw={"failure_stage": "browser_verification"})]})
    assert not observed
    end = time.monotonic() + 6
    while len(observed) < 2 and time.monotonic() < end:
        qt_app.processEvents()
        time.sleep(.005)
    assert observed == [("offer", 1, True, True), ("reports", ["DEMO"])]
