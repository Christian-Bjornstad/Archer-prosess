import json

from archer_processor.core import default_artifact_rules
from archer_processor.core.rules import legacy_artifact_rules, v7_artifact_additions
from archer_processor.services import AppSettings
from archer_processor.services.credentials import CredentialStoreError
from archer_processor.reports.who_genes import WHO_DRIVER_GENES, load_who_driver_genes
from openpyxl import Workbook
import pytest


def test_edge_visible_by_default_and_legacy_setting_requires_new_opt_in(tmp_path, monkeypatch):
    config = tmp_path / "config.json"
    monkeypatch.setattr(AppSettings, "config_path", classmethod(lambda cls: config))
    assert AppSettings().browser_background is False
    config.write_text(json.dumps({"browser_background": True, "mtbp_timeout_minutes": 23}))
    settings = AppSettings.load()
    assert not settings.browser_background and settings.mtbp_timeout_minutes == 23
    settings.browser_background = True
    settings.save(update_credentials=False)
    assert AppSettings.load().browser_background is True


def test_who_driver_gene_file_accepts_excel_and_rejects_missing_file(tmp_path):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "WHO"
    sheet.append(["Gen", "Merknad"])
    sheet.append(["TP53", "driver"])
    sheet.append(["RUNX1", "driver"])
    path = tmp_path / "who.xlsx"
    workbook.save(path)

    assert load_who_driver_genes() == WHO_DRIVER_GENES
    assert load_who_driver_genes(path) == frozenset({"TP53", "RUNX1"})
    with pytest.raises(ValueError, match="finnes ikke"):
        load_who_driver_genes(tmp_path / "mangler.xlsx")


def test_who_driver_gene_path_persists(tmp_path, monkeypatch):
    config_path = tmp_path / "config.json"
    monkeypatch.setattr(AppSettings, "config_path", classmethod(lambda cls: config_path))
    monkeypatch.setattr(
        "archer_processor.services.settings.credentials.save_password", lambda *args: None,
    )
    AppSettings(who_driver_genes_path="C:/data/who.xlsx").save()
    assert AppSettings.load().who_driver_genes_path == "C:/data/who.xlsx"


def test_who_driver_genes_accepts_semicolon_csv(tmp_path):
    path = tmp_path / "who.csv"
    path.write_text("Gen;Kilde\nTP53;WHO\nRUNX1;WHO\n", encoding="utf-8")
    assert load_who_driver_genes(path) == frozenset({"TP53", "RUNX1"})


def test_default_browser_delay_range_is_three_to_eight_seconds():
    settings = AppSettings()

    assert settings.browser_delay_seconds == 3
    assert settings.browser_delay_max_seconds == 8


def test_external_history_workbook_is_not_persisted(tmp_path, monkeypatch):
    config_path = tmp_path / "config.json"
    monkeypatch.setattr(AppSettings, "config_path", classmethod(lambda cls: config_path))
    monkeypatch.setattr(
        "archer_processor.services.settings.credentials.save_password",
        lambda *args: None,
    )

    AppSettings().save()
    payload = json.loads(config_path.read_text(encoding="utf-8"))

    assert "history_workbook" not in payload


def test_recent_workbook_path_persists_without_evidence(tmp_path, monkeypatch):
    config_path = tmp_path / "config.json"
    monkeypatch.setattr(AppSettings, "config_path", classmethod(lambda cls: config_path))
    monkeypatch.setattr(
        "archer_processor.services.settings.credentials.save_password",
        lambda *args: None,
    )

    AppSettings(last_processed_workbook="C:/local/review.xlsx").save()
    payload = json.loads(config_path.read_text(encoding="utf-8"))

    assert payload["last_processed_workbook"] == "C:/local/review.xlsx"
    assert payload["offer_recent_analysis"] is True
    assert "evidence" not in payload


def test_login_passwords_use_credential_store_not_json(tmp_path, monkeypatch):
    config_path = tmp_path / "config.json"
    monkeypatch.setattr(AppSettings, "config_path", classmethod(lambda cls: config_path))
    saved = {}
    monkeypatch.setattr(
        "archer_processor.services.settings.credentials.save_password",
        lambda provider, username, password: saved.__setitem__((provider, username), password),
    )
    monkeypatch.setattr(
        "archer_processor.services.settings.credentials.get_saved_password",
        lambda provider, username: saved.get((provider, username), ""),
    )

    settings = AppSettings(
        cosmic_email="cosmic@example.org",
        cosmic_password="cosmic-secret",
        oncokb_email="oncokb@example.org",
        oncokb_password="oncokb-secret",
        franklin_email="franklin@example.org",
        franklin_password="franklin-secret",
        mtbp_email="mtbp@example.org",
        mtbp_password="mtbp-secret",
    )
    settings.save()

    data = json.loads(config_path.read_text(encoding="utf-8"))
    loaded = AppSettings.load()

    assert data["oncokb_email"] == "oncokb@example.org"
    assert data["cosmic_email"] == "cosmic@example.org"
    assert data["franklin_email"] == "franklin@example.org"
    assert data["mtbp_email"] == "mtbp@example.org"
    assert "oncokb_password" not in data
    assert "cosmic_password" not in data
    assert "franklin_password" not in data
    assert "mtbp_password" not in data
    assert loaded.oncokb_password == "oncokb-secret"
    assert loaded.cosmic_password == "cosmic-secret"
    assert loaded.franklin_password == "franklin-secret"
    assert loaded.mtbp_password == "mtbp-secret"


