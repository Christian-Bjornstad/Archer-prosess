from __future__ import annotations

import json
import ntpath
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Any

from archer_processor.core import default_artifact_rules
from archer_processor.core.rules import artifact_filter_rules, legacy_artifact_rules, merge_v7_artifacts
from archer_processor.services import credentials
from archer_processor.services.capture_areas import valid_areas, valid_signatures
from archer_processor.services.search_options import valid_preferences
from archer_processor.services.edge_actions import valid_actions


@dataclass(slots=True)
class AppSettings:
    default_output_dir: str = str(Path.home() / "Desktop")
    who_driver_genes_path: str = ""
    artifact_rules_path: str = ""
    load_warnings: list[str] = field(default_factory=list, metadata={"persist": False})
    clinvar_api_key: str = ""
    cosmic_email: str = ""
    cosmic_password: str = field(default="", repr=False, metadata={"persist": False})
    oncokb_api_key: str = ""
    oncokb_email: str = ""
    oncokb_password: str = field(default="", repr=False, metadata={"persist": False})
    franklin_api_key: str = ""
    franklin_email: str = ""
    franklin_password: str = field(default="", repr=False, metadata={"persist": False})
    mtbp_email: str = ""
    mtbp_password: str = field(default="", repr=False, metadata={"persist": False})
    database_workers: int = 1
    browser_delay_seconds: int = 3
    browser_delay_max_seconds: int = 8
    browser_background: bool = False
    browser_profile_root: str = ""
    mtbp_timeout_minutes: int = 20
    search_included_only: bool = True
    setup_folder: str = ""
    setup_revision: int = 0
    setup_digest: str = ""
    search_preferences: dict[str, str] = field(default_factory=dict)
    edge_actions: dict[str, dict] = field(default_factory=dict)
    capture_signatures: dict[str, str] = field(default_factory=dict)
    capture_areas: dict[str, list[str]] = field(default_factory=dict)
    gnomad_dataset: str = "gnomad_r2_1"
    mtbp_cancer_type: str = "Blood"
    last_processed_workbook: str = ""
    offer_recent_analysis: bool = True
    artifact_catalog_version: int = 4
    artifact_rules: list[dict[str, str]] = field(default_factory=default_artifact_rules)
    enabled_databases: list[str] = field(
        default_factory=lambda: [
            "MTBP",
            "Franklin",
            "ClinVar",
            "OncoKB",
            "COSMIC",
        ]
    )

    @classmethod
    def config_path(cls) -> Path:
        return Path.home() / ".archer-prosess" / "config.json"

    @property
    def browser_profile_root_path(self) -> Path:
        """Selected provider-profile root; blank retains existing sessions."""
        if self.browser_profile_root.strip():
            return Path(self.normalize_browser_profile_root(self.browser_profile_root))
        return Path.home() / ".archer-prosess" / "browser_profiles"

    @staticmethod
    def normalize_browser_profile_root(value: str) -> str:
        """Validate a folder choice without creating or migrating profiles."""
        value = value.strip()
        if not value:
            return ""
        directory = Path(ntpath.expandvars(value)).expanduser()
        if not directory.is_absolute():
            raise ValueError("Velg en absolutt mappebane for Edge-profiler.")
        directory = directory.resolve()
        existing = directory
        while not existing.exists() and existing.parent != existing:
            existing = existing.parent
        if existing.exists() and not existing.is_dir():
            raise ValueError("Edge-profiler må lagres i en mappe, ikke en fil.")
        return str(directory)

    @classmethod
    def load(cls) -> "AppSettings":
        path = cls.config_path()
        if not path.exists():
            return cls()
        try:
            data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Configuration must contain a JSON object")
            data = dict(data)
            defaults = cls()
            warnings = []
            persisted_fields = {
                item.name
                for item in fields(cls)
                if item.metadata.get("persist") is not False
            }
            for name in data.keys() & persisted_fields:
                value, expected = data[name], getattr(defaults, name)
                valid = type(value) is type(expected)
                if name == "capture_areas":
                    valid = valid_areas(value)
                elif name == "search_preferences":
                    valid = valid_preferences(value)
                elif type(expected) is int:
                    valid = type(value) is int and value >= 0
                elif isinstance(expected, list):
                    valid = isinstance(value, list)
                    if valid and name == "enabled_databases":
                        valid = all(isinstance(item, str) and item in defaults.enabled_databases for item in value)
                    elif valid and name == "artifact_rules":
                        valid = all(isinstance(item, dict) and all(isinstance(key, str) and isinstance(entry, str)
                                    for key, entry in item.items()) for item in value)
                        if valid:
                            try:
                                artifact_filter_rules(value)
                            except ValueError:
                                valid = False
                if not valid:
                    data[name] = expected
                    warnings.append(f"Ugyldig innstilling '{name}': standardverdien er brukt. Kontroller Innstillinger.")
            settings = cls(**{key: value for key, value in data.items() if key in persisted_fields})
            # Prior versions wrote True even when the user never opted in.
            if data.get("edge_window_policy") != "visible-by-default":
                settings.browser_background = False
            if not valid_signatures(settings.capture_signatures, settings.capture_areas):
                settings.capture_signatures = {}
                settings.capture_areas = {}
                warnings.append("Ugyldig strukturkontroll. Kontroller bildeutsnittene på nytt.")
            if not valid_actions(settings.edge_actions, settings.capture_areas):
                settings.edge_actions = {}
                settings.capture_areas = {}
                settings.capture_signatures = {}
                warnings.append("Ugyldige Edge-trinn. Kontroller bildeoppsettet.")
            settings.load_warnings = warnings
        except Exception:
            settings = cls()
            settings.load_warnings = ["Innstillingsfilen kunne ikke leses. Standardverdier er brukt; kontroller Innstillinger før behandling."]
            return settings
        # Migrate former defaults to the new 3-8 second website-only range while
        # preserving any delay range the user actually customized.
        legacy_fixed_delay = (
            "browser_delay_max_seconds" not in data
            and settings.browser_delay_seconds == 15
        )
        former_default_range = (
            (settings.browser_delay_seconds, settings.browser_delay_max_seconds)
            in {(15, 30), (10, 20), (5, 15)}
        )
        if legacy_fixed_delay or former_default_range:
            settings.browser_delay_seconds = 3
            settings.browser_delay_max_seconds = 8
        if int(data.get("artifact_catalog_version", 0) or 0) < 2:
            legacy_hgvsc = {
                "NM_004119.2:c.1419-4dup",
                "NM_004119.2:c.1419-4del",
                "NM_004972.3:c.3291+16dup",
                "NM_004972.3:c.3291+16del",
            }
            configured_hgvsc = {
                str(entry.get("hgvsc") or "").strip()
                for entry in settings.artifact_rules
            }
            if configured_hgvsc == legacy_hgvsc:
                settings.artifact_rules = default_artifact_rules()
            settings.artifact_catalog_version = 2
        if int(data.get("artifact_catalog_version", 0) or 0) < 3:
            fragmentation_v1_additions = {
                "NM_004364.4:c.288C>G",
                "NM_004364.4:c.280G>C",
                "NM_004364.4:c.296G>C",
            }
            former_v2_hgvsc = {
                str(entry.get("hgvsc") or "").strip()
                for entry in legacy_artifact_rules()
                if str(entry.get("hgvsc") or "").strip()
                not in fragmentation_v1_additions
            }
            configured_hgvsc = {
                str(entry.get("hgvsc") or "").strip()
                for entry in settings.artifact_rules
            }
            if configured_hgvsc == former_v2_hgvsc:
                settings.artifact_rules = default_artifact_rules()
            settings.artifact_catalog_version = 3
        if int(data.get("artifact_catalog_version", 0) or 0) < 4:
            settings.artifact_rules = merge_v7_artifacts(settings.artifact_rules)
            settings.artifact_catalog_version = 4
        settings.browser_delay_seconds = max(0, int(settings.browser_delay_seconds))
        settings.browser_delay_max_seconds = max(
            settings.browser_delay_seconds,
            int(settings.browser_delay_max_seconds),
        )
        try:
            settings.oncokb_password = credentials.get_saved_password(
                "OncoKB", settings.oncokb_email
            )
            settings.cosmic_password = credentials.get_saved_password(
                "COSMIC", settings.cosmic_email
            )
            settings.franklin_password = credentials.get_saved_password(
                "Franklin", settings.franklin_email
            )
            settings.mtbp_password = credentials.get_saved_password(
                "MTBP", settings.mtbp_email
            )
        except Exception:
            pass
        return settings

    def save(self, *, update_credentials: bool = True) -> None:
        if not valid_areas(self.capture_areas) or not valid_signatures(self.capture_signatures, self.capture_areas):
            raise ValueError("Ugyldig bildeutsnitt. Velg utsnitt på nytt.")
        if not valid_actions(self.edge_actions, self.capture_areas):
            raise ValueError("Ugyldig oppsett for Edge.")
        if not valid_preferences(self.search_preferences):
            raise ValueError("Ugyldig søkevalg. Gjenopprett standardvalgene.")
        self.browser_profile_root = self.normalize_browser_profile_root(self.browser_profile_root)
        self.browser_delay_seconds = max(0, int(self.browser_delay_seconds))
        self.browser_delay_max_seconds = max(
            self.browser_delay_seconds,
            int(self.browser_delay_max_seconds),
        )
        path = self.config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        data = asdict(self)
        data["edge_window_policy"] = "visible-by-default"
        for item in fields(self):
            if item.metadata.get("persist") is False:
                data.pop(item.name, None)
        # A managed credential store can reject a save. Keep the previous
        # configuration until every password has been accepted.
        if update_credentials:
            credentials.save_password("OncoKB", self.oncokb_email, self.oncokb_password)
            credentials.save_password("COSMIC", self.cosmic_email, self.cosmic_password)
            credentials.save_password("Franklin", self.franklin_email, self.franklin_password)
            credentials.save_password("MTBP", self.mtbp_email, self.mtbp_password)
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(data, indent=2), encoding="utf-8")
        temporary.replace(path)
