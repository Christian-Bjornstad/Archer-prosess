from dataclasses import replace
from pathlib import Path

import openpyxl
import pytest
from openpyxl import Workbook

from archer_processor.core import (
    FilterEngine,
    VariantProcessor,
    default_artifact_rules,
    production_rules,
)
from archer_processor.core.models import DatabaseEvidence
from archer_processor.core.highlights import is_automatic_database_skip
from archer_processor.io import ArcherTsvReader
from archer_processor.reports import ExcelReportWriter
from archer_processor.services import DatabaseSearchService, ProcessedWorkbookLoader


FIXTURE = Path(__file__).parent / "fixtures" / "sample_variants.tsv"


def test_run_date_comes_from_vpm_folder_and_reaches_review_workbook(tmp_path):
    input_dir = tmp_path / "2026_09_18_VPM" / "analysis"
    input_dir.mkdir(parents=True)
    input_path = input_dir / FIXTURE.name
    input_path.write_bytes(FIXTURE.read_bytes())
    output = tmp_path / "review.xlsx"

    result = VariantProcessor().process(input_path, "2026-01-01", output)
    ExcelReportWriter().write(result, output)

    workbook = openpyxl.load_workbook(output)
    try:
        assert result.run_date == "2026-09-18"
        sheet = workbook["With Artifacts"]
        headers = [cell.value for cell in sheet[1]]
        assert sheet.cell(2, headers.index("Run_dato") + 1).value == "2026_09_18"
    finally:
        workbook.close()


def test_run_date_comes_from_vpm_file_name(tmp_path):
    input_path = tmp_path / "2026_09_18_VPM.tsv"
    input_path.write_bytes(FIXTURE.read_bytes())
    output = tmp_path / "review.xlsx"
    result = VariantProcessor().process(input_path, "2026-01-01", output)
    ExcelReportWriter().write(result, output)
    assert result.run_date == "2026-09-18"
    workbook = openpyxl.load_workbook(output)
    try:
        sheet = workbook["With Artifacts"]
        headers = [cell.value for cell in sheet[1]]
        assert sheet.cell(2, headers.index("Run_dato") + 1).value == "2026_09_18"
    finally:
        workbook.close()


def test_run_date_uses_dated_output_when_input_has_no_run_name(tmp_path):
    output = tmp_path / "2026_09_18_VPM_review.xlsx"
    result = VariantProcessor().process(FIXTURE, "2026-01-01", output)
    assert result.run_date == "2026-09-18"


def test_review_workbook_failed_save_preserves_last_good_file(tmp_path, monkeypatch):
    result = VariantProcessor().process(FIXTURE, "2026-09-15", tmp_path / "review.xlsx")
    output = tmp_path / "review.xlsx"
    output.write_bytes(b"last-good-workbook")

    def interrupted_save(self, candidate):
        Path(candidate).write_bytes(b"partial-workbook")
        raise OSError("network write interrupted")

    monkeypatch.setattr(Workbook, "save", interrupted_save)

    with pytest.raises(OSError, match="network write interrupted"):
        ExcelReportWriter().write(result, output)

    assert output.read_bytes() == b"last-good-workbook"
    assert list(tmp_path.glob("*.tmp.xlsx")) == []


def test_reader_parses_archer_tsv_columns():
    variants = ArcherTsvReader().read(FIXTURE)

    assert len(variants) == 5
    assert variants[0].sample == "26OUM00001_VPM_S1_R1_001"
    assert variants[0].patient_id == "26OUM00001"
    assert variants[0].transcript == "NM_004119.2"
    assert variants[3].af == 0.5333
    assert variants[3].gnomad_af == 0.00001
    assert variants[3].raw["gnomAD AF"] == "0.00001"


def test_production_rules_and_boundaries():
    variants = ArcherTsvReader().read(FIXTURE)
    FilterEngine().apply(variants)

    by_sample = {variant.patient_id: variant for variant in variants}
    assert by_sample["26OUM00001"].decision == "excluded"
    assert by_sample["26OUM00002"].decision == "excluded"
    assert by_sample["26OUM00003"].decision == "excluded"
    assert by_sample["26OUM00004"].warnings
    assert by_sample["26OUM00005"].decision == "excluded"
    assert by_sample["26OUM00005"].warnings


def test_green_germline_variants_are_automatic_database_skips():
    base = ArcherTsvReader().read(FIXTURE)[3]
    strong = replace(base, raw={**base.raw, "Germ": 11}, af=0.35)
    weak = replace(base, raw={**base.raw, "Germ": 11}, af=0.10)
    missing_af = replace(base, raw={**base.raw, "Germ": 11}, af=None)

    assert is_automatic_database_skip(strong)
    assert is_automatic_database_skip(weak)
    assert not is_automatic_database_skip(missing_af)


