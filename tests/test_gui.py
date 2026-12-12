from datetime import datetime
from dataclasses import replace
from pathlib import Path
import re
import threading
import time

from PIL import Image
from PyQt6.QtCore import QThread
from PyQt6.QtWidgets import QAbstractItemView, QPushButton

from archer_processor.core import DatabaseEvidence, VariantProcessor, default_artifact_rules
from archer_processor.core.highlights import is_automatic_database_skip
from archer_processor.gui.app import (
    BrowserReviewWorker,
    DatabaseWorker,
    MainWindow,
    PatientReportWorker,
    WorkbookWriteWorker,
    _browser_database_lanes,
    _completed_evidence_sources,
    _evidence_completion_summary,
    _pending_source_counts,
    _protected_remote_evidence_sources,
    _retryable_source_pairs,
)
from archer_processor.gui.status_model import (
    CellState,
    PatientStatusRow,
    RunPhase,
    RunActivity,
    RunSnapshot,
    StatusCell,
)
from archer_processor.gui.widgets.status_matrix import StatusMatrix
from archer_processor.gui.widgets.run_status import RunStatusStrip
from archer_processor.io import ArcherTsvReader
from archer_processor.reports import ExcelReportWriter, PatientReportOutcome
from archer_processor.services import BrowserReviewService, DatabaseSearchService
from archer_processor.services import AppSettings


def test_primary_and_secondary_text_actions_are_at_least_44px(qt_app):
    window = MainWindow()
    text_actions = [
        button
        for button in window.findChildren(QPushButton)
        if button.text() and button.objectName() != "SidebarButton"
    ]

    assert all(button.minimumHeight() >= 44 for button in text_actions)
    assert window.patient_excel_btn.text() == "Generer vedlegg"
    assert window.patient_excel_btn.parent().objectName() == "ReportsGroup"


def test_evidence_actions_fit_target_window_sizes(qt_app):
    window = MainWindow()
    window._switch_page(1)
    window.show()
    for width, height in [(1120, 720), (1440, 900)]:
        window.resize(width, height)
        qt_app.processEvents()
        viewport = window.database_scroll.viewport().rect()
        for button in [
            window.priority_search_btn,
            window.retry_selected_btn,
            window.remaining_search_btn,
            window.rewrite_btn,
            window.patient_excel_btn,
        ]:
            point = button.mapTo(window.database_scroll.viewport(), button.rect().topLeft())
            assert point.x() >= 0
            assert point.x() + button.width() <= viewport.width()


def test_advanced_evidence_scrolls_with_report_actions_fixed(qt_app):
    window = MainWindow()
    window._switch_page(1)
    window.resize(1120, 720)
    window.show()
    qt_app.processEvents()
    window.advanced_evidence_btn.click()
    qt_app.processEvents()
    before = window.search_btn.mapTo(window, window.search_btn.rect().topLeft())
    reports_before = window.patient_excel_btn.mapTo(window, window.patient_excel_btn.rect().topLeft())
    window.database_scroll.verticalScrollBar().setValue(window.database_scroll.verticalScrollBar().maximum())
    qt_app.processEvents()
    after = window.search_btn.mapTo(window, window.search_btn.rect().topLeft())
    assert after.y() < before.y()
    assert not hasattr(window, "evidence_splitter")
    assert not hasattr(window, "evidence_log")
    assert window.database_scroll.geometry().top() == 0
    reports = window.patient_excel_btn.parentWidget()
    assert reports.parentWidget() is window.database_scroll.parentWidget()
    assert window.database_scroll.geometry().bottom() < reports.geometry().top()
    assert reports.geometry().bottom() >= reports.parentWidget().height() - 2
    assert window.patient_excel_btn.mapTo(window, window.patient_excel_btn.rect().topLeft()) == reports_before
    window._log('Test log message')
    assert 'Test log message' in window.log.toPlainText()
    window.close()


def test_activity_log_keeps_complete_disk_history_beyond_visible_limit(
    qt_app, tmp_path
):
    window = MainWindow()
    window._start_run_journal(tmp_path, "evidence")

    for index in range(525):
        window._log(f"persistent event {index}")

    assert window.log.blockCount() <= 500
    assert window.run_journal is not None
    disk_lines = window.run_journal.text_path.read_text(encoding="utf-8").splitlines()
    assert len(disk_lines) == 525
    assert "persistent event 0" in disk_lines[0]
    assert "persistent event 524" in disk_lines[-1]
    assert window.open_log_folder_btn.isEnabled()
    window.close()


def test_import_fields_do_not_overlap_in_short_window(qt_app):
    window = MainWindow()
    window.resize(1120, 720)
    window.show()
    qt_app.processEvents()
    previous_bottom = -1
    for control in (window.input_edit, window.output_label, window.run_date):
        top = control.mapTo(window.import_scroll.widget(), control.rect().topLeft()).y()
        assert control.height() >= 44
        assert top > previous_bottom
        previous_bottom = top + control.height()
    assert window.log.height() >= 120
    assert window.import_scroll.verticalScrollBar().maximum() > 0
    window.close()


def test_database_tab_contains_current_sources(qt_app):
    window = MainWindow()

    assert window.databases == [
        "MTBP",
        "Franklin",
        "ClinVar",
        "OncoKB",
        "COSMIC",
    ]
    assert set(window.db_checks) == set(window.databases)
    assert window.browser_database_combo.count() == 5
    assert window.browser_database_combo.itemText(0) == "COSMIC"
    assert window.browser_database_combo.itemText(3) == "ClinVar"
    assert window.browser_database_combo.itemText(4) == "MTBP"
    assert window.mtbp_cancer_type_edit.text() == window.settings.mtbp_cancer_type
    assert window.oncokb_password_edit.echoMode().name == "Password"
    assert window.cosmic_password_edit.echoMode().name == "Password"
    assert window.franklin_password_edit.echoMode().name == "Password"
    assert window.mtbp_password_edit.echoMode().name == "Password"
    assert window.browser_delay_spin.value() == window.settings.browser_delay_seconds
    assert (
        window.browser_delay_max_spin.value()
        == window.settings.browser_delay_max_seconds
    )
    assert window.mtbp_timeout_spin.value() == window.settings.mtbp_timeout_minutes
    assert (
        window.browser_background_check.isChecked()
        == window.settings.browser_background
    )
    assert window.included_only_check.isChecked() == window.settings.search_included_only
    assert window.settings_scroll.widgetResizable()
    assert window.database_scroll.widgetResizable()
    assert window.browser_signin_btn.isEnabled()
    assert not window.browser_review_btn.isEnabled()
    assert not window.stop_search_btn.isEnabled()
    assert window.stop_search_btn.text() == "Stopp"
    assert not window.pause_search_btn.isEnabled()
    assert window.pause_search_btn.text() == "Pause"
    assert not window.patient_excel_btn.isEnabled()
    assert not hasattr(window, "patient_pdf_btn")
    assert not hasattr(window, "clinvar_key_edit")
    assert not hasattr(window, "oncokb_key_edit")
    assert not hasattr(window, "franklin_key_edit")
    assert not hasattr(window, "evidence_table")
    assert not hasattr(window, "worker_count")
    assert not hasattr(window, "browser_security_label")


def test_artifact_settings_show_catalog_and_af_exception(qt_app):
    window = MainWindow()
    window._load_artifact_table(default_artifact_rules())

    headers = [
        window.artifact_table.horizontalHeaderItem(index).text()
        for index in range(window.artifact_table.columnCount())
    ]

    assert window.artifact_table.rowCount() == 51
    assert headers == ["Gen", "HGVSc", "Artefakt til og med AF", "Begrunnelse"]
    assert window.artifact_table.item(0, 1).text() == "NM_015338.5:c.1934dup"
    assert window.artifact_table.item(0, 2).text() == "5.5%"
    assert window._artifact_rules_from_table() == default_artifact_rules()


def test_settings_are_grouped_into_four_operator_sections(qt_app):
    window = MainWindow()

    assert [group.title() for group in window.settings_groups] == [
        "Rapportmappe og referanselister",
        "Tilgang i Edge",
        "Søkevalg",
        "Manuelle artefaktregler",
    ]
    assert not hasattr(window, "history_edit")


def test_sidebar_navigation_switches_workspace_pages(qt_app):
    window = MainWindow()

    assert len(window.nav_buttons) == 3
    assert window.nav_buttons[0].isChecked()
    assert window.tabs.currentIndex() == 0

    window._switch_page(1)

    assert window.tabs.currentIndex() == 1
    assert window.nav_buttons[1].isChecked()
    assert window.page_title.text() == "Kilder og søk"
    assert window.page_eyebrow.text().endswith("EVIDENCE")