@pytest.mark.parametrize("failed_provider", ["OncoKB", "COSMIC", "Franklin", "MTBP"])
def test_credential_failure_keeps_existing_configuration_unchanged(
    tmp_path, monkeypatch, failed_provider
):
    config_path = tmp_path / "config.json"
    monkeypatch.setattr(AppSettings, "config_path", classmethod(lambda cls: config_path))
    monkeypatch.setattr(
        "archer_processor.services.settings.credentials.save_password", lambda *args: None,
    )
    AppSettings(
        default_output_dir="C:/saved-output",
        who_driver_genes_path="C:/saved-who.xlsx",
        artifact_rules_path="C:/saved-artifacts.xlsx",
    ).save()
    saved_configuration = config_path.read_bytes()

    def fail_credentials(provider, username, password):
        if provider == failed_provider:
            raise CredentialStoreError("Synthetic credential-store failure")

    monkeypatch.setattr(
        "archer_processor.services.settings.credentials.save_password", fail_credentials,
    )
    candidate = AppSettings(
        default_output_dir="C:/unsaved-output",
        who_driver_genes_path="C:/unsaved-who.xlsx",
        artifact_rules_path="C:/unsaved-artifacts.xlsx",
        cosmic_email="synthetic@example.invalid", cosmic_password="synthetic-password",
        oncokb_email="synthetic@example.invalid", oncokb_password="synthetic-password",
        franklin_email="synthetic@example.invalid", franklin_password="synthetic-password",
        mtbp_email="synthetic@example.invalid", mtbp_password="synthetic-password",
    )

    with pytest.raises(CredentialStoreError, match="Synthetic credential-store failure"):
        candidate.save()

    assert config_path.read_bytes() == saved_configuration
    assert b"synthetic-password" not in config_path.read_bytes()


def test_franklin_password_is_ignored_if_present_in_old_config(tmp_path, monkeypatch):
    config_path = tmp_path / "config.json"
    monkeypatch.setattr(AppSettings, "config_path", classmethod(lambda cls: config_path))
    monkeypatch.setattr(
        "archer_processor.services.settings.credentials.get_saved_password",
        lambda provider, username: "",
    )
    config_path.write_text(
        json.dumps({"franklin_email": "user@example.org", "franklin_password": "old-secret"}),
        encoding="utf-8",
    )

    loaded = AppSettings.load()

    assert loaded.franklin_email == "user@example.org"
    assert loaded.franklin_password == ""


def test_browser_delay_range_normalizes_maximum_to_minimum(tmp_path, monkeypatch):
    config_path = tmp_path / "config.json"
    monkeypatch.setattr(AppSettings, "config_path", classmethod(lambda cls: config_path))
    monkeypatch.setattr(
        "archer_processor.services.settings.credentials.get_saved_password",
        lambda provider, username: "",
    )
    config_path.write_text(
        json.dumps(
            {
                "browser_delay_seconds": 25,
                "browser_delay_max_seconds": 20,
            }
        ),
        encoding="utf-8",
    )

    loaded = AppSettings.load()

    assert loaded.browser_delay_seconds == 25
    assert loaded.browser_delay_max_seconds == 25


def test_legacy_fixed_browser_delay_migrates_to_new_range(tmp_path, monkeypatch):
    config_path = tmp_path / "config.json"
    monkeypatch.setattr(AppSettings, "config_path", classmethod(lambda cls: config_path))
    monkeypatch.setattr(
        "archer_processor.services.settings.credentials.get_saved_password",
        lambda provider, username: "",
    )
    config_path.write_text(
        json.dumps({"browser_delay_seconds": 15}),
        encoding="utf-8",
    )

    loaded = AppSettings.load()

    assert loaded.browser_delay_seconds == 3
    assert loaded.browser_delay_max_seconds == 8