def test_default_artifact_catalog_includes_fragmentation_v1_and_v2_hgvsc_columns():
    rules = default_artifact_rules()

    assert len(rules) == 51
    assert len({entry["hgvsc"] for entry in rules}) == 51
    assert {
        "NM_004364.4:c.288C>G",
        "NM_004364.4:c.280G>C",
        "NM_004364.4:c.296G>C",
    } <= {entry["hgvsc"] for entry in rules}
    assert {entry["gene"] for entry in rules} >= {
        "ASXL1",
        "ATRX",
        "CBL",
        "CEBPA",
        "DDX41",
        "EZH2",
        "FLT3",
        "JAK2",
        "NOTCH1",
        "NPM1",
        "PTEN",
        "RUNX1",
        "SRSF2",
        "STAG2",
    }


def test_asxl1_1934dup_is_artifact_through_5_5_percent_only():
    variants = ArcherTsvReader().read(FIXTURE)
    at_threshold = variants[1]
    above_threshold = variants[2]
    at_threshold.af = 0.055
    above_threshold.af = 0.055001

    FilterEngine().apply([at_threshold, above_threshold])

    assert at_threshold.decision == "excluded"
    assert "artifact" in at_threshold.matched_rules[0]
    assert above_threshold.decision == "included"


def test_custom_artifact_rules_replace_default_artifact_list():
    variants = ArcherTsvReader().read(FIXTURE)
    rules = production_rules(
        [
            {
                "gene": "TP53",
                "hgvsc": "NM_000546.6:c.524G>A",
                "reason": "Temporary local artifact for testing.",
            }
        ]
    )
    FilterEngine(rules).apply(variants)

    by_sample = {variant.patient_id: variant for variant in variants}
    assert by_sample["26OUM00001"].decision == "included"
    assert by_sample["26OUM00004"].decision == "excluded"
    assert "artifact" in by_sample["26OUM00004"].matched_rules[0]


def test_processor_writes_excel(tmp_path):
    output = tmp_path / "review.xlsx"
    result = VariantProcessor().process(FIXTURE, "2026-07-26", output)
    ExcelReportWriter().write(result, output)

    assert output.exists()
    assert result.total_count == 5
    assert len(result.included) == 1
    assert len(result.excluded) == 4


def test_excel_export_preserves_raw_columns_and_adds_database_columns(tmp_path):
    output = tmp_path / "review.xlsx"
    result = VariantProcessor().process(FIXTURE, "2026-07-26", output)
    variant = result.variants[3]
    evidence = {
        DatabaseSearchService().variant_key(variant): [
            DatabaseEvidence("ClinVar", "found", "ClinVar summary"),
            DatabaseEvidence("gnomAD", "found", "gnomAD summary"),
            DatabaseEvidence("COSMIC", "found", "COSMIC summary"),
            DatabaseEvidence("CIViC", "found", "CIViC summary"),
            DatabaseEvidence("CancerMine", "found", "CancerMine summary"),
            DatabaseEvidence("DGIdb", "found", "DGIdb summary"),
            DatabaseEvidence("ClinGen Allele Registry", "found", "ClinGen summary"),
            DatabaseEvidence("cBioPortal", "found", "cBioPortal summary"),
            DatabaseEvidence("OncoKB", "token_required", "OncoKB token required"),
            DatabaseEvidence("Franklin", "token_required", "Franklin token required"),
            DatabaseEvidence("MTBP", "manual", "MTBP manual"),
            DatabaseEvidence("HSMD", "manual", "HSMD manual"),
        ]
    }

    ExcelReportWriter().write(result, output, evidence=evidence)

    workbook = openpyxl.load_workbook(output)
    assert workbook.sheetnames == ["With Artifacts", "Artifacts Removed", "_Evidence"]
    ws = workbook["With Artifacts"]
    headers = [cell.value for cell in ws[1]]
    raw_headers = list(result.variants[0].raw)
    row = next(
        row for row in ws.iter_rows(min_row=2, values_only=True)
        if row[headers.index("Sample")] == variant.sample
    )
    workbook.close()

    assert headers == [*raw_headers, "Run_dato"]
    assert not any(header.endswith(" Evidence") for header in headers)
    assert row[headers.index("Run_dato")] == "2026_07_26"
    assert workbook.sheetnames[-1] == "_Evidence"
    assert row[headers.index("HGVSc")] == variant.raw["HGVSc"]
    assert "CIViC Evidence" not in headers


