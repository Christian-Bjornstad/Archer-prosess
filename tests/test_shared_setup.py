from dataclasses import replace

import pytest

from archer_processor.services.settings import AppSettings
from archer_processor.services.profile_store import connect_folder, refresh_profile, save_profile, versions, restore


def test_create_join_switch_and_rollback(tmp_path):
    start = AppSettings(cosmic_password="PRIVATE", cosmic_email="USER", browser_profile_root=str(tmp_path / "SECRET"),
                        last_processed_workbook="PATIENT", search_preferences={"ClinVar":"protein"})
    a, b = tmp_path / "team" / "A", tmp_path / "B"
    first = connect_folder(start, str(a))
    assert first.setup_revision == 1
    assert len(versions(first)) == 1
    for path in a.rglob("*.json"):
        data = path.read_text()
        assert not any(value in data for value in ["USER", "PRIVATE", "PATIENT", "SECRET"])
    colleague = connect_folder(AppSettings(), str(a))
    assert colleague.search_preferences == start.search_preferences
    updated = save_profile(replace(first, search_preferences={"ClinVar":"gene_cdna"}))
    assert AppSettings.load().setup_revision == 2
    assert updated.setup_revision == 2 and len(versions(first)) == 2
    with pytest.raises(ValueError, match="endret"):
        save_profile(replace(colleague, search_preferences={}))
    assert refresh_profile(colleague).search_preferences == updated.search_preferences
    second = connect_folder(updated, str(b))
    assert second.setup_revision == 1
    assert save_profile(replace(second, search_preferences={})).setup_revision == 2
    assert connect_folder(second,str(a)).search_preferences == updated.search_preferences
    restored = restore(updated, 1)
    assert restored.setup_revision == 3 and restored.search_preferences == start.search_preferences
    assert restored.cosmic_password == "PRIVATE"
    assert restore(restored, 0).search_preferences == {}


def test_corrupt_or_missing_share_never_republished(tmp_path):
    a = tmp_path / "team"
    first = connect_folder(AppSettings(), str(a))
    path = next(a.rglob("*.json"))
    path.write_text('{"oops": 1}')
    with pytest.raises(ValueError):
        refresh_profile(first)
    with pytest.raises(ValueError):
        connect_folder(AppSettings(),str(a))
    assert path.read_text() == '{"oops": 1}'
    a.rename(tmp_path / "offline")
    with pytest.raises(OSError):
        refresh_profile(first)
    with pytest.raises(OSError):
        save_profile(first)
    assert not a.exists()


def test_local_history(tmp_path):
    s = save_profile(AppSettings(search_preferences={"ClinVar":"protein"}))
    updated = save_profile(replace(s, search_preferences={"ClinVar":"transcript"}))
    assert restore(updated, s.setup_revision).search_preferences == s.search_preferences


def test_gui_create_switch_join_and_offline_fallback(qt_app, tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QMessageBox
    confirmations = []
    def approve(parent, title, text, **kwargs):
        confirmations.append(text)
        return QMessageBox.StandardButton.Yes
    monkeypatch.setattr(QMessageBox, "question", approve)
    from archer_processor.gui.app import MainWindow
    from archer_processor.gui.widgets.search_plan import SearchPlanDialog

    AppSettings(default_output_dir=str(tmp_path), offer_recent_analysis=False,
                search_preferences={"ClinVar":"allele"}).save()
    w = MainWindow()
    first, second = tmp_path/"team"/"a", tmp_path/"team"/"b"
    w.setup_folder_edit.setText(str(first))
    assert w._save_settings() and w.settings.setup_revision == 1
    d = SearchPlanDialog(w.settings, [], {}, w)
    assert d.save_button.text()=="Lagre for alle"
    d.choice.setCurrentIndex(d.choice.findData("protein"))
    d.save()
    assert "Endret søkerekkefølge" in confirmations[0]
    w.settings = d.settings
    w.setup_folder_edit.setText(str(second))
    assert w._save_settings()
    assert w.settings.setup_revision == 1
    assert w.settings.search_preferences["ClinVar"] == "protein"
    w.close()
    w = MainWindow()
    assert w.settings.setup_folder == str(second.resolve())
    second.rename(tmp_path/"offline")
    assert not w._sync_setup() and "lokale kopi" in w.setup_status.text()
    assert w._save_settings(silent=True)
    assert w.settings.search_preferences["ClinVar"] == "protein"
    w.setup_folder_edit.clear()
    assert w._save_settings()
    assert w.settings.search_preferences == {"ClinVar":"allele"}
    assert not second.exists()
    w.close()