def test_navigation_uses_short_labels_without_numbered_workflow_copy(qt_app):
    window = MainWindow()

    labels = [button.text() for button in window.navigation.buttons]

    assert labels == ["Importer", "Kilder og søk", "Innstillinger"]
    assert all(not re.match(r"\d", label) for label in labels)


def test_run_status_strip_exposes_interruption_without_duplicate_search_action(qt_app):
    strip = RunStatusStrip()
    strip.set_snapshot(
        RunSnapshot(
            phase=RunPhase.INTERRUPTED,
            current_patient=7,
            patient_total=28,
            patient_id="SYNTHETIC07",
        )
    )

    assert strip.phase_label.text() == "Stoppet"
    assert "7 / 28" in strip.progress_label.text()
    assert strip.resume_button.isHidden()


def test_status_matrix_renders_visible_text_for_every_state(qt_app):
    matrix = StatusMatrix(["ClinVar", "Franklin"])
    matrix.set_rows(
        [
            PatientStatusRow(
                "SYNTHETIC01",
                2,
                {
                    "ClinVar": StatusCell(CellState.COMPLETE, "Complete"),
                    "Franklin": StatusCell(CellState.RETRY, "Retry"),
                    "Report": StatusCell(CellState.SAVE_PENDING, "Save pending"),
                },
            )
        ]
    )

    assert matrix.item(0, 2).text() == "Utført"
    assert matrix.item(0, 3).text() == "Prøv igjen"
    assert matrix.item(0, 4).text() == "Lagring venter"


def test_activity_is_logged_without_duplicate_evidence_panel(qt_app):
    window = MainWindow()

    window._activity_received(
        RunActivity(
            datetime.now(),
            "SYNTHETIC02",
            "Franklin",
            "TP53 c.524G>A",
            "Capturing",
            "Population frequencies",
        )
    )

    assert not hasattr(window, "current_activity")
    assert "Population frequencies" in window.log.toPlainText()


def test_evidence_has_run_queue_without_redundant_retry_button(qt_app):
    from PyQt6.QtWidgets import QLabel
    window = MainWindow()
    labels = {label.text() for label in window.database_scroll.findChildren(QLabel)}
    assert "Ingen analyse åpnet" in labels
    assert "Research queue" not in labels
    assert not hasattr(window, "rerun_failed_btn")
    window._set_busy("Searching")
    window._set_ready()
    window.close()


def test_locked_report_exposes_retry_action(qt_app, tmp_path):
    window = MainWindow()
    window.report_outcomes = {
        "SYNTHETIC02": PatientReportOutcome(
            "SYNTHETIC02",
            tmp_path / "SYNTHETIC02_VPM_Tolkning.xlsx",
            "locked",
            "locked",
        )
    }

    window._refresh_operations_cockpit()

    assert not window.retry_report_saves_button.isHidden()


def test_selected_patient_ids_use_all_patients_without_selection(qt_app, tmp_path):
    window = MainWindow()
    fixture = Path(__file__).parent / "fixtures" / "sample_variants.tsv"
    window.result = VariantProcessor().process(
        fixture, "2026-08-01", tmp_path / "review.xlsx"
    )
    window._refresh_operations_cockpit()

    expected = sorted({variant.patient_id for variant in window.result.variants})
    assert window._selected_patient_ids() == expected


def test_selected_patient_ids_deduplicate_selected_rows(qt_app, tmp_path):
    window = MainWindow()
    fixture = Path(__file__).parent / "fixtures" / "sample_variants.tsv"
    window.result = VariantProcessor().process(
        fixture, "2026-08-01", tmp_path / "review.xlsx"
    )
    window._refresh_operations_cockpit()
    first_patient = window.status_matrix.item(0, 0).text()
    window.status_matrix.selectRow(0)
    window.status_matrix.set_selected_patients([window.status_matrix.item(0, 0).text()])

    assert window._selected_patient_ids() == [first_patient]

    window._refresh_operations_cockpit()
    assert window._selected_patient_ids() == [first_patient]


def test_input_folder_sets_sequencing_date(qt_app, tmp_path):
    window = MainWindow()
    window.input_edit.setText(str(tmp_path / "2026_09_18_VPM" / "variants.tsv"))
    assert window.run_date.date().toString("yyyy-MM-dd") == "2026-09-18"
    assert not window.run_date.isEnabled()

    window.input_edit.setText(str(tmp_path / "2026_09_19_VPM.tsv"))
    assert window.run_date.date().toString("yyyy-MM-dd") == "2026-09-19"

    window.input_edit.setText(str(tmp_path / "variants.tsv"))
    window.input_edit.setText(str(tmp_path / "2026_09_20_VPM" / "variants.tsv"))
    assert window.run_date.date().toString("yyyy-MM-dd") == "2026-09-20"


def test_priority_controls_require_an_explicit_patient_selection(qt_app, tmp_path):
    window = MainWindow()
    fixture = Path(__file__).parent / "fixtures" / "sample_variants.tsv"
    window.result = VariantProcessor().process(
        fixture, "2026-09-15", tmp_path / "review.xlsx"
    )
    window._refresh_operations_cockpit()

    assert window._explicitly_selected_patient_ids() == []
    assert not window.priority_search_btn.isEnabled()
    assert not window.retry_selected_btn.isEnabled()
    assert window.priority_selection_status.text() == "Ingen avkrysset · søk gjelder alle"
    assert (
        window.status_matrix.selectionMode()
        == QAbstractItemView.SelectionMode.ExtendedSelection
    )
    assert window.remaining_search_btn.isEnabled()

    first_patient = window.status_matrix.item(0, 0).text()
    window.status_matrix.selectRow(0)
    window.status_matrix.set_selected_patients([window.status_matrix.item(0, 0).text()])
    qt_app.processEvents()

    assert window._explicitly_selected_patient_ids() == [first_patient]
    assert window.priority_search_btn.isEnabled()
    assert not window.retry_selected_btn.isEnabled()
    assert window.priority_selection_status.text().startswith("1 av ")


def test_matrix_tracks_source_completion_failure_and_search_scope(qt_app, tmp_path, monkeypatch):
    window = MainWindow()
    window.result = VariantProcessor().process(
        Path(__file__).parent / "fixtures" / "sample_variants.tsv",
        "2026-09-15", tmp_path / "review.xlsx",
    )
    window.included_only_check.setChecked(False)
    variant = window._variants_for_search()[0]
    future = replace(variant, sample="FUTURE_VPM_A")
    window.result.variants = [variant, future]
    key = BrowserReviewService.variant_key(variant)
    future_key = BrowserReviewService.variant_key(future)
    window._prepare_search_status([variant, future], ["ClinVar", "Franklin"], set())
    window._set_busy("Searching")
    window._source_state_changed(variant.patient_id, "ClinVar", True)
    window._source_state_changed(variant.patient_id, "Franklin", True)
    clinvar_column = 2 + window.databases.index("ClinVar")
    franklin_column = 2 + window.databases.index("Franklin")
    assert window.status_matrix.item(0, clinvar_column).text() == "Søker"
    window._search_evidence_updated({key: [DatabaseEvidence("ClinVar", "found", "ok")]})
    window._source_state_changed(variant.patient_id, "ClinVar", False)
    assert window.status_matrix.item(0, clinvar_column).text() == "Treff 1/1"

    monkeypatch.setattr(window, "_auto_rewrite_workbook", lambda: None)
    monkeypatch.setattr("archer_processor.gui.app.QMessageBox.critical", lambda *args: None)
    window._search_started_at = time.monotonic()
    window.status_matrix.selectRow(0)
    window.status_matrix.set_selected_patients([window.status_matrix.item(0, 0).text()])
    window._worker_failed("Microsoft Edge timed out during Runtime.evaluate")

    assert window.status_matrix.item(0, franklin_column).text() == "Prøv igjen\nTreff 0/1"
    assert window.status_matrix.item(1, franklin_column).text() == "Venter"
    assert future_key not in window.evidence
    assert window.retry_selected_btn.isEnabled()
    assert not window._active_sources