def test_review_workbook_sorts_each_patient_by_descending_numeric_percent_af(tmp_path):
    output = tmp_path / "review.xlsx"
    result = VariantProcessor().process(FIXTURE, "2026-09-03", output)
    base = result.variants[3]

    def same_patient_variant(source_row, hgvsc, af):
        sample = f"SYNTHETIC-SORT_VPM_S{source_row}_R1_001"
        raw = {**base.raw, "Sample": sample, "HGVSc": hgvsc, "AF": af}
        return replace(
            base,
            source_row=source_row,
            sample=sample,
            hgvsc=hgvsc,
            af=af,
            raw=raw,
            matched_rules=[],
            decision="included",
        )

    low = same_patient_variant(101, "NM_000546.6:c.100A>G", 0.10)
    missing = same_patient_variant(102, "NM_000546.6:c.200A>G", None)
    high = same_patient_variant(103, "NM_000546.6:c.300A>G", 0.25)
    result.variants = [low, missing, high]

    ExcelReportWriter().write(result, output)

    workbook = openpyxl.load_workbook(output)
    try:
        for sheet_name in ("With Artifacts", "Artifacts Removed"):
            sheet = workbook[sheet_name]
            headers = [cell.value for cell in sheet[1]]
            hgvsc_col = headers.index("HGVSc") + 1
            af_col = headers.index("AF") + 1
            assert [sheet.cell(row, hgvsc_col).value for row in range(2, 5)] == [
                high.hgvsc,
                low.hgvsc,
                missing.hgvsc,
            ]
            assert [sheet.cell(row, af_col).value for row in range(2, 5)] == [
                0.25,
                0.10,
                None,
            ]
            assert sheet.cell(2, af_col).number_format == "0%"
            assert sheet.cell(3, af_col).number_format == "0%"
            assert sheet.cell(2, af_col).font.bold
    finally:
        workbook.close()


def test_review_workbook_omits_who_genes(tmp_path):
    output = tmp_path / "review.xlsx"
    result = VariantProcessor().process(FIXTURE, "2026-09-28", output)
    ExcelReportWriter(frozenset({"RUNX1"})).write(result, output)
    workbook = openpyxl.load_workbook(output)
    try:
        sheet = workbook["With Artifacts"]
        headers = [cell.value for cell in sheet[1]]
        assert "WHO drivergen" not in headers
        assert headers[-1] == "Run_dato"
    finally:
        workbook.close()


def test_legacy_omissions_survive_rewrite_without_a_visible_selector(tmp_path):
    output = tmp_path / "review.xlsx"
    result = VariantProcessor().process(FIXTURE, "2026-07-26", output)
    ExcelReportWriter().write(result, output)
    workbook = openpyxl.load_workbook(output)
    sheet = workbook["With Artifacts"]
    assert sheet["A1"].value == "Sample"
    skipped = f"{sheet['A5'].value}|{sheet.cell(5, [c.value for c in sheet[1]].index('HGVSc') + 1).value}"
    sheet.insert_cols(1)
    sheet["A1"] = "Skip Database Search (X)"
    sheet["A5"] = "x"
    workbook.save(output)
    workbook.close()
    state = ProcessedWorkbookLoader().load(output)
    assert state.database_skip_keys == {skipped}
    ExcelReportWriter().write(state.result, output, database_skip_keys=state.database_skip_keys)
    assert openpyxl.load_workbook(output)["With Artifacts"]["A1"].value == "Sample"
    assert ProcessedWorkbookLoader().load(output).database_skip_keys == {skipped}


def test_excel_export_writes_artifact_removed_sheet(tmp_path):
    output = tmp_path / "review.xlsx"
    result = VariantProcessor().process(FIXTURE, "2026-07-26", output)
    variant = result.variants[3]
    evidence = {
        DatabaseSearchService().variant_key(variant): [
            DatabaseEvidence("ClinVar", "found", "ClinVar summary"),
            DatabaseEvidence("gnomAD", "found", "gnomAD summary"),
            DatabaseEvidence("COSMIC", "found", "COSMIC summary"),
            DatabaseEvidence("CIViC", "found", "CIViC summary"),
            DatabaseEvidence("CancerMine", "found", "CancerMine summary"),
            DatabaseEvidence("DGIdb", "found", "DGIdb summary"),
            DatabaseEvidence("ClinGen Allele Registry", "found", "ClinGen summary"),
            DatabaseEvidence("cBioPortal", "found", "cBioPortal summary"),
            DatabaseEvidence("OncoKB", "token_required", "OncoKB token required"),
            DatabaseEvidence("Franklin", "unauthorized", "Franklin login was rejected"),
            DatabaseEvidence("MTBP", "manual", "MTBP manual"),
            DatabaseEvidence("HSMD", "manual", "HSMD manual"),
        ]
    }

    ExcelReportWriter().write(result, output, evidence=evidence)

    workbook = openpyxl.load_workbook(output)
    with_artifacts = workbook["With Artifacts"]
    artifacts_removed = workbook["Artifacts Removed"]
    with_headers = [cell.value for cell in with_artifacts[1]]
    with_samples = [
        row[with_headers.index("Sample")]
        for row in with_artifacts.iter_rows(min_row=2, values_only=True)
    ]
    removed_samples = [row[0] for row in artifacts_removed.iter_rows(min_row=2, values_only=True)]
    headers = [cell.value for cell in artifacts_removed[1]]
    row = next(row for row in artifacts_removed.iter_rows(min_row=2, values_only=True) if row[0] == variant.sample)
    workbook.close()

    assert "26OUM00001_VPM_S1_R1_001" in with_samples
    assert "26OUM00001_VPM_S1_R1_001" not in removed_samples
    assert not any(header.endswith(" Evidence") for header in headers)
    restored = ProcessedWorkbookLoader().load(output).evidence[DatabaseSearchService().variant_key(variant)]
    assert {item.database: item.status for item in restored}["ClinVar"] == "verification_required"


