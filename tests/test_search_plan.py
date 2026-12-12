from dataclasses import replace
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from archer_processor.core.models import DatabaseEvidence, VariantRecord
from archer_processor.services.browser_review import BrowserReviewService
from archer_processor.services.settings import AppSettings


def example(dup=False):
    variant = VariantRecord(
        Path("example.tsv"), 2, "DEMO_ID", "GENE", "NM_999999.1:c.10A>T",
        "p.Lys4Ter", genomic_location="chr17:1000", ref_allele="A",
        alt_allele="T", cosmic_id="COSM123, COSV456",
    )
    if dup:
        return replace(variant, hgvsc="NM_999999.1:c.10dup", hgvsp="p.?", alt_allele="ACT")
    return variant


def test_plan_has_specific_values_and_does_not_send_sample_identifiers():
    service = BrowserReviewService()
    assert service.query_plan("ClinVar", example()) == [
        "GENE K4*", "NM_999999.1:c.10A>T", "GENE[gene] AND 17[chr] AND 1000[chrpos37]",
    ]
    dup = example(True)
    plans = {db: service.query_plan(db, dup) for db in ["ClinVar", "MTBP", "Franklin", "OncoKB", "COSMIC"]}
    assert plans["ClinVar"][:3] == ["17:1000:A:ACT(GRCh37)", dup.hgvsc, "GENE c.10dup"]
    assert plans["MTBP"] == [dup.hgvsc, "chr17:g.1000_1001insCT"]
    assert plans["Franklin"] == ["GENE:c.10dup", "chr17-1000 A>ACT"]
    assert plans["COSMIC"] == ["COSM123", "COSV456"]
    assert plans["OncoKB"][0] == "https://www.oncokb.org/hgvsg/17:g.1000_1001insCT?refGenome=GRCh37"
    assert "DEMO_ID" not in repr(plans)


class EmptySearch:
    url = "https://www.ncbi.nlm.nih.gov/clinvar/"
    def __init__(self):
        self.queries = []

    def goto(self, url, **kwargs):
        self.queries.append(parse_qs(urlsplit(url).query)["term"][0])

    def locator(self, selector):
        return self

    def inner_text(self, **kwargs):
        return "No results were found"

    def evaluate_all(self, script):
        return []


def test_clinvar_first_choice_is_used_in_edge_and_dup_is_independent(tmp_path):
    service = BrowserReviewService(search_preferences={"ClinVar": "gene_cdna", "ClinVar:dup": "transcript"})
    for dup, first in [(False, "GENE c.10A>T"), (True, "NM_999999.1:c.10dup")]:
        page = EmptySearch()
        evidence = service._lookup_clinvar_variant(page, example(dup), tmp_path)
        assert page.queries[0] == first
        assert len(set(page.queries)) == len(page.queries)
        assert page.queries == service.query_plan("ClinVar", example(dup))
        assert evidence.raw["query_attempts"] == page.queries


@pytest.mark.parametrize("db,choice,first", [
    ("Franklin", "genomic", "chr17-1000 A>T"),
    ("OncoKB", "genomic", "https://www.oncokb.org/hgvsg/17:g.1000A%3ET?refGenome=GRCh37"),
    ("COSMIC", "cosv", "COSV456"),
    ("MTBP", "genomic", "chr17:g.1000A>T"),
    ("ClinVar", "allele", "17:1000:A:T(GRCh37)"),
])
def test_allowed_preferences_change_first_candidate_only(db, choice, first):
    service = BrowserReviewService(search_preferences={db: choice})
    assert service.query_plan(db, example())[0] == first
    if db == "MTBP":
        assert service._mtbp_initial_query(example())[0] == first
    if db == "COSMIC":
        assert service.query_url(db, example()).endswith("?q=COSV456")
    assert service.query_plan(db, example(True)) == BrowserReviewService().query_plan(db, example(True))