def test_mtbp_result_stays_visible_when_workbook_write_is_denied(qt_app, tmp_path, monkeypatch):
    window = MainWindow()
    window.result = VariantProcessor().process(
        Path(__file__).parent / 'fixtures' / 'sample_variants.tsv',
        '2026-10-22', tmp_path / 'review.xlsx')
    window.included_only_check.setChecked(False)
    variant = window._variants_for_search()[0]
    window.result.variants = [variant]
    key = BrowserReviewService.variant_key(variant)
    window._prepare_search_status([variant], ['MTBP'], set())
    window._source_state_changed(variant.patient_id, 'MTBP', True)
    window._search_evidence_updated({key: [DatabaseEvidence('MTBP', 'partial_capture', 'matched',
        raw={'lookup_status': 'found', 'analysis_id': 'ARCHER-synthetic'})]})

    def denied():
        raise PermissionError('workbook has no write permission')

    monkeypatch.setattr(window, '_write_evidence_workbook', denied)
    monkeypatch.setattr('archer_processor.gui.app.QMessageBox.warning', lambda *a: None)
    assert window._try_write_evidence_workbook(show_errors=False) is False
    column = 2 + window.databases.index('MTBP')
    assert 'Søker\nTreff 1/1' == window.status_matrix.item(0, column).text()
    window._source_state_changed(variant.patient_id, 'MTBP', False)
    assert window.workbook_write_pending
    assert window.evidence[key][0].raw['lookup_status'] == 'found'

    # Exercise the background writer used by the live search as well.
    monkeypatch.setattr('archer_processor.gui.app.ExcelReportWriter.write', lambda *a, **kw: denied())
    worker = WorkbookWriteWorker(window.result, window.evidence,
        hide_excluded=False, database_skip_keys=set())
    worker.failed.connect(window._background_workbook_failed)
    worker.run()
    window._background_workbook_thread_finished()
    assert 'Prøv igjen\nTreff 1/1' == window.status_matrix.item(0, column).text()
    assert window.workbook_write_pending
    window.close()


def test_matrix_marks_unsearched_variants_as_skipped(qt_app, tmp_path):
    window = MainWindow()
    window.result = VariantProcessor().process(
        Path(__file__).parent / "fixtures" / "sample_variants.tsv",
        "2026-09-15", tmp_path / "review.xlsx",
    )
    automatic_skip = next(
        variant for variant in window.result.variants
        if is_automatic_database_skip(variant)
    )
    window.result.variants = [automatic_skip]
    window._refresh_operations_cockpit()
    assert window.status_matrix.item(0, 2).text() == "Hoppet over"


def test_source_failure_keeps_mtbp_resume_id_and_completed_evidence(qt_app, tmp_path):
    window = MainWindow()
    window.result = VariantProcessor().process(
        Path(__file__).parent / "fixtures" / "sample_variants.tsv",
        "2026-09-15", tmp_path / "review.xlsx",
    )
    window.included_only_check.setChecked(False)
    variant = window._variants_for_search()[0]
    window.result.variants = [variant]
    key = BrowserReviewService.variant_key(variant)
    window.evidence = {key: [
        DatabaseEvidence("MTBP", "partial_capture", "pending", raw={"analysis_id": "ARCHER-retained"}),
        DatabaseEvidence("ClinVar", "found", "ok"),
    ]}
    window._prepare_search_status([variant], ["MTBP"], set())
    window._source_state_changed(variant.patient_id, "MTBP", True)
    window._record_active_search_failure("Runtime.evaluate timed out")
    by_database = {item.database: item for item in window.evidence[key]}
    assert by_database["MTBP"].status == "timeout"
    assert by_database["MTBP"].raw["analysis_id"] == "ARCHER-retained"
    assert by_database["ClinVar"].status == "found"


def test_retry_selected_enables_only_for_attempted_failures(qt_app, tmp_path, monkeypatch):
    window = MainWindow()
    fixture = Path(__file__).parent / "fixtures" / "sample_variants.tsv"
    window.result = VariantProcessor().process(
        fixture, "2026-09-15", tmp_path / "review.xlsx"
    )
    window.included_only_check.setChecked(False)
    for check in window.db_checks.values():
        check.setChecked(False)
    window.db_checks["ClinVar"].setChecked(True)
    window._refresh_operations_cockpit()
    variant = window._variants_for_search()[0]
    first_patient = variant.patient_id
    patient_row = next(
        row for row in range(window.status_matrix.rowCount())
        if window.status_matrix.item(row, 0).text() == first_patient
    )
    window.status_matrix.selectRow(patient_row)
    window.status_matrix.set_selected_patients([first_patient])
    qt_app.processEvents()

    assert not window.retry_selected_btn.isEnabled()
    key = BrowserReviewService.variant_key(variant)
    window.evidence[key] = [DatabaseEvidence("ClinVar", "timeout", "slow")]
    window._update_priority_controls()
    assert window.retry_selected_btn.isEnabled()
    assert window.retry_selected_btn.text() == "Prøv feilede på nytt (1)"

    launches = []
    monkeypatch.setattr(window, "_start_database_search", lambda **kwargs: launches.append(kwargs))
    window.retry_selected_btn.click()
    assert launches == [{
        "patient_ids": {first_patient},
        "report_after_search": [first_patient],
        "scope_label": "feilede oppslag for valgte pasienter",
        "retry_failed_only": True,
    }]

    window.db_checks["ClinVar"].setChecked(False)
    assert not window.retry_selected_btn.isEnabled()


def test_retry_pairs_exclude_unattempted_and_completed_lookups():
    variants = ArcherTsvReader().read(
        Path(__file__).parent / "fixtures" / "sample_variants.tsv"
    )[:2]
    first_key = BrowserReviewService.variant_key(variants[0])
    second_key = BrowserReviewService.variant_key(variants[1])
    evidence = {
        first_key: [
            DatabaseEvidence("ClinVar", "timeout", "slow"),
            DatabaseEvidence("OncoKB", "found", "ok"),
        ],
        second_key: [DatabaseEvidence("ClinVar", "not_found", "no hit")],
    }

    assert _retryable_source_pairs(
        variants, evidence, ["ClinVar", "OncoKB", "MTBP"]
    ) == {(first_key, "ClinVar")}


def test_selected_retry_worker_only_receives_failed_lookup_scope(
    qt_app, tmp_path, monkeypatch
):
    window = MainWindow()
    window.result = VariantProcessor().process(
        Path(__file__).parent / "fixtures" / "sample_variants.tsv",
        "2026-09-15", tmp_path / "review.xlsx",
    )
    window.included_only_check.setChecked(False)
    for check in window.db_checks.values():
        check.setChecked(False)
    window.db_checks["ClinVar"].setChecked(True)
    window.db_checks["OncoKB"].setChecked(True)
    selected = window._variants_for_search()[0]
    unattempted = replace(
        selected,
        hgvsc="NM_000546.6:c.525A>G",
        source_row=selected.source_row + 101,
    )
    other = replace(
        selected,
        sample="OTHER_VPM_1",
        source_row=selected.source_row + 100,
    )
    window.result.variants.extend([unattempted, other])
    selected_key = BrowserReviewService.variant_key(selected)
    unattempted_key = BrowserReviewService.variant_key(unattempted)
    other_key = BrowserReviewService.variant_key(other)
    window.evidence = {
        selected_key: [
            DatabaseEvidence("ClinVar", "timeout", "slow"),
            DatabaseEvidence("OncoKB", "found", "ok"),
        ],
        other_key: [DatabaseEvidence("ClinVar", "error", "failed")],
    }
    monkeypatch.setattr(window, "_save_settings", lambda **kwargs: True)
    monkeypatch.setattr(QThread, "start", lambda self: None)

    window._start_database_search(
        patient_ids={selected.patient_id}, retry_failed_only=True
    )

    worker = window.database_worker
    assert {variant.patient_id for variant in worker.variants} == {
        selected.patient_id
    }
    assert (selected_key, "ClinVar") not in worker.completed_sources
    assert (selected_key, "OncoKB") in worker.completed_sources
    assert (unattempted_key, "ClinVar") in worker.completed_sources
    assert unattempted not in worker.variants
    assert (other_key, "ClinVar") not in worker.completed_sources
    assert all(
        (BrowserReviewService.variant_key(variant), "OncoKB")
        in worker.completed_sources
        for variant in worker.report_variants
        if variant.patient_id == selected.patient_id
    )
    window._set_ready()


def test_pending_search_scope_can_be_limited_to_selected_patients(qt_app, tmp_path):
    window = MainWindow()
    fixture = Path(__file__).parent / "fixtures" / "sample_variants.tsv"
    window.result = VariantProcessor().process(
        fixture, "2026-09-15", tmp_path / "review.xlsx"
    )
    window.included_only_check.setChecked(False)
    target_patient = window.result.variants[3].patient_id

    pending = window._pending_variants_for_search(
        ["ClinVar"], patient_ids={target_patient}
    )

    assert pending
    assert {variant.patient_id for variant in pending} == {target_patient}


