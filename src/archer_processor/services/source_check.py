"""Opt-in Edge smoke test. Only built-in examples can reach this path."""
from pathlib import Path
from tempfile import TemporaryDirectory

from archer_processor.core.models import VariantRecord
from .browser_review import CLINVAR_PROMPT
from .browser_sessions import BrowserSessionStatus
from .capture_validation import validate_capture


def example_variant(db):
    if db in {"COSMIC", "OncoKB"}:
        return VariantRecord(Path("example.tsv"), 1, "VPM-TEST", "BRAF", "NM_004333.6:c.1799T>A",
                             "p.Val600Glu", genomic_location="chr7:140453136",
                             ref_allele="A", alt_allele="T", cosmic_id="COSM476")
    if db in {"Franklin", "ClinVar"}:
        return VariantRecord(Path("example.tsv"), 1, "VPM-TEST", "TP53", "NM_000546.6:c.524G>A",
                             "p.Arg175His", genomic_location="chr17:7578406",
                             ref_allele="C", alt_allele="T")
    raise ValueError("Kilden har ikke et testoppslag.")


def check_source(review, access, db, *, on_access=None):
    session = access.check(db)
    if on_access:
        on_access(session)
    if session.status == "verification_required":
        return "Bekreft i Edge", "Ikke kjørt", "–"
    if session.status not in {"authenticated", "public"}:
        return ("Logg inn" if session.status == "login_required" else "Ikke bekreftet", "Ikke kjørt", "–")
    label = "Innlogget" if session.status == "authenticated" else "Offentlig"
    if db == "MTBP":
        return label, "Kun tilgang", "–"
    variant = example_variant(db)
    with TemporaryDirectory(prefix="vpm-test-") as folder:
        options = {}
        if db == "ClinVar" and getattr(access, "on_verification", None):
            def report(message):
                if message == CLINVAR_PROMPT:
                    access.on_verification(BrowserSessionStatus(db, "verification_required", message))

            options["progress"] = report
        results = review.search_variants([variant], [db], Path(folder), **options)
        item = next((item for items in results.values() for item in items if item.database == db), None)
        if item is None:
            return label, "Ikke kjørt", "–"
        if db == "ClinVar" and item.status == "verification_required":
            if on_access:
                on_access(BrowserSessionStatus(db, "verification_required", item.summary))
            return "Bekreft i Edge", "Utsatt", "–"
        if item.status != "found":
            status = {"not_found":"Ingen treff", "identity_mismatch":"Feil variant",
                      "ambiguous":"Flere mulige", "login_required":"Logg inn",
                      "quota_exhausted":"Kvote brukt", "rate_limited":"Begrenset",
                      "verification_required":"Bekreft i Edge", "timeout":"Tidsavbrudd",
                      "partial_capture":"Ufullstendig", "layout_changed":"Sjekk siden"}.get(item.status, "Ikke bekreftet")
            hint = "Sjekk utsnitt" if item.raw.get("layout_warning") else "–"
            if item.raw.get("failed_frame"):
                hint = f'Bilde {item.raw["failed_frame"]}'
                if item.raw.get("failed_step"):
                    hint += f' · trinn {item.raw["failed_step"]}'
            return label, status, hint
        paths = [row.get("path") for row in item.raw.get("screenshots", [])] or [item.raw.get("screenshot")]
        ok = all(path and validate_capture(Path(path)).valid for path in paths)
        count = "1 bilde OK" if len(paths) == 1 else f"{len(paths)} bilder OK"
        return label, "Treff", count if ok else "Sjekk bilde"