def test_malformed_preferences_are_discarded_with_a_warning():
    path = AppSettings.config_path()
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"search_preferences": {"ClinVar": "https://bad.invalid"}}))
    settings = AppSettings.load()
    assert settings.search_preferences == {}
    assert settings.load_warnings


def test_clinvar_wrong_identity_keeps_reason_without_capturing(tmp_path):
    page = EmptySearch()
    page.url = "https://www.ncbi.nlm.nih.gov/clinvar/variation/1234/"
    page.inner_text = lambda **kw: "NM_999999.1(GENE):c.10A>C\nVariation ID: 1234\n17: 1000 (GRCh37)"
    result = BrowserReviewService(navigation_timeout_ms=1)._lookup_clinvar_variant(page, example(), tmp_path)
    assert result.status == "manual_review"
    assert "cDNA" in result.raw["rejected_records"][0]["reason"]
    assert "screenshot" not in result.raw


def test_failed_navigation_preserves_attempted_query(tmp_path):
    class Interrupted(EmptySearch):
        def goto(self, url, **kwargs):
            raise TimeoutError("no reply")
    result = BrowserReviewService()._lookup_clinvar_variant(Interrupted(), example(), tmp_path)
    assert result.status == "error"
    assert result.raw["query_attempts"] == ["GENE K4*"]


def test_edge_preview_supports_legacy_windows_profile_spelling(monkeypatch, tmp_path):
    monkeypatch.setenv("TEST_VPM_PROFILE", str(tmp_path))
    assert AppSettings.normalize_browser_profile_root("%TEST_VPM_PROFILE%/edge") == str(tmp_path / "edge")


def test_local_editor_previews_without_changing_saved_attempts_or_other_sources(qt_app):
    from archer_processor.gui.widgets.search_plan import SearchPlanDialog
    item = example(True)
    actual = DatabaseEvidence("ClinVar", "not_found", raw={"query_attempts": ["PREVIOUS"]})
    window = SearchPlanDialog(AppSettings(), [item], {"DEMO_ID|NM_999999.1:c.10dup": [actual]})
    assert window.database.currentText() == "ClinVar"
    assert "17:1000:A:ACT(GRCh37)" in window.plan.toPlainText()
    assert "PREVIOUS" in window.history.toPlainText()
    window.choice.setCurrentIndex(window.choice.findData("transcript"))
    assert window.plan.toPlainText().splitlines()[0].endswith("NM_999999.1:c.10dup")
    assert "PREVIOUS" in window.history.toPlainText()
    assert "PREVIOUS" not in window.plan.toPlainText()
    window.save_button.click()
    saved = AppSettings.load()
    assert saved.search_preferences == {"ClinVar:dup": "transcript"}
    assert "DEMO_ID" not in AppSettings.config_path().read_text()
    assert "PREVIOUS" not in AppSettings.config_path().read_text()
    assert actual.raw["query_attempts"] == ["PREVIOUS"]
    window.close()


def test_empty_and_cached_attempts_cannot_be_mistaken_for_sent_queries(qt_app):
    from archer_processor.gui.widgets.search_plan import attempt_text
    item = DatabaseEvidence("MTBP", "error", raw={"query_attempts": ["NOT SENT"], "clicked_queries": []})
    assert "NOT SENT" not in attempt_text(item)
    item = DatabaseEvidence("COSMIC", "found", raw={"query_attempts": ["COSV123"], "cache_hits": ["COSV123"]})
    assert "gjenbrukt" in attempt_text(item).lower()
    item = DatabaseEvidence("Franklin", "error", raw={"query_attempts": ["GENE:c.10A>T"],
        "query_timings": [{"query": "GENE:c.10A>T", "submitted": False}]})
    assert "ikke sendt" in attempt_text(item).lower()