def test_pending_source_counts_explains_resume_scope_per_database():
    variants = ArcherTsvReader().read(Path(__file__).parent / "fixtures" / "sample_variants.tsv")[:2]
    first_key = BrowserReviewService.variant_key(variants[0])
    second_key = BrowserReviewService.variant_key(variants[1])
    completed = {
        (first_key, "OncoKB"),
        (first_key, "ClinVar"),
        (second_key, "ClinVar"),
    }

    counts = _pending_source_counts(
        variants, ["OncoKB", "ClinVar", "MTBP"], completed
    )

    assert counts == {"OncoKB": 1, "ClinVar": 0, "MTBP": 2}


def test_priority_action_starts_only_selected_patient_scope(qt_app, tmp_path, monkeypatch):
    window = MainWindow()
    fixture = Path(__file__).parent / "fixtures" / "sample_variants.tsv"
    window.result = VariantProcessor().process(
        fixture, "2026-09-15", tmp_path / "review.xlsx"
    )
    window._refresh_operations_cockpit()
    first_patient = window.status_matrix.item(0, 0).text()
    window.status_matrix.selectRow(0)
    window.status_matrix.set_selected_patients([window.status_matrix.item(0, 0).text()])
    qt_app.processEvents()
    launches = []
    monkeypatch.setattr(
        window,
        "_start_database_search",
        lambda **kwargs: launches.append(kwargs),
    )

    window.priority_search_btn.click()

    assert launches == [
        {
            "patient_ids": {first_patient},
            "report_after_search": [first_patient],
            "scope_label": "prioriterte pasienter",
        }
    ]


def test_existing_all_patient_search_button_keeps_no_argument_signal(
    qt_app, tmp_path, monkeypatch
):
    window = MainWindow()
    fixture = Path(__file__).parent / "fixtures" / "sample_variants.tsv"
    window.result = VariantProcessor().process(
        fixture, "2026-09-15", tmp_path / "review.xlsx"
    )
    for check in window.db_checks.values():
        check.setChecked(False)
    warnings = []
    monkeypatch.setattr(window, "_save_settings", lambda **kwargs: True)
    monkeypatch.setattr(
        "archer_processor.gui.app.QMessageBox.warning",
        lambda *args: warnings.append(args),
    )
    window.search_btn.setEnabled(True)

    window.search_btn.click()

    assert warnings[0][1] == "No sources"


def test_priority_completion_starts_reports_only_after_workbook_is_saved(
    qt_app, monkeypatch
):
    window = MainWindow()
    window._active_search_report_patient_ids = ["26OUM00001", "26OUM00002"]
    events = []
    monkeypatch.setattr(window, "_refresh_operations_cockpit", lambda: None)
    monkeypatch.setattr(
        window,
        "_queue_evidence_workbook_write",
        lambda: events.append("queued"),
    )
    monkeypatch.setattr(window, "_set_ready", lambda: events.append("ready"))
    monkeypatch.setattr(window, "_complete_run_progress", lambda title: None)
    monkeypatch.setattr(window, "_log", lambda message: None)
    monkeypatch.setattr(
        window,
        "_start_patient_reports",
        lambda patient_ids: events.append(("reports", patient_ids)),
        raising=False,
    )

    window._database_finished({})

    assert events == ["queued", "ready"]
    assert window._pending_report_after_workbook == [
        "26OUM00001",
        "26OUM00002",
    ]


def test_successful_background_save_releases_pending_patient_reports(
    qt_app, tmp_path, monkeypatch
):
    window = MainWindow()
    window._pending_report_after_workbook = ["26OUM00001"]
    window._background_workbook_path = tmp_path / "review.xlsx"
    reports = []
    logs = []
    window._workbook_write_started_at = time.monotonic() - 2
    monkeypatch.setattr(window, "_log", logs.append)
    monkeypatch.setattr(window, "_start_patient_reports", reports.append)

    window._background_workbook_thread_finished()

    assert reports == [["26OUM00001"]]
    assert window._pending_report_after_workbook == []
    assert "WORKBOOK WRITE | status=completed | duration_seconds=" in logs[0]


def test_coalesced_workbook_save_does_not_release_reports_until_latest_snapshot(
    qt_app, tmp_path, monkeypatch
):
    window = MainWindow()
    window._pending_report_after_workbook = ["26OUM00001"]
    window._background_workbook_path = tmp_path / "review.xlsx"
    window._workbook_write_requested = True
    events = []
    monkeypatch.setattr(window, "_log", lambda message: None)
    monkeypatch.setattr(
        window, "_queue_evidence_workbook_write", lambda: events.append("queued")
    )
    monkeypatch.setattr(
        window, "_start_patient_reports", lambda patient_ids: events.append("reports")
    )

    window._background_workbook_thread_finished()

    assert events == ["queued"]
    assert window._pending_report_after_workbook == ["26OUM00001"]


def test_report_summary_uses_exact_norwegian_categories(qt_app, tmp_path):
    window = MainWindow()
    outcomes = [
        PatientReportOutcome("P1", tmp_path / "P1.xlsx", "created", ""),
        PatientReportOutcome("P2", tmp_path / "P2.xlsx", "updated", ""),
        PatientReportOutcome("P3", tmp_path / "P3.xlsx", "locked", "open"),
        PatientReportOutcome("P4", tmp_path / "P4.xlsx", "failed", "disk"),
    ]

    summary = window._report_outcome_summary(outcomes)

    assert summary == (
        "Opprettet: 1 · Oppdatert: 1 · "
        "Hoppet over/låst: 1 · Feilet: 1"
    )


def test_patient_report_worker_emits_progress_per_patient(qt_app, tmp_path):
    class Coordinator:
        @staticmethod
        def write_patient(patient_id):
            return PatientReportOutcome(
                patient_id, tmp_path / f"{patient_id}.xlsx", "created", ""
            )

    worker = PatientReportWorker(Coordinator(), ["P2", "P1"])
    progress = []
    finished = []
    worker.progress.connect(
        lambda current, total, detail: progress.append((current, total, detail))
    )
    worker.finished.connect(finished.append)

    worker.run()

    assert progress == [(1, 2, "P2"), (2, 2, "P1")]
    assert [outcome.patient_id for outcome in finished[0]] == ["P2", "P1"]


def test_no_excel_preview_and_search_progress_is_visible(qt_app, tmp_path):
    window = MainWindow()
    assert not hasattr(window, "variant_table")
    assert window.tabs.count() == 3
    window._update_run_progress(2, 5, "Patient 3 is running")
    assert not window.run_progress.isHidden()
    assert window.run_progress.bar.value() == 2
    assert window.run_progress.count.text() == "2 / 5 patients"
    assert window.run_progress.detail.text() == "Patient 3 is running"


def test_invalid_who_path_is_rejected_in_settings(qt_app, tmp_path, monkeypatch):
    window = MainWindow()
    window.output_dir_edit.setText(str(tmp_path))
    window.who_genes_edit.setText(str(tmp_path / "mangler.xlsx"))
    assert not window._validate_who_path()
    assert "finnes ikke" in window.who_path_status.text()
    warnings = []
    monkeypatch.setattr(
        "archer_processor.gui.app.QMessageBox.warning",
        lambda *args: warnings.append(args),
    )
    assert window._save_settings(silent=True) is False
    assert window.tabs.currentIndex() == 2
    assert "finnes ikke" in warnings[0][2]


def test_locked_workbook_shows_warning_without_raising(qt_app, tmp_path, monkeypatch):
    window = MainWindow()
    fixture = Path(__file__).parent / "fixtures" / "sample_variants.tsv"
    window.result = VariantProcessor().process(
        fixture, "2026-08-01", tmp_path / "review.xlsx"
    )
    warnings = []

    def locked_write():
        raise PermissionError(13, "Permission denied", str(window.result.output_path))

    monkeypatch.setattr(window, "_write_evidence_workbook", locked_write)
    monkeypatch.setattr(
        "archer_processor.gui.app.QMessageBox.warning",
        lambda *args: warnings.append(args),
    )

    window._rewrite_workbook()

    assert window.workbook_write_pending
    assert len(warnings) == 1
    assert warnings[0][1] == "Workbook is open in Excel"
    assert "Evidence remains available in the app" in window.log.toPlainText()