def test_former_default_browser_delay_range_migrates(tmp_path, monkeypatch):
    config_path = tmp_path / "config.json"
    monkeypatch.setattr(AppSettings, "config_path", classmethod(lambda cls: config_path))
    monkeypatch.setattr(
        "archer_processor.services.settings.credentials.get_saved_password",
        lambda provider, username: "",
    )
    config_path.write_text(
        json.dumps(
            {
                "browser_delay_seconds": 15,
                "browser_delay_max_seconds": 30,
            }
        ),
        encoding="utf-8",
    )

    loaded = AppSettings.load()

    assert loaded.browser_delay_seconds == 3
    assert loaded.browser_delay_max_seconds == 8


def test_recent_default_browser_delay_range_migrates(tmp_path, monkeypatch):
    config_path = tmp_path / "config.json"
    monkeypatch.setattr(AppSettings, "config_path", classmethod(lambda cls: config_path))
    monkeypatch.setattr(
        "archer_processor.services.settings.credentials.get_saved_password",
        lambda provider, username: "",
    )
    config_path.write_text(
        json.dumps(
            {
                "browser_delay_seconds": 5,
                "browser_delay_max_seconds": 15,
            }
        ),
        encoding="utf-8",
    )

    loaded = AppSettings.load()

    assert loaded.browser_delay_seconds == 3
    assert loaded.browser_delay_max_seconds == 8


def test_previous_default_browser_delay_range_migrates(tmp_path, monkeypatch):
    config_path = tmp_path / "config.json"
    monkeypatch.setattr(AppSettings, "config_path", classmethod(lambda cls: config_path))
    monkeypatch.setattr(
        "archer_processor.services.settings.credentials.get_saved_password",
        lambda provider, username: "",
    )
    config_path.write_text(
        json.dumps(
            {
                "browser_delay_seconds": 10,
                "browser_delay_max_seconds": 20,
            }
        ),
        encoding="utf-8",
    )

    loaded = AppSettings.load()

    assert loaded.browser_delay_seconds == 3
    assert loaded.browser_delay_max_seconds == 8


def test_legacy_four_artifact_defaults_migrate_to_fragmentation_v2_catalog(
    tmp_path, monkeypatch
):
    config_path = tmp_path / "config.json"
    monkeypatch.setattr(AppSettings, "config_path", classmethod(lambda cls: config_path))
    monkeypatch.setattr(
        "archer_processor.services.settings.credentials.get_saved_password",
        lambda provider, username: "",
    )
    config_path.write_text(
        json.dumps(
            {
                "artifact_rules": [
                    {"gene": "FLT3", "hgvsc": "NM_004119.2:c.1419-4dup"},
                    {"gene": "FLT3", "hgvsc": "NM_004119.2:c.1419-4del"},
                    {"gene": "JAK2", "hgvsc": "NM_004972.3:c.3291+16dup"},
                    {"gene": "JAK2", "hgvsc": "NM_004972.3:c.3291+16del"},
                ]
            }
        ),
        encoding="utf-8",
    )

    loaded = AppSettings.load()

    assert loaded.artifact_catalog_version == 4
    assert loaded.artifact_rules == default_artifact_rules()


def test_custom_artifacts_are_preserved_during_catalog_version_migration(
    tmp_path, monkeypatch
):
    config_path = tmp_path / "config.json"
    monkeypatch.setattr(AppSettings, "config_path", classmethod(lambda cls: config_path))
    monkeypatch.setattr(
        "archer_processor.services.settings.credentials.get_saved_password",
        lambda provider, username: "",
    )
    custom = [{"gene": "TP53", "hgvsc": "NM_000546.6:c.524G>A"}]
    config_path.write_text(json.dumps({"artifact_rules": custom}), encoding="utf-8")

    loaded = AppSettings.load()

    assert loaded.artifact_rules == custom + v7_artifact_additions()
    assert loaded.artifact_catalog_version == 4


def test_fragmentation_v2_defaults_migrate_to_v3_catalog(tmp_path, monkeypatch):
    config_path = tmp_path / "config.json"
    monkeypatch.setattr(AppSettings, "config_path", classmethod(lambda cls: config_path))
    monkeypatch.setattr(
        "archer_processor.services.settings.credentials.get_saved_password",
        lambda provider, username: "",
    )
    v1_additions = {
        "NM_004364.4:c.288C>G",
        "NM_004364.4:c.280G>C",
        "NM_004364.4:c.296G>C",
    }
    former_v2 = [
        entry
        for entry in legacy_artifact_rules()
        if entry["hgvsc"] not in v1_additions
    ]
    config_path.write_text(
        json.dumps(
            {
                "artifact_catalog_version": 2,
                "artifact_rules": former_v2,
            }
        ),
        encoding="utf-8",
    )

    loaded = AppSettings.load()

    assert loaded.artifact_catalog_version == 4
    assert loaded.artifact_rules == default_artifact_rules()