def test_editor_cancels_without_writing_and_resets_both_choices(qt_app):
    from archer_processor.gui.widgets.search_plan import SearchPlanDialog
    settings = AppSettings(search_preferences={"ClinVar:dup": "transcript", "COSMIC": "cosm"},
                           capture_areas={"ClinVar": ["#title"]})
    window = SearchPlanDialog(settings, [example(True)], {})
    window.reset_button.click()
    assert window.choice.currentData() == ""
    assert not window.areas
    assert settings.capture_areas
    window.reject()
    assert not AppSettings.config_path().exists()
    assert settings.search_preferences == {"ClinVar:dup": "transcript", "COSMIC": "cosm"}


def test_area_selection_saves_identifiers_without_pixels(qt_app):
    from PyQt6.QtCore import Qt, QPoint
    from PyQt6.QtGui import QPixmap
    from PyQt6.QtTest import QTest
    from archer_processor.gui.widgets.search_plan import AreaPicker
    image = QPixmap(1000, 800)
    image.fill(Qt.GlobalColor.white)
    boxes = {key: dict(key=key, x=100, y=y, width=640, height=120)
             for key, y in [("#titletop", 40), ("section.data", 530)]}
    picker = AreaPicker(image, dict(width=1000, height=800, boxes=boxes))
    picker.show()
    qt_app.processEvents()
    scale = picker.canvas.width() / 1000
    for y in [80, 550]:
        QTest.mouseClick(picker.canvas, Qt.MouseButton.LeftButton,
                         pos=QPoint(int(300 * scale), int(y * scale)))
    assert picker.keys == ["#titletop", "section.data"]
    assert picker.apply_button.isEnabled()
    picker.close()


def test_mtbp_genomic_only_indel_uses_inserted_bases_not_a_substitution():
    item = replace(example(True), symbol="", hgvsc="", hgvsp="", variant_type="DUP")
    assert BrowserReviewService().query_plan("MTBP", item) == ["chr17:g.1000_1001insCT"]


def test_protein_duplication_uses_dup_preference_when_cdna_is_missing():
    item = replace(example(), hgvsc="", hgvsp="p.Lys4dup")
    service = BrowserReviewService(search_preferences={"COSMIC:dup": "cosv"})
    assert service.query_plan("COSMIC", item)[0] == "COSV456"


def test_settings_persist_through_both_search_workers(qt_app, tmp_path):
    from archer_processor.gui.app import BrowserReviewWorker, DatabaseWorker
    settings = AppSettings(search_preferences={"ClinVar": "transcript"},
                           capture_areas={"ClinVar": ["#summary"]})
    settings.save()
    settings = AppSettings.load()
    common = dict(variants=[example()], settings=settings, artifact_root=tmp_path)
    usual = DatabaseWorker(api_databases=[], browser_databases=["ClinVar"], **common)
    advanced = BrowserReviewWorker(databases=["ClinVar"], **common)
    for service in (usual._browser_service(), advanced._build_service()):
        assert service.query_plan("ClinVar", example())[0] == "NM_999999.1:c.10A>T"
        assert service.capture_areas == {"ClinVar": ["#summary"]}


def test_failure_of_old_session_does_not_erase_saved_attempts(tmp_path):
    from archer_processor.core import VariantProcessor
    from archer_processor.reports import ExcelReportWriter
    from archer_processor.services.processed_workbook import ProcessedWorkbookLoader
    from archer_processor.services.evidence_audit import write_evidence_audit
    path = tmp_path / "demo.xlsx"
    data = VariantProcessor().process(Path(__file__).parent / "fixtures/sample_variants.tsv", "2026-10-07", path)
    variant = data.variants[3]
    key = BrowserReviewService.variant_key(variant)
    result = DatabaseEvidence("ClinVar", "error")
    ExcelReportWriter().write(data, path, evidence={key: [result]})
    write_evidence_audit(tmp_path / "demo_browser_evidence/clinvar", "ClinVar",
                         variant, result, query_attempts=["historic attempt"])
    loaded = ProcessedWorkbookLoader().load(path)
    assert loaded.evidence[key][0].raw["query_attempts"] == ["historic attempt"]