def test_background_workbook_worker_owns_evidence_snapshot(tmp_path):
    result = VariantProcessor().process(
        Path(__file__).parent / "fixtures" / "sample_variants.tsv",
        "2026-09-15",
        tmp_path / "review.xlsx",
    )
    key = f"{result.variants[0].sample}|{result.variants[0].hgvsc}"
    evidence = {key: [DatabaseEvidence("ClinVar", "found", "original")]}

    worker = WorkbookWriteWorker(
        result,
        evidence,
        hide_excluded=False,
        database_skip_keys=set(),
    )
    evidence[key][0].summary = "mutated after queue"

    assert worker.evidence[key][0].summary == "original"


def test_background_workbook_queue_coalesces_while_writer_is_active(qt_app, tmp_path):
    window = MainWindow()
    window.result = VariantProcessor().process(
        Path(__file__).parent / "fixtures" / "sample_variants.tsv",
        "2026-09-15",
        tmp_path / "review.xlsx",
    )

    class ActiveThread:
        def isRunning(self):
            return True

    window.workbook_write_thread = ActiveThread()

    window._queue_evidence_workbook_write()
    window._queue_evidence_workbook_write()

    assert window._workbook_write_requested is True


def test_manual_workbook_rewrite_is_queued_behind_active_background_write(
    qt_app, tmp_path, monkeypatch
):
    window = MainWindow()
    window.result = VariantProcessor().process(
        Path(__file__).parent / "fixtures" / "sample_variants.tsv",
        "2026-09-15",
        tmp_path / "review.xlsx",
    )

    class ActiveThread:
        pass

    window.workbook_write_thread = ActiveThread()
    logs = []
    monkeypatch.setattr(window, "_log", logs.append)
    monkeypatch.setattr(
        window,
        "_try_write_evidence_workbook",
        lambda **kwargs: (_ for _ in ()).throw(
            AssertionError("manual rewrite must not overlap background write")
        ),
    )

    window._rewrite_workbook()

    assert window._workbook_write_requested is True
    assert "queued" in logs[0].casefold()


def test_completed_search_status_remains_visible(qt_app):
    window = MainWindow()
    window._update_run_progress(2, 2, "Completed patient")

    window._complete_run_progress("Evidence search complete")

    assert not window.run_progress.isHidden()
    assert window.run_progress.title.text() == "Evidence search complete"
    assert "ready for review" in window.run_progress.detail.text()
    assert window.status_badge.text() == "Search complete"


def test_completed_search_reports_pending_workbook_save(qt_app):
    window = MainWindow()
    window.workbook_write_pending = True
    window._update_run_progress(1, 1, "Completed patient")

    window._complete_run_progress("Evidence search complete")

    assert "still open in Excel" in window.run_progress.detail.text()
    assert window.status_badge.text() == "Search complete · save pending"


def test_evidence_completion_summary_distinguishes_manual_and_unfinished():
    evidence = {
        "a": [DatabaseEvidence("ClinVar", "found")],
        "b": [DatabaseEvidence("ClinVar", "not_found")],
        "c": [DatabaseEvidence("OncoKB", "manual_review")],
        "d": [DatabaseEvidence("MTBP", "timeout")],
    }

    assert _evidence_completion_summary(evidence) == (
        "RUN SUMMARY | found_complete=1 | found_incomplete=0 | not_found=1 | "
        "not_applicable=0 | manual_review=1 | deferred=0 | unfinished=1 | total=4"
    )


def test_evidence_completion_summary_counts_incomplete_found_and_not_applicable():
    evidence = {
        "a": [
            DatabaseEvidence(
                "MTBP",
                "found",
                raw={
                    "analysis_id": "ARCHER-incomplete",
                    "remote_report_cleanup": {"status": "retained_incomplete"},
                },
            )
        ],
        "b": [DatabaseEvidence("COSMIC", "not_applicable")],
        "c": [DatabaseEvidence("MTBP", "deferred")],
    }

    assert _evidence_completion_summary(evidence) == (
        "RUN SUMMARY | found_complete=0 | found_incomplete=1 | not_found=0 | "
        "not_applicable=1 | manual_review=0 | deferred=1 | unfinished=0 | total=3"
    )


def test_browser_worker_pauses_mtbp_after_ambiguous_submission_and_defers_next_patient(
    qt_app, tmp_path, monkeypatch
):
    base = VariantProcessor().process(
        Path(__file__).parent / "fixtures" / "sample_variants.tsv",
        "2026-09-15",
        tmp_path / "review.xlsx",
    ).variants[0]
    variants = [
        replace(base, sample="SYNTHETIC-PAUSE01_VPM"),
        replace(base, sample="SYNTHETIC-PAUSE02_VPM"),
    ]
    worker = BrowserReviewWorker(
        variants,
        ["MTBP"],
        tmp_path / "evidence",
        replace(AppSettings(), browser_delay_seconds=0, browser_delay_max_seconds=0),
    )
    calls = []
    finished = []

    class Service:
        def search_variants(self, batch, databases, *args, **kwargs):
            calls.append(batch[0].patient_id)
            variant = batch[0]
            key = BrowserReviewService.variant_key(variant)
            return {
                key: [
                    DatabaseEvidence(
                        "MTBP",
                        "submission_unknown",
                        "Submission could not be reconciled.",
                        raw={"analysis_id": "ARCHER-uncertain"},
                    )
                ]
            }

    monkeypatch.setattr(worker, "_build_service", lambda: Service())
    worker.finished.connect(finished.append)

    worker.run()

    assert calls == [variants[0].patient_id]
    result = finished[0]
    first_key = BrowserReviewService.variant_key(variants[0])
    second_key = BrowserReviewService.variant_key(variants[1])
    assert result[first_key][0].status == "submission_unknown"
    assert result[second_key][0].status == "deferred"


def test_browser_worker_checkpoints_workbook_once_after_all_patient_lanes(
    qt_app, tmp_path, monkeypatch
):
    variant = VariantProcessor().process(
        Path(__file__).parent / "fixtures" / "sample_variants.tsv",
        "2026-09-15",
        tmp_path / "review.xlsx",
    ).variants[0]
    key = BrowserReviewService.variant_key(variant)
    worker = BrowserReviewWorker(
        [variant],
        ["COSMIC", "OncoKB", "Franklin"],
        tmp_path / "evidence",
        replace(AppSettings(), browser_delay_seconds=0, browser_delay_max_seconds=0),
    )
    checkpoints = []
    updates = []

    class Service:
        def search_variants(self, batch, databases, *args, checkpoint=None, **kwargs):
            partial = {
                key: [DatabaseEvidence(database, "found", "ok") for database in databases]
            }
            if checkpoint is not None:
                checkpoint(partial)
            return partial

    monkeypatch.setattr(worker, "_build_service", lambda: Service())
    worker.patient_finished.connect(checkpoints.append)
    worker.evidence_updated.connect(updates.append)

    worker.run()

    assert len(checkpoints) == 1
    qt_app.processEvents()
    assert len(updates) == 2
    assert {item.database for item in checkpoints[0][key]} == {
        "COSMIC",
        "OncoKB",
        "Franklin",
    }


def test_browser_worker_pauses_mtbp_after_incomplete_retained_report(
    qt_app, tmp_path, monkeypatch
):
    base = VariantProcessor().process(
        Path(__file__).parent / "fixtures" / "sample_variants.tsv",
        "2026-09-15",
        tmp_path / "review.xlsx",
    ).variants[0]
    variants = [
        replace(base, sample="SYNTHETIC-RETAIN01_VPM"),
        replace(base, sample="SYNTHETIC-RETAIN02_VPM"),
    ]
    worker = BrowserReviewWorker(
        variants,
        ["MTBP"],
        tmp_path / "evidence",
        replace(AppSettings(), browser_delay_seconds=0, browser_delay_max_seconds=0),
    )
    calls = []
    finished = []

    class Service:
        def search_variants(self, batch, databases, *args, **kwargs):
            calls.append(batch[0].patient_id)
            variant = batch[0]
            return {
                BrowserReviewService.variant_key(variant): [
                    DatabaseEvidence(
                        "MTBP",
                        "found",
                        "captured from incomplete patient report",
                        raw={
                            "analysis_id": "ARCHER-incomplete",
                            "screenshots": [{"path": "saved.png", "url": ""}],
                            "remote_report_cleanup": {
                                "status": "retained_incomplete"
                            },
                        },
                    )
                ]
            }

    monkeypatch.setattr(worker, "_build_service", lambda: Service())
    worker.finished.connect(finished.append)

    worker.run()

    assert calls == [variants[0].patient_id]
    second_key = BrowserReviewService.variant_key(variants[1])
    assert finished[0][second_key][0].status == "deferred"


