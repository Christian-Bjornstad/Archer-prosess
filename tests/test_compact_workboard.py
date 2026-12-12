import pytest
from PyQt6.QtWidgets import QPushButton

from archer_processor.core.models import DatabaseEvidence, ProcessingResult, VariantRecord
from archer_processor.gui.app import MainWindow
from archer_processor.gui.widgets.patient_details import PatientDetailsDialog


def loaded_window(tmp_path):
    window = MainWindow()
    variants = [VariantRecord(tmp_path / 'demo.tsv', n, f'DEMO-{n}_VPM_A', 'TP53', f'c.{n}G>A') for n in (1, 2)]
    window.result = ProcessingResult(tmp_path / 'demo.tsv', tmp_path / 'review.xlsx', '2026-10-07', variants, [])
    window._update_evidence_summary()
    return window


def test_main_search_uses_checked_patients_and_focus_does_not_change_scope(qt_app, tmp_path, monkeypatch):
    window = loaded_window(tmp_path)
    calls = []
    monkeypatch.setattr(window, '_start_prioritized_search', lambda: calls.append('selected'))
    monkeypatch.setattr(window, '_start_remaining_search', lambda: calls.append('remaining'))
    window.status_matrix.selectRow(0)
    window._start_primary_search()
    assert calls == ['remaining']
    window.status_matrix.set_selected_patients(['DEMO-1'])
    window._start_primary_search()
    assert calls == ['remaining', 'selected']
    window.close()


def test_report_label_exposes_all_or_checked_patient_scope(qt_app, tmp_path):
    window = loaded_window(tmp_path)
    assert 'alle 2' in window.patient_excel_btn.text()
    window.status_matrix.set_selected_patients(['DEMO-1'])
    assert '1 valgt' in window.patient_excel_btn.text()
    assert window._selected_patient_ids() == ['DEMO-1']
    window.status_matrix.selectRow(1)
    assert window._selected_patient_ids() == ['DEMO-1']
    window.close()


@pytest.mark.parametrize('size', [(920, 600), (1024, 640), (1440, 900)])
def test_compact_controls_and_table_fit_short_workstation(qt_app, size):
    window = MainWindow()
    window.resize(*size)
    window._switch_page(1)
    window.show()
    qt_app.processEvents()
    for control in (window.search_btn, window.status_matrix, window.patient_excel_btn, window.search_plan_btn):
        point = control.mapTo(window, control.rect().bottomRight())
        assert point.y() < window.height() - window.status_bar.height()
        assert point.x() < window.width()
        assert control.isVisible()
    assert window.status_matrix.height() >= 150
    assert window.advanced_evidence_content.isHidden()
    window.close()


def test_only_one_visible_pause_stop_pair(qt_app):
    window = MainWindow()
    window._switch_page(1)
    window.show()
    window._set_busy('Searching')
    qt_app.processEvents()
    visible = [b for b in window.findChildren(QPushButton) if b.isVisible()]
    assert window.pause_search_btn is window.run_status_strip.pause_button
    assert window.stop_search_btn is window.run_status_strip.stop_button
    assert len([b for b in visible if b.text() == 'Pause']) == 1
    assert len([b for b in visible if b.text() == 'Stopp']) == 1
    window._set_ready()
    window.close()


def test_open_patient_details_refresh_with_incoming_evidence(qt_app, tmp_path, monkeypatch):
    window = loaded_window(tmp_path)
    variant = window.result.variants[0]
    window.db_checks['ClinVar'].setChecked(True)
    key = f'{variant.sample}|{variant.hgvsc}'
    window.evidence[key] = [DatabaseEvidence('ClinVar', 'error', 'Synthetic failure')]
    window._update_evidence_summary()
    window.status_matrix.setCurrentCell(0, 2)

    def inspect(dialog):
        assert 'Synthetic failure' in dialog.details.toPlainText()
        assert dialog.retry_button.isEnabled()
        window.evidence[key] = [DatabaseEvidence('ClinVar', 'found', 'Synthetic updated result')]
        window._update_evidence_summary()
        assert 'Synthetic updated result' in dialog.details.toPlainText()
        assert 'Synthetic failure' not in dialog.details.toPlainText()
        assert not dialog.retry_button.isEnabled()
        return 0

    monkeypatch.setattr(PatientDetailsDialog, 'exec', inspect)
    window._show_patient_details('DEMO-1')
    window.close()


def test_patient_details_retry_targets_only_displayed_patient(qt_app, tmp_path, monkeypatch):
    window = loaded_window(tmp_path)
    variant = window.result.variants[0]
    window.db_checks['ClinVar'].setChecked(True)
    window.evidence[f'{variant.sample}|{variant.hgvsc}'] = [DatabaseEvidence('ClinVar', 'error', 'Synthetic failure')]
    window._update_evidence_summary()
    window.status_matrix.set_selected_patients(['DEMO-2'])
    calls = []
    monkeypatch.setattr(window, '_start_database_search', lambda **kwargs: calls.append(kwargs))

    def retry(dialog):
        dialog.retry_button.click()
        return 0

    monkeypatch.setattr(PatientDetailsDialog, 'exec', retry)
    window._show_patient_details('DEMO-1')
    assert calls == [{'patient_ids': {'DEMO-1'}, 'retry_failed_only': True}]
    assert window.status_matrix.selected_patients() == ['DEMO-2']
    window.close()