def test_area_editor_add_replace_remove_and_reset(qt_app):
    from archer_processor.gui.widgets.search_plan import SearchPlanDialog
    settings = AppSettings(capture_areas={"ClinVar": ["#title"], "OncoKB": ["#other"]})
    window = SearchPlanDialog(settings, [example(True)], {})
    window.slot_choice.setCurrentIndex(1)
    window.apply_area(["#summary"])
    assert window.areas["ClinVar:2"] == ["#summary"]
    window.apply_area(["#details"])
    assert window.areas["ClinVar:2"] == ["#details"]
    window.slot_choice.setCurrentIndex(0)
    window.remove_area.click()
    assert window.areas == {"ClinVar": ["#details"], "OncoKB": ["#other"]}
    window.reset_area.click()
    assert window.areas == {"OncoKB": ["#other"]}
    assert settings.capture_areas["ClinVar"] == ["#title"]
    window.reject()


def test_reopen_existing_area_and_add_another_from_same_preview(qt_app):
    from PyQt6.QtGui import QPixmap
    from archer_processor.gui.widgets.search_plan import AreaPicker
    boxes = {key: dict(key=key, x=100, y=y, width=640, height=120)
             for key, y in [("#title", 40), ("section.data", 530)]}
    picker = AreaPicker(QPixmap(1000, 800), dict(width=1000, height=800, boxes=boxes))
    picker.restore(["#title"])
    assert picker.apply_button.isEnabled()
    picker.next_button.click()
    assert picker.completed == [["#title"]]
    assert picker.apply_button.isEnabled()  # can finish with the first picture
    assert not picker.next_button.isEnabled()
    picker.pick("section.data")
    assert picker.keys == ["section.data"]
    picker = AreaPicker(QPixmap(1000, 800), dict(width=1000, height=800, boxes=boxes))
    picker.restore(["#removed"])
    assert not picker.apply_button.isEnabled()
    assert "mangler" in picker.info.text()
    picker.close()


def test_comparison_distinguishes_reported_identity_and_input(qt_app):
    from archer_processor.gui.widgets.search_plan import SearchPlanDialog
    from archer_processor.services.browser_review import parse_franklin_page
    v = example()
    result = parse_franklin_page("GENE c.10A>T", v,
        "https://franklin.genoox.com/clinical-db/variant/snpTumor/chr17-1001-A-C")
    window = SearchPlanDialog(AppSettings(), [v], {BrowserReviewService.variant_key(v): [result]})
    window.database.setCurrentText("Franklin")
    assert "1000" in window.requested.text()
    assert "1001" in window.observed.text() and "Avvik" in window.observed.text()
    window.database.setCurrentText("ClinVar")
    assert "1001" not in window.observed.text()
    window.reject()


def test_profile_import_stays_local_until_save_and_signatures_follow_slot(qt_app, tmp_path, monkeypatch):
    from archer_processor.gui.widgets import search_plan as ui
    v = example()
    settings = AppSettings(capture_areas={"COSMIC":["#first"], "COSMIC:2":["#second"]},
                           capture_signatures={"COSMIC":"0"*64,"COSMIC:2":"1"*64})
    window = ui.SearchPlanDialog(settings, [v], {})
    window.database.setCurrentText("COSMIC")
    window.remove_slot()
    assert window.signatures == {"COSMIC":"1"*64}
    path = tmp_path / "rules.json"
    monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *args: (str(path), ""))
    window.export_profile()
    assert v.sample not in path.read_text() and v.hgvsc not in path.read_text()
    window.reset_source()
    monkeypatch.setattr(ui.QFileDialog, "getOpenFileName", lambda *args: (str(path), ""))
    monkeypatch.setattr(ui.QMessageBox, "question", lambda *args: ui.QMessageBox.StandardButton.Yes)
    window.import_profile()
    assert window.signatures == {"COSMIC":"1"*64}
    assert settings.capture_areas["COSMIC"] == ["#first"]
    window.reject()