def test_browser_worker_pauses_oncokb_after_two_consecutive_patient_failures(
    qt_app, tmp_path, monkeypatch
):
    base = VariantProcessor().process(
        Path(__file__).parent / "fixtures" / "sample_variants.tsv",
        "2026-09-15",
        tmp_path / "review.xlsx",
    ).variants[0]
    variants = [
        replace(base, sample=f"SYNTHETIC-FAIL{index:02}_VPM") for index in range(1, 4)
    ]
    worker = BrowserReviewWorker(
        variants,
        ["OncoKB"],
        tmp_path / "evidence",
        replace(AppSettings(), browser_delay_seconds=0, browser_delay_max_seconds=0),
    )
    calls = []
    finished = []

    class Service:
        def search_variants(self, batch, databases, *args, **kwargs):
            calls.append(batch[0].patient_id)
            variant = batch[0]
            return {
                BrowserReviewService.variant_key(variant): [
                    DatabaseEvidence("OncoKB", "error", "render timeout")
                ]
            }

    monkeypatch.setattr(worker, "_build_service", lambda: Service())
    worker.finished.connect(finished.append)

    worker.run()

    assert calls == [
        variants[0].patient_id,
        variants[0].patient_id,
        variants[1].patient_id,
        variants[1].patient_id,
    ]
    third_key = BrowserReviewService.variant_key(variants[2])
    assert finished[0][third_key][0].status == "deferred"


def test_processed_workbook_can_resume_into_review_pages(qt_app, tmp_path, monkeypatch):
    output = tmp_path / "resume.xlsx"
    result = VariantProcessor().process(
        Path(__file__).parent / "fixtures" / "sample_variants.tsv",
        "2026-08-05",
        output,
    )
    ExcelReportWriter().write(result, output)
    messages = []
    monkeypatch.setattr(
        "archer_processor.gui.app.QMessageBox.information",
        lambda *args: messages.append(args),
    )
    window = MainWindow()
    saved = []
    monkeypatch.setattr(AppSettings, "save", lambda self: saved.append(True))

    window._load_processed_workbook(output)

    deadline = time.monotonic() + 5
    while window.result is None and time.monotonic() < deadline:
        qt_app.processEvents()
        time.sleep(0.01)
    for _ in range(10):
        qt_app.processEvents()
        time.sleep(0.01)

    assert window.result is not None
    assert window.result.total_count == result.total_count
    assert window.tabs.currentIndex() == 1
    assert window.status_badge.text() == "Workbook loaded"
    assert window.resume_edit.text() == str(output)
    assert "Gjenåpnet 5 varianter" in window.resume_status.text()
    assert window.included_only_check.isChecked() == window.settings.search_included_only
    assert window.settings.last_processed_workbook == str(output)
    assert saved == [True]
    assert messages[0][1] == "Analysis restored"


def test_startup_offers_recent_analysis_without_loading_or_searching(
    qt_app, tmp_path, monkeypatch
):
    workbook = tmp_path / "review.xlsx"
    workbook.write_bytes(b"synthetic")
    monkeypatch.setattr(
        "archer_processor.gui.app.AppSettings.load",
        lambda: AppSettings(last_processed_workbook=str(workbook)),
    )
    loads = []
    searches = []
    monkeypatch.setattr(
        MainWindow,
        "_load_processed_workbook",
        lambda *args: loads.append(args),
    )
    monkeypatch.setattr(
        DatabaseSearchService,
        "search_variant",
        lambda *args, **kwargs: searches.append((args, kwargs)),
    )

    window = MainWindow()

    assert not window.recent_analysis_panel.isHidden()
    assert window.recent_analysis_name.text() == "review.xlsx"
    assert loads == []
    assert searches == []


def test_new_search_results_merge_with_restored_evidence(qt_app, tmp_path, monkeypatch):
    window = MainWindow()
    variant = VariantProcessor().process(
        Path(__file__).parent / "fixtures" / "sample_variants.tsv",
        "2026-08-05",
        tmp_path / "resume.xlsx",
    ).variants[0]
    key = f"{variant.sample}|{variant.hgvsc}"
    window.result = VariantProcessor().process(
        Path(__file__).parent / "fixtures" / "sample_variants.tsv",
        "2026-08-05",
        tmp_path / "resume.xlsx",
    )
    window.evidence = {key: [DatabaseEvidence("ClinVar", "found", "Existing")]}
    monkeypatch.setattr(window, "_queue_evidence_workbook_write", lambda: None)

    window._database_finished(
        {key: [DatabaseEvidence("OncoKB", "found", "New result")]}
    )

    assert {item.database for item in window.evidence[key]} == {"ClinVar", "OncoKB"}


def test_browser_worker_passes_restored_evidence_to_provider_resume(
    qt_app, tmp_path
):
    variant = VariantProcessor().process(
        Path(__file__).parent / "fixtures" / "sample_variants.tsv",
        "2026-08-05",
        tmp_path / "resume.xlsx",
    ).variants[0]
    key = f"{variant.sample}|{variant.hgvsc}"
    prior = DatabaseEvidence(
        "MTBP", "timeout", "pending", raw={"analysis_id": "ARCHER-pending"}
    )
    worker = BrowserReviewWorker(
        [variant],
        ["MTBP"],
        tmp_path / "evidence",
        AppSettings(),
        existing_evidence={key: [prior]},
    )
    received = []

    class Service:
        def search_variants(self, *args, prior_evidence=None, **kwargs):
            received.append(prior_evidence)
            return {key: [prior]}

    worker._run_search_pass(Service(), variant.patient_id, [variant], 1, "Patient 1")

    assert received == [{key: [prior]}]


def test_browser_worker_runs_clinvar_franklin_mtbp_and_fast_providers_in_parallel(
    qt_app, tmp_path, monkeypatch
):
    variant = VariantProcessor().process(
        Path(__file__).parent / "fixtures" / "sample_variants.tsv",
        "2026-09-07",
        tmp_path / "parallel.xlsx",
    ).variants[0]
    key = f"{variant.sample}|{variant.hgvsc}"
    worker = BrowserReviewWorker(
        [variant],
        ["ClinVar", "Franklin", "MTBP", "COSMIC"],
        tmp_path / "evidence",
        AppSettings(),
    )
    rendezvous = threading.Barrier(4, timeout=5)
    calls = []
    calls_lock = threading.Lock()

    class Service:
        def search_variants(self, variants, databases, *args, **kwargs):
            with calls_lock:
                calls.append((threading.current_thread().name, list(databases)))
            rendezvous.wait()
            return {
                key: [
                    DatabaseEvidence(database, "found", f"{database} result")
                    for database in databases
                ]
            }

    monkeypatch.setattr(worker, "_build_service", lambda: Service())

    evidence = worker._search_patient_lanes(
        variant.patient_id,
        [variant],
        1,
        f"Patient 1 ({variant.patient_id})",
    )

    assert {tuple(databases) for _, databases in calls} == {
        ("COSMIC",),
        ("ClinVar",),
        ("Franklin",),
        ("MTBP",),
    }
    assert len({thread_name for thread_name, _ in calls}) == 4
    assert {item.database for item in evidence[key]} == {
        "COSMIC",
        "ClinVar",
        "Franklin",
        "MTBP",
    }


def test_browser_database_lanes_give_clinvar_a_separate_lane():
    assert _browser_database_lanes(
        ["MTBP", "ClinVar", "Franklin", "OncoKB", "COSMIC"]
    ) == [
        ("fast databases", ["COSMIC", "OncoKB"]),
        ("ClinVar", ["ClinVar"]),
        ("Franklin", ["Franklin"]),
        ("MTBP", ["MTBP"]),
    ]


def test_browser_worker_uses_direct_path_when_only_one_lane_is_selected(
    qt_app, tmp_path, monkeypatch
):
    variant = VariantProcessor().process(
        Path(__file__).parent / "fixtures" / "sample_variants.tsv",
        "2026-09-07",
        tmp_path / "single-lane.xlsx",
    ).variants[0]
    key = f"{variant.sample}|{variant.hgvsc}"
    worker = BrowserReviewWorker(
        [variant], ["MTBP"], tmp_path / "evidence", AppSettings()
    )
    calling_thread = threading.current_thread().name
    observed = []

    class Service:
        def search_variants(self, variants, databases, *args, **kwargs):
            observed.append((threading.current_thread().name, list(databases)))
            return {key: [DatabaseEvidence("MTBP", "found", "MTBP result")]}

    monkeypatch.setattr(worker, "_build_service", lambda: Service())

    evidence = worker._search_patient_lanes(
        variant.patient_id,
        [variant],
        1,
        f"Patient 1 ({variant.patient_id})",
    )

    assert observed == [(calling_thread, ["MTBP"])]
    assert evidence[key][0].database == "MTBP"