def test_excel_export_keeps_row_coloring_on_raw_sheets(tmp_path):
    output = tmp_path / "review.xlsx"
    result = VariantProcessor().process(FIXTURE, "2026-07-26", output)
    by_patient = {variant.patient_id: variant for variant in result.variants}
    by_patient["26OUM00004"].raw.update({"Tier I": 3, "Tier II": 3})
    by_patient["26OUM00005"].raw["Germ"] = 10

    ExcelReportWriter().write(result, output)

    workbook = openpyxl.load_workbook(output)
    with_artifacts = workbook["With Artifacts"]
    artifacts_removed = workbook["Artifacts Removed"]
    by_sample = {
        row[0].value: row[0].fill.fgColor.rgb
        for row in with_artifacts.iter_rows(min_row=2)
    }
    removed_by_sample = {
        row[0].value: row[0].fill.fgColor.rgb
        for row in artifacts_removed.iter_rows(min_row=2)
    }
    workbook.close()

    assert by_sample["26OUM00001_VPM_S1_R1_001"] == "00FFC000"
    assert by_sample["26OUM00002_VPM_S2_R1_001"] == "00FFC000"
    assert by_sample["26OUM00005_VPM_S5_R1_001"] == "00FFC000"
    assert removed_by_sample["26OUM00004_VPM_S4_R1_001"] != "00C6EFCE"
    assert "26OUM00005_VPM_S5_R1_001" not in removed_by_sample


def test_excel_export_uses_light_orange_for_asxl1_five_to_five_point_five_percent(
    tmp_path,
):
    output = tmp_path / "review.xlsx"
    result = VariantProcessor().process(FIXTURE, "2026-09-03", output)
    asxl1 = result.variants[1]
    asxl1.af = 0.0525
    FilterEngine().apply([asxl1])

    ExcelReportWriter().write(result, output)

    workbook = openpyxl.load_workbook(output)
    try:
        with_artifacts = workbook["With Artifacts"]
        row = next(
            item
            for item in with_artifacts.iter_rows(min_row=2)
            if item[0].value == asxl1.sample
        )
        assert row[0].fill.fgColor.rgb == "00F4B183"
        removed_samples = {
            item[0].value
            for item in workbook["Artifacts Removed"].iter_rows(min_row=2)
        }
        assert asxl1.sample not in removed_samples
    finally:
        workbook.close()


def test_excel_review_layout_hides_reference_columns_and_keeps_evidence_compact(tmp_path):
    output = tmp_path / "review.xlsx"
    screenshot = tmp_path / "browser-evidence.png"
    screenshot.write_bytes(b"placeholder")
    result = VariantProcessor().process(FIXTURE, "2026-07-26", output)
    variant = result.variants[3]
    evidence = {
        DatabaseSearchService().variant_key(variant): [
            DatabaseEvidence(
                "OncoKB",
                "found",
                "oncogenic=Oncogenic",
                clinical_significance="Oncogenic",
                url="https://www.oncokb.org/example",
                raw={
                    "screenshot": str(screenshot),
                    "captured_at": "2026-08-01T12:00:00+00:00",
                },
            )
        ]
    }

    ExcelReportWriter().write(result, output, evidence=evidence)

    workbook = openpyxl.load_workbook(output)
    ws = workbook["With Artifacts"]
    headers = [cell.value for cell in ws[1]]
    report_column = headers.index("Report") + 1
    assert ws.freeze_panes == "F2"
    assert ws.column_dimensions[openpyxl.utils.get_column_letter(report_column)].hidden
    assert all(not ws.row_dimensions[row].hidden for row in range(2, ws.max_row + 1))
    assert "OncoKB Evidence" not in headers
    assert ws.row_dimensions[5].height == 18
    workbook.close()