def test_patient_detail_opens_correct_search_without_changing_checked_scope(qt_app, tmp_path, monkeypatch):
    from archer_processor.gui.widgets.search_plan import SearchPlanDialog
    window = loaded_window(tmp_path)
    window.status_matrix.set_selected_patients(['DEMO-1'])
    seen = []

    def inspect(dialog):
        assert dialog.details.toPlainText().startswith("Franklin:")
        dialog.plan_button.click()
        return 1

    def inspect_plan(dialog):
        seen.append((dialog.database.currentText(), dialog.variant.currentData().patient_id))
        return 0

    monkeypatch.setattr(PatientDetailsDialog, 'exec', inspect)
    monkeypatch.setattr(SearchPlanDialog, 'exec', inspect_plan)
    window.status_matrix.cell_activated.emit('DEMO-2', 'Franklin')
    assert seen == [('Franklin', 'DEMO-2')]
    assert window.status_matrix.selected_patients() == ['DEMO-1']
    window.close()


def test_matrix_counts_requested_rows_only_even_with_shared_key(qt_app, tmp_path):
    from dataclasses import replace
    window = loaded_window(tmp_path)
    item = window.result.variants[0]
    window.result.variants = [item, replace(item, source_row=3, matched_rules=["Artifact"]),
                              replace(item, source_row=4, hgvsc="c.11A>T", decision="excluded")]
    window.included_only_check.setChecked(True)
    window.evidence[f"{item.sample}|{item.hgvsc}"] = [DatabaseEvidence("Franklin", "found")]
    window._update_evidence_summary()
    matrix = window.status_matrix
    column = 2 + window.databases.index("Franklin")
    assert matrix.item(0, 1).text() == "1"
    assert matrix.item(0, column).text() == "Treff 1/1"
    assert matrix.item(0, column).background().color().name() == "#d8f3e2"
    window.included_only_check.setChecked(False)
    assert matrix.item(0, 1).text() == "2"
    assert matrix.item(0, column).background().color().name() != "#d8f3e2"
    window.close()


def test_view_filters_keep_patient_scope_and_missing_details(qt_app,tmp_path):
    window = loaded_window(tmp_path)
    for db, checkbox in window.db_checks.items():
        checkbox.setChecked(db == "Franklin")
    first, second = window.result.variants
    window.evidence = {f"{v.sample}|{v.hgvsc}":[DatabaseEvidence("Franklin",status)]
                       for v,status in [(first,"found"),(second,"not_found")]}
    window._refresh_operations_cockpit()
    matrix = window.status_matrix
    matrix.set_selected_patients(["DEMO-1"])
    window.view_choice.setCurrentText("Skjul ferdige")
    assert matrix.isRowHidden(0) and not matrix.isRowHidden(1)
    assert matrix.selected_patients() == ["DEMO-1"]
    assert matrix.item(0, matrix.columnCount()-1).text() == "Klar for vedlegg"
    window.view_choice.setCurrentText("Flest mangler")
    assert matrix.item(0,0).text() == "DEMO-2"
    assert matrix.patient_details("DEMO-2").cells["Franklin"].missing == (second.display_name,)
    assert matrix.selected_patients() == ["DEMO-1"]
    window.close()


def test_click_retry_scoped_to_one_source(qt_app, tmp_path, monkeypatch):
    window = loaded_window(tmp_path)
    v = window.result.variants[0]
    window.evidence = {f"{v.sample}|{v.hgvsc}":[DatabaseEvidence("Franklin","not_found")]}
    window._refresh_operations_cockpit()
    calls = []
    monkeypatch.setattr(window,"_start_database_search",lambda **kwargs: calls.append(kwargs))
    def retry(dialog):
        assert "Franklin" in dialog.retry_button.text()
        assert dialog.retry_button.isEnabled()
        dialog.retry_button.click()
        return 1
    monkeypatch.setattr(PatientDetailsDialog,"exec",retry)
    window._show_patient_details("DEMO-1","Franklin")
    assert calls == [dict(patient_ids={"DEMO-1"},retry_failed_only=True,only_database="Franklin")]
    window.close()


def test_delayed_excel_retry_stops_after_file_or_analysis_changes(qt_app, tmp_path, monkeypatch):
    from archer_processor.gui import app
    window = loaded_window(tmp_path)
    queue, writes = [], []
    path = window.result.output_path
    window.workbook_write_pending = True
    monkeypatch.setattr(app.QTimer, "singleShot", lambda delay, fn:queue.append(fn))
    monkeypatch.setattr(window, "_queue_evidence_workbook_write", lambda:writes.append(path))
    window._queue_locked_save("workbook", path)
    path.write_bytes(b"changed by another user")
    queue.pop()()
    assert not writes
    window._queue_locked_save("workbook", path)
    window._queue_locked_save("workbook", path)
    assert len(queue)==1
    queue.pop()()
    assert writes == [path]
    window._set_ready()
    window._queue_locked_save("workbook", path)
    window.result = None
    queue.pop()()
    assert writes == [path]
    window.close()