def test_browser_worker_does_not_retry_identity_mismatch(qt_app, tmp_path):
    variant = VariantProcessor().process(
        Path(__file__).parent / "fixtures" / "sample_variants.tsv",
        "2026-09-07",
        tmp_path / "identity.xlsx",
    ).variants[0]
    key = f"{variant.sample}|{variant.hgvsc}"
    worker = BrowserReviewWorker(
        [variant], ["Franklin"], tmp_path / "evidence", AppSettings()
    )
    calls = []

    class Service:
        def search_variants(self, *args, **kwargs):
            calls.append(1)
            return {
                key: [
                    DatabaseEvidence(
                        "Franklin", "identity_mismatch", "wrong variant"
                    )
                ]
            }

    worker._search_patient_with_retries(
        Service(), variant.patient_id, [variant], 1, "Patient 1"
    )

    assert len(calls) == 1


def test_browser_worker_caps_transient_failure_at_one_retry(
    qt_app, tmp_path, monkeypatch
):
    variant = VariantProcessor().process(
        Path(__file__).parent / "fixtures" / "sample_variants.tsv",
        "2026-09-07",
        tmp_path / "timeout.xlsx",
    ).variants[0]
    key = f"{variant.sample}|{variant.hgvsc}"
    worker = BrowserReviewWorker(
        [variant], ["Franklin"], tmp_path / "evidence", AppSettings()
    )
    calls = []

    class Service:
        def search_variants(self, *args, **kwargs):
            calls.append(1)
            return {key: [DatabaseEvidence("Franklin", "timeout", "slow site")]}

    service = Service()
    monkeypatch.setattr(worker, "_build_service", lambda: service)

    worker.run()

    assert len(calls) == 2


def test_resume_keeps_unverified_and_partial_evidence_pending():
    key = "SYNTHETIC_VPM_1|NM_000546.6:c.524G>A"
    for status in (
        "identity_mismatch",
        "partial_capture",
        "verification_required",
        "quota_exhausted",
        "session_lost",
    ):
        completed = _completed_evidence_sources(
            {key: [DatabaseEvidence("Franklin", status, "retry")]}
        )
        assert (key, "Franklin") not in completed


def test_worker_failure_preserves_retryable_mtbp_report_id():
    key = "SYNTHETIC_VPM_1|NM_000546.6:c.524G>A"
    evidence = {
        key: [
            DatabaseEvidence(
                "MTBP",
                "timeout",
                "pending",
                raw={"analysis_id": "ARCHER-pending"},
            )
        ]
    }

    assert (key, "MTBP") in _protected_remote_evidence_sources(evidence)


def test_application_icon_is_packaged_and_loaded(qt_app):
    window = MainWindow()

    assert window.app_icon_path.exists()
    assert window.app_icon_path.name == "vpm-tolkning-icon.png"
    assert window.windowTitle() == "VPM Tolkning"
    assert ":not(" not in window.styleSheet()
    assert not window.windowIcon().isNull()
    with Image.open(window.app_icon_path) as icon:
        corners = [
            icon.getpixel((0, 0)),
            icon.getpixel((icon.width - 1, 0)),
            icon.getpixel((0, icon.height - 1)),
            icon.getpixel((icon.width - 1, icon.height - 1)),
        ]
    assert all(max(corner[:3]) < 80 for corner in corners)


def test_browser_evidence_merge_replaces_placeholders_for_every_variant(qt_app):
    window = MainWindow()
    window.evidence = {
        "patient-a|variant-a": [
            DatabaseEvidence("OncoKB", "token_required", "API placeholder")
        ],
        "patient-b|variant-b": [
            DatabaseEvidence("OncoKB", "token_required", "API placeholder")
        ],
    }

    window._merge_browser_evidence(
        {
            "patient-a|variant-a": [
                DatabaseEvidence("OncoKB", "found", "Browser result A")
            ],
            "patient-b|variant-b": [
                DatabaseEvidence("OncoKB", "found", "Browser result B")
            ],
        }
    )

    assert window.evidence["patient-a|variant-a"][0].summary == "Browser result A"
    assert window.evidence["patient-b|variant-b"][0].summary == "Browser result B"


def test_database_lookup_scope_can_be_limited_to_included_variants(qt_app, tmp_path):
    window = MainWindow()
    fixture = Path(__file__).parent / "fixtures" / "sample_variants.tsv"
    window.result = VariantProcessor().process(
        fixture, "2026-08-01", tmp_path / "review.xlsx"
    )

    window.included_only_check.setChecked(True)
    assert window._variants_for_search() == [
        variant
        for variant in window.result.included
        if not is_automatic_database_skip(variant)
    ]

    window.included_only_check.setChecked(False)
    expected = [
        variant
        for variant in window.result.variants
        if not is_automatic_database_skip(variant)
    ]
    assert window._variants_for_search() == expected

    skipped = expected[0]
    window.database_skip_keys = {f"{skipped.sample}|{skipped.hgvsc}"}
    assert skipped not in window._variants_for_search()
    assert len(window._variants_for_search()) == len(expected) - 1


def test_green_germline_rows_never_enter_database_search(qt_app, tmp_path):
    window = MainWindow()
    window.result = VariantProcessor().process(
        Path(__file__).parent / "fixtures" / "sample_variants.tsv",
        "2026-09-13",
        tmp_path / "review.xlsx",
    )
    base = window.result.variants[3]
    strong = replace(base, raw={**base.raw, "Germ": 11}, af=0.35)
    weak = replace(
        base,
        source_row=base.source_row + 100,
        hgvsc="NM_000546.6:c.525A>G",
        raw={**base.raw, "HGVSc": "NM_000546.6:c.525A>G", "Germ": 11},
        af=0.10,
    )
    window.result.variants = [strong, weak]
    window.included_only_check.setChecked(False)

    assert window._variants_for_search() == []


def test_resume_scope_keeps_only_variants_with_unfinished_selected_sources(
    qt_app, tmp_path
):
    window = MainWindow()
    window.result = VariantProcessor().process(
        Path(__file__).parent / "fixtures" / "sample_variants.tsv",
        "2026-08-10",
        tmp_path / "review.xlsx",
    )
    window.included_only_check.setChecked(False)
    first = window.result.variants[3]
    second = replace(
        first,
        source_row=first.source_row + 100,
        hgvsc="NM_000546.6:c.525A>G",
        raw={**first.raw, "HGVSc": "NM_000546.6:c.525A>G"},
    )
    window.result.variants = [first, second]
    window.evidence = {
        f"{first.sample}|{first.hgvsc}": [
            DatabaseEvidence("ClinVar", "found", "complete"),
            DatabaseEvidence("OncoKB", "not_found", "complete"),
        ],
        f"{second.sample}|{second.hgvsc}": [
            DatabaseEvidence("ClinVar", "found", "complete"),
            DatabaseEvidence("OncoKB", "error", "retry this source"),
        ],
    }

    pending = window._pending_variants_for_search(["ClinVar", "OncoKB"])

    assert first not in pending
    assert second in pending


def test_log_lines_have_clock_timestamps_and_elapsed_search_time(
    qt_app, monkeypatch
):
    window = MainWindow()
    monkeypatch.setattr("archer_processor.gui.app.time.monotonic", lambda: 225.0)
    window._search_started_at = 100.0

    window._log(f"Search checkpoint ({window._search_elapsed_text()})")

    line = window.log.toPlainText().splitlines()[-1]
    assert re.match(r"^\[\d{2}:\d{2}:\d{2}] ", line)
    assert "2m 05s" in line


def test_normal_search_routes_non_api_login_sources_to_browser_phase(qt_app):
    window = MainWindow()
    for check in window.db_checks.values():
        check.setChecked(False)
    for database in ["COSMIC", "OncoKB", "Franklin", "ClinVar", "MTBP"]:
        window.db_checks[database].setChecked(True)
    window.settings.oncokb_api_key = ""
    window.settings.franklin_api_key = ""

    assert window._selected_browser_databases(api_fallback_only=True) == [
        "COSMIC",
        "OncoKB",
        "Franklin",
        "ClinVar",
        "MTBP",
    ]

    window.settings.oncokb_api_key = "oncokb-token"
    window.settings.franklin_api_key = "franklin-token"
    assert window._selected_browser_databases(api_fallback_only=True) == [
        "COSMIC",
        "OncoKB",
        "Franklin",
        "ClinVar",
        "MTBP",
    ]


def test_database_diagnostics_cover_token_and_manual_statuses(qt_app):
    window = MainWindow()
    diagnostics = DatabaseSearchService(window.settings).database_diagnostics(window.databases)

    assert diagnostics["MTBP"] == "web one-variant reports (login, research-only)"
    assert diagnostics["OncoKB"] in {"token required", "ready"}
    assert diagnostics["Franklin"] in {
        "browser login/public review (Premium API not configured)",
        "ready",
    }
    assert diagnostics["COSMIC"].startswith("browser login")
    assert diagnostics["ClinVar"].startswith("browser summary capture")


def test_main_database_worker_runs_three_browser_lanes_in_parallel(
    qt_app, tmp_path, monkeypatch
):
    variant = VariantProcessor().process(
        Path(__file__).parent / "fixtures" / "sample_variants.tsv",
        "2026-09-07",
        tmp_path / "main-parallel.xlsx",
    ).variants[0]
    key = f"{variant.sample}|{variant.hgvsc}"
    worker = DatabaseWorker(
        [variant],
        [],
        ["Franklin", "MTBP", "COSMIC"],
        tmp_path / "evidence",
        AppSettings(),
    )
    rendezvous = threading.Barrier(3, timeout=2)
    calls = []
    calls_lock = threading.Lock()

    class Service:
        def search_variants(self, variants, databases, *args, **kwargs):
            with calls_lock:
                calls.append((threading.current_thread().name, list(databases)))
            rendezvous.wait()
            return {
                key: [
                    DatabaseEvidence(database, "found", f"{database} result")
                    for database in databases
                ]
            }

    monkeypatch.setattr(worker, "_browser_service", lambda: Service())

    evidence = worker._search_browser_lanes(
        variant.patient_id,
        [variant],
        1,
        f"Patient 1 ({variant.patient_id})",
    )

    assert {tuple(databases) for _, databases in calls} == {
        ("COSMIC",),
        ("Franklin",),
        ("MTBP",),
    }
    assert len({thread_name for thread_name, _ in calls}) == 3
    assert {item.database for item in evidence[key]} == {
        "COSMIC",
        "Franklin",
        "MTBP",
    }


def test_database_worker_completes_all_sources_before_next_patient(
    qt_app, tmp_path, monkeypatch
):
    fixture = Path(__file__).parent / "fixtures" / "sample_variants.tsv"
    result = VariantProcessor().process(
        fixture, "2026-08-01", tmp_path / "review.xlsx"
    )
    variants = result.variants[:2]
    events = []
    report_events = []
    restored_key = f"{variants[0].sample}|{variants[0].hgvsc}"
    restored_evidence = {
        restored_key: [
            DatabaseEvidence(
                "MTBP",
                "timeout",
                "pending",
                raw={"analysis_id": "ARCHER-restored"},
            )
        ]
    }
    prior_snapshots = []

    class FakeReportCoordinator:
        def __init__(self, result, variants, evidence):
            report_events.append("constructed")
            raise AssertionError("evidence searches must not coordinate patient reports")

        def merge(self, incoming):
            raise AssertionError("evidence searches must not merge patient reports")

        def reconcile(self):
            raise AssertionError("evidence searches must not write patient reports")

        def write_patient(self, patient_id):
            raise AssertionError("patient reports must not be written mid-search")

    class FakeApiService:
        def __init__(self, settings):
            pass

        def database_diagnostics(self, databases):
            return {database: "ready" for database in databases}

        @staticmethod
        def variant_key(variant):
            return f"{variant.sample}|{variant.hgvsc}"

        def search_variant(self, variant, databases):
            database = list(databases)[0]
            events.append((variant.patient_id, database))
            return [DatabaseEvidence(database, "found", "test")]

    class FakeBrowserService:
        def __init__(self, **kwargs):
            pass

        def search_variants(
            self,
            patient_variants,
            databases,
            artifact_root,
            *,
            progress,
            completed_sources,
            checkpoint,
            activity=None,
            prior_evidence=None,
        ):
            prior_snapshots.append(prior_evidence)
            patient_id = patient_variants[0].patient_id
            results = {}
            for database in databases:
                events.append((patient_id, database))
                for variant in patient_variants:
                    key = f"{variant.sample}|{variant.hgvsc}"
                    results.setdefault(key, []).append(
                        DatabaseEvidence(database, "found", "test")
                    )
                checkpoint(
                    {
                        f"{variant.sample}|{variant.hgvsc}": [
                            DatabaseEvidence(database, "found", "test")
                        ]
                        for variant in patient_variants
                    }
                )
            return results

    monkeypatch.setattr(
        "archer_processor.gui.app.DatabaseSearchService", FakeApiService
    )
    monkeypatch.setattr(
        "archer_processor.gui.app.BrowserReviewService", FakeBrowserService
    )
    monkeypatch.setattr(
        "archer_processor.gui.app.PatientReportCoordinator", FakeReportCoordinator
    )
    settings = MainWindow().settings
    settings.browser_delay_seconds = 10
    settings.browser_delay_max_seconds = 20
    slept = []
    monkeypatch.setattr("archer_processor.gui.app.time.sleep", slept.append)
    worker = DatabaseWorker(
        variants,
        ["OncoKB"],
        ["COSMIC", "Franklin", "ClinVar", "MTBP"],
        tmp_path / "evidence",
        settings,
        result=result,
        existing_evidence=restored_evidence,
        report_variants=variants,
    )

    finished = []
    progress = []
    worker.finished.connect(finished.append)
    worker.progress.connect(lambda current, total, detail: progress.append((current, total, detail)))
    worker.run()

    expected_databases = {"OncoKB", "COSMIC", "Franklin", "ClinVar", "MTBP"}
    assert {patient for patient, _ in events[:5]} == {variants[0].patient_id}
    assert {database for _, database in events[:5]} == expected_databases
    assert {patient for patient, _ in events[5:]} == {variants[1].patient_id}
    assert {database for _, database in events[5:]} == expected_databases
    assert len(finished) == 1
    assert all(len(items) == 5 for items in finished[0].values())
    assert progress[0][:2] == (0, 2)
    assert progress[-1][:2] == (2, 2)
    # No API query is delayed; the only pause is before patient 2's website phase.
    assert 10 <= sum(slept) <= 20
    assert all(delay <= 0.25 for delay in slept)
    assert report_events == []
    assert prior_snapshots == [restored_evidence] * 8


def test_stop_search_requests_safe_interruption_and_keeps_status(
    qt_app, tmp_path, monkeypatch
):
    window = MainWindow()
    worker = DatabaseWorker([], [], [], tmp_path / "evidence", window.settings)
    worker.request_pause()

    class ActiveThread:
        def __init__(self):
            self.interrupted = False

        def isRunning(self):
            return True

        def requestInterruption(self):
            self.interrupted = True

    thread = ActiveThread()
    window.database_worker = worker
    window.database_thread = thread
    monkeypatch.setattr(window, "_auto_rewrite_workbook", lambda: None)

    window._set_busy("Searching")
    assert window.stop_search_btn.isEnabled()
    window._stop_evidence_search()

    assert thread.interrupted
    assert not worker.pause_control.pause_requested
    assert window.stop_search_btn.text() == "Stopper…"
    assert "already collected" in window.run_progress.detail.text()

    window._search_cancelled()

    assert not window.stop_search_btn.isEnabled()
    assert window.status_badge.text() == "Search stopped"
    assert "kept" in window.run_progress.detail.text()


def test_pause_and_resume_keep_the_same_active_search_queue(qt_app, tmp_path):
    window = MainWindow()
    worker = DatabaseWorker([], [], [], tmp_path / "evidence", window.settings)

    class ActiveThread:
        @staticmethod
        def isRunning():
            return True

    window.database_worker = worker
    window.database_thread = ActiveThread()
    window._set_busy("Searching")

    window._toggle_search_pause()

    assert worker.pause_control.pause_requested
    assert window.pause_search_btn.text() == "Fortsett"
    assert window.status_badge.text() == "Pausing"
    assert "current browser action" in window.run_progress.detail.text()

    window._toggle_search_pause()

    assert not worker.pause_control.pause_requested
    assert window.pause_search_btn.text() == "Pause"
    assert window.status_badge.text() == "Resuming"
