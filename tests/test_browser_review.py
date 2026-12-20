from pathlib import Path
import json

import pytest
from PIL import Image

from archer_processor.io import ArcherTsvReader
from archer_processor.services.capture_validation import CaptureValidation, IncompleteCaptureError
from archer_processor.core.models import DatabaseEvidence, VariantRecord
from archer_processor.services.browser_review import (
    BrowserReviewCancelled,
    BrowserReviewService,
    FRANKLIN_HOME_URL,
    MTBP_REPORTS_URL,
    _cosmic_identifier,
    _cosmic_identifiers,
    _cosmic_numeric_id,
    _cosmic_source_url,
    _clinvar_identity,
    _clinvar_queries,
    _expanded_capture_box,
    _franklin_queries,
    _mtbp_genomic_query,
    _mtbp_query_rejected,
    _mtbp_retry_query,
    _mtbp_screenshot_row_matches,
    _mtbp_unmapped_queries,
    _mtbp_uncertain_submission_evidence,
    _mtbp_variant_query,
    _oncokb_query_urls,
    parse_franklin_page,
    parse_mtbp_report,
    parse_oncokb_page,
)
from archer_processor.services.provider_failures import (
    ProviderFailureKind,
    ProviderLookupError,
)


VALID_CAPTURE = lambda _: CaptureValidation(True, "ok", 800, 500, 10.0)


def test_mtbp_variant_capture_uses_direct_fallback_when_report_crop_fails(tmp_path, monkeypatch):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(profile_root=tmp_path)
    full_report = tmp_path / "patient-report.png"
    direct_image = tmp_path / "variant.png"
    attempts = []

    def failed_crop(*args):
        attempts.append("crop")
        raise IncompleteCaptureError(CaptureValidation(False, "missing row", 0, 0, 0.0))

    def direct_capture(*args):
        attempts.append("direct")
        return direct_image

    monkeypatch.setattr(service, "_crop_mtbp_variant_from_report", failed_crop)
    monkeypatch.setattr(service, "_capture_mtbp_variant_screenshot", direct_capture)

    assert service._capture_mtbp_variant_with_fallback(
        object(), variant, tmp_path, full_report
    ) == direct_image
    assert attempts == ["crop", "direct"]


FIXTURE = Path(__file__).parent / "fixtures" / "sample_variants.tsv"


def test_expanded_capture_box_adds_margins_and_clamps_to_document():
    assert _expanded_capture_box(
        {"x": 10, "y": 20, "width": 100, "height": 80},
        {"x": 0, "y": 0, "width": 500, "height": 400},
    ) == {"x": 0.0, "y": 0.0, "width": 142.0, "height": 124.0}
    assert _expanded_capture_box(
        {"x": 450, "y": 350, "width": 45, "height": 45},
        {"x": 0, "y": 0, "width": 500, "height": 400},
    ) == {"x": 418.0, "y": 326.0, "width": 82.0, "height": 74.0}


def test_browser_query_urls_use_normalized_variant_identity(tmp_path):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(profile_root=tmp_path)

    assert service.query_url("OncoKB", variant) == (
        "https://www.oncokb.org/gene/TP53/somatic/R175H"
    )
    assert service.query_url("Franklin", variant) == (
        "https://franklin.genoox.com/clinical-db/home"
    )
    assert service.query_url("MTBP", variant) == "https://mtbp.org/analyse/"
    assert service.query_url("ClinVar", variant).startswith(
        "https://www.ncbi.nlm.nih.gov/clinvar/?term="
    )
    assert service.query_url("COSMIC", variant) == (
        "https://cancer.sanger.ac.uk/cosmic/search?q=COSM10648"
    )
    with pytest.raises(ValueError, match="Unsupported browser database"):
        service.login_url("HSMD")


def test_browser_sources_use_canonical_order_with_mtbp_last(tmp_path, monkeypatch):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(
        profile_root=tmp_path,
        request_delay_ms=0,
        request_delay_max_ms=0,
        provider_switch_delay_ms=0,
    )
    visited = []

    def record(
        database, variants, artifact_directory, *, progress, prior_evidence=None
    ):
        visited.append(database)
        return {}

    monkeypatch.setattr(service, "_search_database", record)
    service.search_variants(
        [variant], ["MTBP", "Franklin", "OncoKB", "COSMIC"], tmp_path / "audit"
    )

    assert visited == ["COSMIC", "OncoKB", "Franklin", "MTBP"]


def test_green_germline_variant_is_blocked_at_browser_service_boundary(
    tmp_path, monkeypatch
):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    variant.raw = {**variant.raw, "Germ": 11}
    variant.af = 0.35
    service = BrowserReviewService(profile_root=tmp_path)
    monkeypatch.setattr(
        service,
        "_search_database",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("provider must not receive Germline variant")
        ),
    )

    results = service.search_variants(
        [variant], ["ClinVar"], tmp_path / "evidence"
    )

    assert results[service.variant_key(variant)] == []


def test_browser_review_reports_provider_with_progress(tmp_path, monkeypatch):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(
        profile_root=tmp_path,
        request_delay_ms=0,
        request_delay_max_ms=0,
        provider_switch_delay_ms=0,
    )
    seen = []

    def record(
        database, variants, artifact_directory, *, progress, prior_evidence=None
    ):
        return {
            service.variant_key(variant): DatabaseEvidence(
                database, "not_found", "synthetic"
            )
        }

    monkeypatch.setattr(service, "_search_database", record)
    service.search_variants(
        [variant],
        ["Franklin"],
        tmp_path / "audit",
        activity=lambda database, message: seen.append((database, message)),
    )

    assert seen[0][0] == "Franklin"
    assert "starting" in seen[0][1].casefold()
    assert seen[-1] == ("Franklin", "Provider finished")


def test_browser_review_logs_queryable_result_and_provider_summary(
    tmp_path, monkeypatch
):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(
        profile_root=tmp_path,
        request_delay_ms=0,
        request_delay_max_ms=0,
        provider_switch_delay_ms=0,
    )
    messages = []

    monkeypatch.setattr(
        service,
        "_search_database",
        lambda database, variants, artifact_directory, *, progress, prior_evidence=None: {
            service.variant_key(variant): DatabaseEvidence(
                database,
                "not_found",
                "No OncoKB web result for the requested variant.",
            )
        },
    )

    service.search_variants(
        [variant], ["OncoKB"], tmp_path / "audit", progress=messages.append
    )

    result = next(message for message in messages if message.startswith("RESULT |"))
    summary = next(message for message in messages if message.startswith("SUMMARY |"))
    assert "source=OncoKB" in result
    assert "status=not_found" in result
    assert "retryable=no" in result
    assert "reason=No OncoKB web result" in result
    assert "source=OncoKB" in summary
    assert "total=1" in summary
    assert "not_found=1" in summary
    assert "retryable=0" in summary


def test_browser_review_persists_terminal_failure_before_checkpoint(
    tmp_path, monkeypatch
):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(
        profile_root=tmp_path,
        request_delay_ms=0,
        request_delay_max_ms=0,
        provider_switch_delay_ms=0,
    )
    key = service.variant_key(variant)
    checkpoints = []

    monkeypatch.setattr(
        service,
        "_search_database",
        lambda *args, **kwargs: {
            key: DatabaseEvidence(
                "OncoKB",
                "error",
                "site unavailable",
                accession="TP53:R175H",
                raw={"failure_stage": "waiting", "query_attempts": ["TP53:R175H"]},
            )
        },
    )

    service.search_variants(
        [variant],
        ["OncoKB"],
        tmp_path / "evidence",
        checkpoint=lambda result: checkpoints.append(
            list((tmp_path / "evidence" / "oncokb").glob("*.audit.json"))
        ),
    )

    assert len(checkpoints) == 1
    assert len(checkpoints[0]) == 1
    payload = json.loads(checkpoints[0][0].read_text(encoding="utf-8"))
    assert payload["status"] == "error"
    assert payload["retryable"] is True
    assert payload["query_attempts"] == ["TP53:R175H"]


def test_browser_review_audit_write_failure_keeps_result_and_checkpoint(
    tmp_path, monkeypatch
):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(
        profile_root=tmp_path,
        request_delay_ms=0,
        request_delay_max_ms=0,
        provider_switch_delay_ms=0,
    )
    key = service.variant_key(variant)
    checkpoints = []
    messages = []
    monkeypatch.setattr(
        service,
        "_search_database",
        lambda *args, **kwargs: {
            key: DatabaseEvidence("OncoKB", "not_found", "no exact result")
        },
    )
    monkeypatch.setattr(
        "archer_processor.services.browser_review.write_evidence_audit",
        lambda *args, **kwargs: (_ for _ in ()).throw(OSError("disk unavailable")),
    )

    results = service.search_variants(
        [variant],
        ["OncoKB"],
        tmp_path / "evidence",
        progress=messages.append,
        checkpoint=checkpoints.append,
    )

    assert results[key][0].status == "not_found"
    assert len(checkpoints) == 1
    assert any("audit" in message.casefold() and "disk unavailable" in message for message in messages)


def test_browser_resume_skips_completed_sources_and_checkpoints_each_provider(
    tmp_path, monkeypatch
):
    variants = ArcherTsvReader().read(FIXTURE)[3:5]
    service = BrowserReviewService(
        profile_root=tmp_path,
        request_delay_ms=0,
        request_delay_max_ms=0,
        provider_switch_delay_ms=0,
    )
    first_key = service.variant_key(variants[0])
    calls = []

    def record(
        database, pending, artifact_directory, *, progress, prior_evidence=None
    ):
        calls.append((database, [service.variant_key(variant) for variant in pending]))
        return {
            service.variant_key(variant): DatabaseEvidence(
                database, "found", "complete"
            )
            for variant in pending
        }

    monkeypatch.setattr(service, "_search_database", record)
    checkpoints = []

    results = service.search_variants(
        variants,
        ["COSMIC", "ClinVar"],
        tmp_path / "audit",
        completed_sources={(first_key, "COSMIC")},
        checkpoint=checkpoints.append,
    )

    assert calls == [
        ("COSMIC", [service.variant_key(variants[1])]),
        ("ClinVar", [service.variant_key(variant) for variant in variants]),
    ]
    assert len(checkpoints) == 2
    assert results[first_key][0].database == "ClinVar"


def test_cosmic_identifier_uses_first_archer_cosmic_id():
    assert _cosmic_identifier("COSM476; COSV56056643") == "COSM476"
    assert _cosmic_identifiers("COSM476; COSV56056643, COSM476") == [
        "COSM476",
        "COSV56056643",
    ]
    assert _cosmic_numeric_id("COSM476; COSV56056643") == "476"
    assert _cosmic_numeric_id("") == ""


def test_cosmic_without_any_input_ids_does_not_start_browser(tmp_path, monkeypatch):
    variants = ArcherTsvReader().read(FIXTURE)[3:5]
    for variant in variants:
        variant.cosmic_id = ""
    service = BrowserReviewService(profile_root=tmp_path)
    monkeypatch.setattr(
        service,
        "_browser_api",
        lambda: pytest.fail("COSMIC browser must not start without input IDs"),
    )

    results = service._search_cosmic(
        variants, tmp_path / "cosmic", progress=None
    )

    assert set(results) == {service.variant_key(variant) for variant in variants}
    assert all(evidence.status == "not_applicable" for evidence in results.values())
    assert all(evidence.raw["query_attempts"] == [] for evidence in results.values())


def test_cosmic_lookup_tries_each_identifier_until_verified_match(
    tmp_path, monkeypatch
):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    variant.cosmic_id = "COSM111; COSV222"
    service = BrowserReviewService(profile_root=tmp_path)
    attempts = []

    def lookup(page, candidate, query_url, artifact_directory, *, progress):
        attempts.append(candidate.cosmic_id)
        return DatabaseEvidence(
            "COSMIC",
            "found" if candidate.cosmic_id == "COSV222" else "not_found",
            "matched" if candidate.cosmic_id == "COSV222" else "missing",
            accession=candidate.cosmic_id,
        )

    monkeypatch.setattr(service, "_lookup_cosmic_with_retry", lookup)

    evidence = service._lookup_cosmic_variant(
        object(), variant, tmp_path / "cosmic", progress=None
    )

    assert attempts == ["COSM111", "COSV222"]
    assert evidence.status == "found"
    assert evidence.accession == "COSV222"
    assert evidence.raw["query_attempts"] == ["COSM111", "COSV222"]


def test_cosmic_without_identifier_does_not_use_genomic_fallback(
    tmp_path, monkeypatch
):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    variant.cosmic_id = ""
    service = BrowserReviewService(profile_root=tmp_path)

    def unexpected_lookup(*args, **kwargs):
        raise AssertionError("COSMIC lookup must not run without a COSMIC-ID")

    monkeypatch.setattr(service, "_lookup_cosmic_with_retry", unexpected_lookup)
    evidence = service._lookup_cosmic_variant(
        object(), variant, tmp_path / "cosmic", progress=None
    )

    assert evidence.status == "not_applicable"
    assert evidence.summary == "ingen COSMIC-ID"
    assert evidence.raw["query_attempts"] == []


def test_cosmic_stops_after_all_identifiers_miss(
    tmp_path, monkeypatch
):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    variant.cosmic_id = "COSM111; COSV222"
    service = BrowserReviewService(profile_root=tmp_path)
    identifier_attempts = []

    def identifier_lookup(
        page, candidate, query_url, artifact_directory, *, progress
    ):
        identifier_attempts.append(candidate.cosmic_id)
        return DatabaseEvidence(
            "COSMIC",
            "not_found",
            "identifier did not resolve",
            accession=candidate.cosmic_id,
            raw={"failure_kind": ProviderFailureKind.NOT_FOUND.value},
        )

    monkeypatch.setattr(service, "_lookup_cosmic_with_retry", identifier_lookup)

    evidence = service._lookup_cosmic_variant(
        object(), variant, tmp_path / "cosmic", progress=None
    )

    assert identifier_attempts == ["COSM111", "COSV222"]
    assert evidence.status == "not_found"
    assert evidence.accession == "COSV222"
    assert evidence.raw["query_attempts"] == ["COSM111", "COSV222"]


def test_cosmic_cache_returns_independent_evidence_objects(tmp_path, monkeypatch):
    from dataclasses import replace

    first = ArcherTsvReader().read(FIXTURE)[3]
    first.cosmic_id = "COSM10648"
    second = replace(first, sample="second-patient-sample")
    service = BrowserReviewService(profile_root=tmp_path)
    calls = []

    def lookup(page, candidate, query_url, artifact_directory, *, progress):
        calls.append(candidate.cosmic_id)
        return DatabaseEvidence(
            "COSMIC",
            "found",
            "matched",
            accession=candidate.cosmic_id,
            raw={"screenshots": [{"path": "shared.png"}]},
        )

    monkeypatch.setattr(service, "_lookup_cosmic_with_retry", lookup)

    first_result = service._lookup_cosmic_variant(
        object(), first, tmp_path, progress=None
    )
    second_result = service._lookup_cosmic_variant(
        object(), second, tmp_path, progress=None
    )
    second_result.raw["query_attempts"].append("mutated")

    assert calls == ["COSM10648"]
    assert first_result is not second_result
    assert first_result.raw["query_attempts"] == ["COSM10648"]


def test_cosmic_identifier_result_ignores_available_genomic_coordinates(
    tmp_path, monkeypatch
):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    variant.cosmic_id = "COSM111"
    service = BrowserReviewService(profile_root=tmp_path)
    monkeypatch.setattr(
        service,
        "_lookup_cosmic_with_retry",
        lambda page, candidate, query_url, artifact_directory, *, progress: (
            DatabaseEvidence("COSMIC", "not_found", "missing")
        ),
    )

    evidence = service._lookup_cosmic_variant(
        object(), variant, tmp_path / "cosmic", progress=None
    )

    assert evidence.status == "not_found"
    assert "query_attempt_results" in evidence.raw
    assert evidence.raw["query_attempt_results"][-1]["status"] == "not_found"


def test_cosmic_search_resolves_canonical_internal_mutation_id(tmp_path):
    variant = VariantRecord(
        source_file=Path("synthetic.tsv"),
        source_row=1,
        sample="SYNTHETIC-COSMIC_VPM_S1_R1_001",
        symbol="ASXL1",
        hgvsc="NM_015338.5:c.1934dup",
        cosmic_id="COSM1411076",
    )
    service = BrowserReviewService(profile_root=tmp_path, navigation_timeout_ms=500)
    grch38 = (
        "https://cancer.sanger.ac.uk/cosmic/mutation/overview"
        "?id=139096009&merge=1411076"
    )
    grch37 = (
        "https://cancer.sanger.ac.uk/cosmic/mutation/overview"
        "?cosm=COSM34210&genome=37&id=43598117&trans=ASXL1"
    )

    class Links:
        def __init__(self, values):
            self.values = values

        def evaluate_all(self, script):
            return self.values

        def wait_for(self, *, state, timeout):
            assert state == "visible"

    class Page:
        url = "https://cancer.sanger.ac.uk/cosmic/search?q=COSM1411076"

        def locator(self, selector):
            if selector == "a[href*='/cosmic/mutation/overview']":
                return Links([grch38])
            if selector == "a[href*='genome=37'][href*='id=']":
                return Links([grch37])
            if selector == "a[href*='genome=37']":
                return Links([{"href": grch37, "text": "GRCh37 ✔"}])
            raise AssertionError(selector)

        def goto(self, url, **kwargs):
            self.url = url

        def wait_for_timeout(self, milliseconds):
            pass

    page = Page()
    service._resolve_cosmic_mutation_page(page, variant)

    assert page.url == grch37
    assert _cosmic_source_url(page.url, variant.cosmic_id) == grch37


def test_cosmic_explicitly_selects_global_grch37_menu_option(tmp_path):
    service = BrowserReviewService(profile_root=tmp_path, navigation_timeout_ms=500)

    class Links:
        def __init__(self, page):
            self.page = page

        def evaluate_all(self, script):
            selected = "genome=37" in self.page.url
            return [{
                "href": "https://cancer.sanger.ac.uk/cosmic/login?genome=37",
                "text": "GRCh37 ✔" if selected else "GRCh37",
            }]

    class Page:
        url = "https://cancer.sanger.ac.uk/cosmic/login"

        def __init__(self):
            self.visited = []

        def locator(self, selector):
            assert selector == "a[href*='genome=37']"
            return Links(self)

        def goto(self, url, **kwargs):
            self.url = url
            self.visited.append(url)

        def wait_for_timeout(self, milliseconds):
            pass

    page = Page()
    service._ensure_cosmic_grch37(page)

    assert page.visited == [
        "https://cancer.sanger.ac.uk/cosmic/login?genome=37"
    ]
    service._verify_cosmic_grch37(page)


def test_cosmic_accepts_selected_grch37_after_canonical_redirect(tmp_path):
    service = BrowserReviewService(profile_root=tmp_path)

    class Links:
        def evaluate_all(self, script):
            return [{"href": "?genome=37", "text": "GRCh37 ✔"}]

    class Page:
        url = (
            "https://cancer.sanger.ac.uk/cosmic/mutation/overview"
            "?cosm=COSM476&id=25001834&trans=BRAF"
        )

        def locator(self, selector):
            return Links()

    service._verify_cosmic_grch37(Page())


def test_cosmic_rejects_explicit_grch38_even_when_grch37_menu_is_selected(tmp_path):
    service = BrowserReviewService(profile_root=tmp_path)

    class Links:
        def evaluate_all(self, script):
            return [{"href": "?genome=37", "text": "GRCh37 ✔"}]

    class Page:
        url = "https://cancer.sanger.ac.uk/cosmic/mutation/overview?genome=38"

        def locator(self, selector):
            return Links()

    with pytest.raises(RuntimeError, match="GRCh37"):
        service._verify_cosmic_grch37(Page())


def test_cosmic_rejects_result_when_grch37_is_not_selected(tmp_path):
    service = BrowserReviewService(profile_root=tmp_path)

    class Links:
        def evaluate_all(self, script):
            return [{"href": "?genome=37", "text": "GRCh37"}]

    class Page:
        url = "https://cancer.sanger.ac.uk/cosmic/mutation/overview?genome=38"

        def locator(self, selector):
            return Links()

    with pytest.raises(RuntimeError, match="GRCh37"):
        service._verify_cosmic_grch37(Page())


def test_cosmic_lookup_retries_transient_render_failure(tmp_path, monkeypatch):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(profile_root=tmp_path, navigation_timeout_ms=100)
    attempts = []

    class Page:
        url = "https://cancer.sanger.ac.uk/cosmic/search?q=COSM10648"

        def goto(self, url, **kwargs):
            self.url = url
            attempts.append(url)

        def wait_for_timeout(self, milliseconds):
            pass

    page = Page()
    waits = 0

    monkeypatch.setattr(service, "_resolve_cosmic_mutation_page", lambda page, variant: None)

    def wait_for_result(page):
        nonlocal waits
        waits += 1
        if waits == 1:
            raise TimeoutError("transient render")

    monkeypatch.setattr(service, "_wait_for_cosmic_result", wait_for_result)
    monkeypatch.setattr(
        service,
        "_capture_cosmic_result",
        lambda variant, page, directory: DatabaseEvidence("COSMIC", "found", "ok"),
    )

    evidence = service._lookup_cosmic_with_retry(
        page,
        variant,
        service.query_url("COSMIC", variant),
        tmp_path / "cosmic",
        progress=None,
    )

    assert evidence.status == "found"
    assert len(attempts) == 2


def test_cosmic_lookup_does_not_retry_user_cancellation(tmp_path, monkeypatch):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(profile_root=tmp_path)
    gotos = []

    class Page:
        url = ""

        def goto(self, url, **kwargs):
            gotos.append(url)

        def wait_for_timeout(self, milliseconds):
            pass

    monkeypatch.setattr(
        service,
        "_resolve_cosmic_mutation_page",
        lambda page, variant: (_ for _ in ()).throw(BrowserReviewCancelled()),
    )

    with pytest.raises(BrowserReviewCancelled):
        service._lookup_cosmic_with_retry(
            Page(),
            variant,
            service.query_url("COSMIC", variant),
            tmp_path,
            progress=None,
        )

    assert len(gotos) == 1


def test_cosmic_ready_check_uses_sections_instead_of_duplicate_headings(
    tmp_path, monkeypatch
):
    service = BrowserReviewService(profile_root=tmp_path, navigation_timeout_ms=100)

    class Rows:
        def count(self):
            return 1

    class Section:
        def locator(self, selector):
            assert selector == "tbody tr"
            return Rows()

    monkeypatch.setattr(service, "_cosmic_section", lambda page, heading: Section())

    class Page:
        def get_by_role(self, *args, **kwargs):
            raise AssertionError("duplicate responsive headings must not be awaited")

        def wait_for_timeout(self, milliseconds):
            pass

    service._wait_for_cosmic_result(Page())


def test_cosmic_ready_check_stops_immediately_when_mutation_is_not_found(tmp_path):
    service = BrowserReviewService(profile_root=tmp_path, navigation_timeout_ms=45_000)

    class Body:
        def inner_text(self):
            return (
                "Mutation not found\n"
                "The mutation with ID 211028 was not found in our database."
            )

    class Page:
        waits = []

        def locator(self, selector):
            assert selector == "body"
            return Body()

        def wait_for_timeout(self, milliseconds):
            self.waits.append(milliseconds)

    page = Page()
    with pytest.raises(ProviderLookupError) as raised:
        service._wait_for_cosmic_result(page)

    assert getattr(raised.value, "kind", None) == ProviderFailureKind.NOT_FOUND
    assert "211028" in str(raised.value)
    assert page.waits == []


def test_oncokb_rejects_cookie_banner_before_capture(tmp_path):
    service = BrowserReviewService(profile_root=tmp_path)

    class RejectButton:
        clicked = False

        def count(self):
            return 1

        def is_visible(self):
            return True

        def click(self):
            self.clicked = True

    class Overlays:
        removed = False

        def evaluate_all(self, script):
            self.removed = True

    class Page:
        def __init__(self):
            self.reject = RejectButton()
            self.overlays = Overlays()

        def get_by_role(self, role, *, name, exact):
            assert (role, name, exact) == ("button", "Reject all", True)
            return self.reject

        def locator(self, selector):
            return self.overlays

        def wait_for_timeout(self, milliseconds):
            pass

    page = Page()
    service._reject_oncokb_cookies(page)

    assert page.reject.clicked
    assert page.overlays.removed


def test_browser_safety_buffer_randomizes_queries_and_provider_switches(
    tmp_path, monkeypatch
):
    service = BrowserReviewService(
        profile_root=tmp_path,
        request_delay_ms=15_000,
        request_delay_max_ms=30_000,
    )
    random_bounds = []
    monkeypatch.setattr(
        "archer_processor.services.browser_review.random.randint",
        lambda lower, upper: random_bounds.append((lower, upper)) or 23_400,
    )
    slept = []
    monkeypatch.setattr(
        "archer_processor.services.browser_review.time.sleep",
        lambda seconds: slept.append(seconds),
    )

    class Page:
        waits = []

        def wait_for_timeout(self, milliseconds):
            self.waits.append(milliseconds)

    page = Page()
    progress = []
    service._wait_between_queries(page, "OncoKB", progress=progress.append)
    service._wait_between_databases(
        "OncoKB", "Franklin", progress=progress.append
    )

    assert random_bounds == [(15_000, 30_000)]
    assert sum(page.waits) == 23_400
    assert all(wait <= 250 for wait in page.waits)
    assert sum(slept) == pytest.approx(3.0)
    assert all(wait <= 0.25 for wait in slept)
    assert "23.4s before next variant" in progress[0]
    assert "3.0s between OncoKB and Franklin" in progress[1]


def test_cosmic_buffer_uses_shorter_delay_than_global_setting(
    tmp_path, monkeypatch
):
    service = BrowserReviewService(
        profile_root=tmp_path,
        request_delay_ms=15_000,
        request_delay_max_ms=30_000,
    )
    random_bounds = []
    monkeypatch.setattr(
        "archer_processor.services.browser_review.random.randint",
        lambda lower, upper: random_bounds.append((lower, upper)) or 3_400,
    )
    waits = []
    monkeypatch.setattr(
        "archer_processor.services.browser_review.time.sleep",
        lambda seconds: waits.append(seconds),
    )

    class Page:
        def wait_for_timeout(self, milliseconds):
            pass

    page = Page()
    progress = []
    service._wait_between_queries(page, "COSMIC", progress=progress.append)
    service._wait_between_queries(page, "OncoKB", progress=progress.append)

    assert random_bounds[0] == (3_000, 8_000)
    assert random_bounds[1] == (15_000, 30_000)
    assert "COSMIC: safety buffer" in progress[0]
    assert "OncoKB: safety buffer" in progress[1]


def test_oncokb_visible_page_parser_rejects_different_variant_content():
    variant = ArcherTsvReader().read(FIXTURE)[3]
    body = """
    BRAF V600E Somatic
    Variant Overview
    The BRAF V600E mutation is known to be oncogenic.
    Mutation Effect
    Oncogenicity
    Oncogenic
    Biological Effect
    Gain-of-function
    Highest Level of Evidence
    """

    evidence = parse_oncokb_page(body, variant, "https://www.oncokb.org/example")

    assert evidence.status == "identity_mismatch"


def test_oncokb_visible_page_parser_extracts_core_evidence_for_requested_variant():
    variant = ArcherTsvReader().read(FIXTURE)[3]
    body = """
    TP53 R175H Somatic
    Variant Overview
    The TP53 R175H mutation is known to be oncogenic.
    Mutation Effect
    Oncogenicity
    Oncogenic
    Biological Effect
    Gain-of-function
    Highest Level of Evidence
    """

    evidence = parse_oncokb_page(
        body, variant, "https://www.oncokb.org/gene/TP53/somatic/R175H"
    )

    assert evidence.status == "found"
    assert evidence.clinical_significance == "Oncogenic"
    assert "mutation_effect=Gain-of-function" in evidence.summary


def test_oncokb_queries_add_documented_grch37_hgvsg_fallback():
    variant = ArcherTsvReader().read(FIXTURE)[3]

    assert _oncokb_query_urls(variant) == [
        "https://www.oncokb.org/gene/TP53/somatic/R175H",
        "https://www.oncokb.org/hgvsg/17:g.7578406G%3EA?refGenome=GRCh37",
    ]


def test_oncokb_fallback_runs_only_after_identity_failure(tmp_path, monkeypatch):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(profile_root=tmp_path)
    attempted = []

    def lookup(page, candidate, url, artifact_directory):
        attempted.append(url)
        if "/gene/" in url:
            return DatabaseEvidence(
                "OncoKB",
                "not_found",
                "canonical transcript mismatch",
                raw={"failure_kind": ProviderFailureKind.IDENTITY_MISMATCH.value},
            )
        return DatabaseEvidence("OncoKB", "found", "verified genomic result")

    monkeypatch.setattr(service, "_lookup_oncokb_url", lookup)

    evidence = service._lookup_oncokb_variant(object(), variant, tmp_path)

    assert evidence.status == "found"
    assert attempted == _oncokb_query_urls(variant)
    assert evidence.raw["query_attempts"] == attempted


def test_oncokb_transient_error_does_not_switch_query_identity(tmp_path, monkeypatch):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(profile_root=tmp_path)
    attempted = []

    def lookup(page, candidate, url, artifact_directory):
        attempted.append(url)
        return DatabaseEvidence("OncoKB", "error", "provider unavailable")

    monkeypatch.setattr(service, "_lookup_oncokb_url", lookup)

    evidence = service._lookup_oncokb_variant(object(), variant, tmp_path)

    assert evidence.status == "error"
    assert attempted == [_oncokb_query_urls(variant)[0]]


def test_oncokb_unresolved_transcript_mismatch_requires_manual_review(
    tmp_path, monkeypatch
):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(profile_root=tmp_path)

    def lookup(page, candidate, url, artifact_directory):
        if "/gene/" in url:
            return DatabaseEvidence(
                "OncoKB",
                "not_found",
                "canonical transcript mismatch",
                raw={"failure_kind": ProviderFailureKind.IDENTITY_MISMATCH.value},
            )
        return DatabaseEvidence("OncoKB", "not_found", "no genomic result")

    monkeypatch.setattr(service, "_lookup_oncokb_url", lookup)

    evidence = service._lookup_oncokb_variant(object(), variant, tmp_path)

    assert evidence.status == "manual_review"
    assert "transcript" in evidence.summary.casefold()
    assert len(evidence.raw["query_attempts"]) == 2


def test_oncokb_login_confirms_account_after_click_error(tmp_path):
    service = BrowserReviewService(
        profile_root=tmp_path,
        oncokb_email="researcher@example.org",
        oncokb_password="secret",
    )

    class Locator:
        def __init__(self, page, *, sign_in=False):
            self.page = page
            self.sign_in = sign_in

        def count(self):
            return 0

        def fill(self, value):
            return None

        def click(self):
            if self.sign_in:
                self.page.url = "https://www.oncokb.org/"
                raise RuntimeError("element detached during navigation")

    class Page:
        url = "https://www.oncokb.org/login"

        def evaluate(self, script, *, timeout_ms):
            return dict(url=self.url, login_form=self.url.endswith("/login"), sign_out=False,
                        oncokb_account=self.url.endswith(".org/"), mtbp_form=False,
                        franklin_search=False, clinvar_page=False, access_error=False)

        def locator(self, selector):
            return Locator(self)

        def get_by_role(self, role, name, exact=True):
            return Locator(self, sign_in=name == "Sign in")

    assert service._try_saved_login("OncoKB", Page())


def test_franklin_login_waits_for_saved_session_redirect(tmp_path):
    service = BrowserReviewService(
        profile_root=tmp_path,
        franklin_email="researcher@example.org",
        franklin_password="secret",
        navigation_timeout_ms=2_000,
    )

    class Locator:
        def count(self):
            return 0

        def fill(self, value):
            raise AssertionError("Franklin form must not be filled after redirect")

    class Page:
        url = "https://franklin.genoox.com/login"

        def locator(self, selector):
            return Locator()

        def wait_for_timeout(self, milliseconds):
            self.url = "https://franklin.genoox.com/clinical-db/home"

    assert service._try_saved_login("Franklin", Page())


def test_oncokb_waits_for_client_rendered_variant_content(tmp_path):
    service = BrowserReviewService(profile_root=tmp_path, navigation_timeout_ms=2_000)

    class Body:
        calls = 0

        def inner_text(self):
            self.calls += 1
            if self.calls == 1:
                return "Loading"
            return "Variant Overview\nUnknown\nMutation Effect\nOncogenicity"

    class Page:
        url = "https://www.oncokb.org/gene/EZH2/somatic/c.118-5_118-4del"
        body = Body()

        def locator(self, selector):
            assert selector == "body"
            return self.body

        def wait_for_timeout(self, milliseconds):
            return None

    page = Page()
    service._wait_for_oncokb_result(page)
    assert page.body.calls == 2


@pytest.mark.parametrize(
    "terminal_text",
    [
        "We do not have any information for this gene",
        (
            "NF1\nY2285Tfs*5\nInvalid\nSomatic\n"
            "The reference amino acid at position 2285 is N instead of Y "
            "on the OncoKB canonical transcript."
        ),
    ],
)
def test_oncokb_wait_recognizes_terminal_no_result_pages(tmp_path, terminal_text):
    service = BrowserReviewService(profile_root=tmp_path, navigation_timeout_ms=45_000)

    class Body:
        def inner_text(self):
            return terminal_text

    class Page:
        url = "https://www.oncokb.org/gene/NF1/somatic/Y2285Tfs*5"
        waits = []

        def locator(self, selector):
            assert selector == "body"
            return Body()

        def wait_for_timeout(self, milliseconds):
            self.waits.append(milliseconds)

    page = Page()
    service._wait_for_oncokb_result(page)

    assert page.waits == []


def test_oncokb_parser_explains_canonical_transcript_mismatch():
    variant = VariantRecord(
        source_file=Path("synthetic.tsv"),
        source_row=1,
        sample="SYNTHETIC",
        symbol="NF1",
        hgvsc="NM_001042492.2:c.6852_6855del",
        hgvsp="p.Tyr2285ThrfsTer5",
    )
    body = (
        "NF1\nY2285Tfs*5\nInvalid\nSomatic\n"
        "NF1 Y2285Tfs*5: The reference amino acid at position 2285 is N "
        "instead of Y on the OncoKB canonical transcript."
    )

    evidence = parse_oncokb_page(
        body, variant, "https://www.oncokb.org/gene/NF1/somatic/Y2285Tfs*5"
    )

    assert evidence.status == "not_found"
    assert "canonical transcript" in evidence.summary
    assert evidence.raw["failure_kind"] == ProviderFailureKind.IDENTITY_MISMATCH


def test_oncokb_parser_keeps_explicit_provider_error_retryable():
    variant = ArcherTsvReader().read(FIXTURE)[3]

    evidence = parse_oncokb_page(
        "An error has occurred\nPlease try again later.",
        variant,
        "https://www.oncokb.org/gene/TP53/somatic/R175H",
    )

    assert evidence.status == "error"
    assert "provider error" in evidence.summary.casefold()
    assert evidence.raw["failure_kind"] == ProviderFailureKind.TRANSIENT


def test_franklin_visible_page_parser_returns_only_classification():
    variant = ArcherTsvReader().read(FIXTURE)[3]
    body = """
    TP53:c.524G>A
    Franklin ACMG Classification
    Suggested classification
    Pathogenic
    EVIDENCE
    Functional Data
    PS3
    Strong
    Population Data
    PM2
    Moderate
    unmet:
    BA1 | BS1
    """

    evidence = parse_franklin_page(body, variant, "https://franklin.genoox.com/example")

    assert evidence.status == "found"
    assert evidence.clinical_significance == "Pathogenic"
    assert evidence.summary == "classification=Pathogenic;"
    assert evidence.raw["classification"] == "Pathogenic"
    assert evidence.raw["identity_verification"]["basis"] == "exact_transcript"


def test_franklin_queries_use_transcript_then_genomic_fallback():
    variant = VariantRecord(
        source_file=Path("synthetic.tsv"),
        source_row=1,
        sample="SYNTHETIC_VPM_1",
        symbol="LUC7L2",
        hgvsc="NM_016019.4:c.784dup",
        hgvsp="NP_057103.2:p.Arg262ProfsTer26",
        genomic_location="chr7:139097298",
        ref_allele="T",
        alt_allele="TC",
    )

    assert _franklin_queries(variant) == [
        "LUC7L2:c.784dup",
        "chr7-139097298 T>TC",
    ]


def test_franklin_accepts_different_transcript_for_same_grch37_variant():
    variant = VariantRecord(
        source_file=Path("synthetic.tsv"),
        source_row=1,
        sample="SYNTHETIC_VPM_1",
        symbol="LUC7L2",
        hgvsc="NM_016019.4:c.784dup",
        genomic_location="chr7:139097298",
        ref_allele="T",
        alt_allele="TC",
    )
    body = """
    FMC1-LUC7L2:c.982dup
    GRCh37 chr7:139097298 T>TC
    Suggested classification
    Likely pathogenic
    """

    evidence = parse_franklin_page(
        body, variant, "https://franklin.genoox.com/clinical-db/variant/snpTumor/example"
    )

    assert evidence.status == "found"
    assert evidence.raw["identity_verification"]["basis"] == "grch37_genomic"


def test_franklin_rejects_same_gene_at_different_genomic_position():
    variant = VariantRecord(
        source_file=Path("synthetic.tsv"),
        source_row=1,
        sample="SYNTHETIC_VPM_1",
        symbol="LUC7L2",
        hgvsc="NM_016019.4:c.784dup",
        genomic_location="chr7:139097298",
        ref_allele="T",
        alt_allele="TC",
    )
    body = """
    LUC7L2:c.982dup
    GRCh37 chr7:139097299 T>TC
    Suggested classification
    Likely pathogenic
    """

    evidence = parse_franklin_page(
        body, variant, "https://franklin.genoox.com/clinical-db/variant/snpTumor/example"
    )

    assert evidence.status == "identity_mismatch"


def test_franklin_falls_back_after_identity_mismatch(tmp_path, monkeypatch):
    variant = VariantRecord(
        source_file=Path("synthetic.tsv"),
        source_row=1,
        sample="SYNTHETIC_VPM_1",
        symbol="LUC7L2",
        hgvsc="NM_016019.4:c.784dup",
        genomic_location="chr7:139097298",
        ref_allele="T",
        alt_allele="TC",
    )
    service = BrowserReviewService(profile_root=tmp_path)
    calls = []
    progress_messages = []

    def attempt(page, current_variant, query, artifact_directory, *, progress):
        calls.append(query)
        status = "identity_mismatch" if len(calls) == 1 else "found"
        return DatabaseEvidence("Franklin", status, query, accession=query)

    monkeypatch.setattr(service, "_search_franklin_query", attempt, raising=False)

    evidence = service._resolve_franklin_queries(
        object(), variant, tmp_path / "franklin", progress=progress_messages.append
    )

    assert evidence.status == "found"
    assert calls == ["LUC7L2:c.784dup", "chr7-139097298 T>TC"]
    assert evidence.raw["query_attempts"] == calls
    assert [item["status"] for item in evidence.raw["query_timings"]] == [
        "identity_mismatch",
        "found",
    ]
    assert all(item["duration_seconds"] >= 0 for item in evidence.raw["query_timings"])
    assert any(
        "identity_mismatch" in message and "completed in" in message
        for message in progress_messages
    )
    assert any(
        "found" in message and "completed in" in message
        for message in progress_messages
    )


def test_franklin_skips_fallback_after_verified_primary_result(tmp_path, monkeypatch):
    variant = VariantRecord(
        source_file=Path("synthetic.tsv"),
        source_row=1,
        sample="SYNTHETIC_VPM_1",
        symbol="LUC7L2",
        hgvsc="NM_016019.4:c.784dup",
        genomic_location="chr7:139097298",
        ref_allele="T",
        alt_allele="TC",
    )
    service = BrowserReviewService(profile_root=tmp_path)
    calls = []

    def attempt(page, current_variant, query, artifact_directory, *, progress):
        calls.append(query)
        return DatabaseEvidence("Franklin", "found", query, accession=query)

    monkeypatch.setattr(service, "_search_franklin_query", attempt, raising=False)

    evidence = service._resolve_franklin_queries(
        object(), variant, tmp_path / "franklin", progress=None
    )

    assert evidence.status == "found"
    assert calls == ["LUC7L2:c.784dup"]


def test_franklin_query_is_attempted_once_before_outer_retry(tmp_path, monkeypatch):
    variant = VariantRecord(
        source_file=Path("synthetic.tsv"),
        source_row=1,
        sample="PATIENT_A",
        symbol="LUC7L2",
        hgvsc="NM_016019.4:c.784dup",
        genomic_location="chr7:139097298",
        ref_allele="T",
        alt_allele="TC",
    )
    service = BrowserReviewService(
        profile_root=tmp_path,
        franklin_attempts=2,
        navigation_timeout_ms=1,
    )
    gotos = []

    class Search:
        def wait_for(self, **kwargs):
            pass

        def fill(self, query):
            pass

        def press(self, key):
            pass

    class Body:
        def inner_text(self):
            return "Something went wrong"

    class Page:
        url = "https://franklin.genoox.com/clinical-db/home"

        def goto(self, url, **kwargs):
            gotos.append(url)

        def locator(self, selector):
            if selector == "body":
                return Body()
            return Search()

        def wait_for_timeout(self, milliseconds):
            pass

    monkeypatch.setattr(service, "_select_franklin_search_mode", lambda page: None)
    monkeypatch.setattr(service, "_open_franklin_resolved_variant", lambda *args: None)
    monkeypatch.setattr(
        "archer_processor.services.browser_review.dismiss_known_overlays",
        lambda page: None,
    )

    evidence = service._search_franklin_query(
        Page(), variant, "LUC7L2:c.784dup", tmp_path, progress=None
    )

    assert evidence.status == "error"
    assert len(gotos) == 1


def test_franklin_timeout_records_the_exact_failure_stage(tmp_path, monkeypatch):
    variant = VariantRecord(
        source_file=Path("synthetic.tsv"),
        source_row=1,
        sample="PATIENT_A",
        symbol="LUC7L2",
        hgvsc="NM_016019.4:c.784dup",
    )
    service = BrowserReviewService(profile_root=tmp_path)

    class Search:
        def wait_for(self, **kwargs):
            raise TimeoutError("search input stayed hidden")

    class Page:
        url = FRANKLIN_HOME_URL

        def goto(self, url, **kwargs):
            pass

        def locator(self, selector):
            return Search()

    monkeypatch.setattr(
        service, "_browser_api", lambda: (object, Exception, TimeoutError)
    )
    monkeypatch.setattr(
        "archer_processor.services.browser_review.dismiss_known_overlays",
        lambda page: None,
    )

    evidence = service._search_franklin_query(
        Page(), variant, "LUC7L2:c.784dup", tmp_path, progress=None
    )

    assert evidence.status == "timeout"
    assert evidence.raw["failure_stage"] == "waiting for the Franklin search input"
    assert "search input" in evidence.summary


def test_franklin_retries_failed_patients_only_after_first_pass(tmp_path, monkeypatch):
    variants = [
        VariantRecord(
            source_file=Path("synthetic.tsv"),
            source_row=index,
            sample=sample,
            symbol="LUC7L2",
            hgvsc=f"NM_016019.4:c.{783 + index}dup",
            genomic_location=f"chr7:{139097297 + index}",
            ref_allele="T",
            alt_allele="TC",
        )
        for index, sample in enumerate(("PATIENT_A", "PATIENT_B"), start=1)
    ]
    service = BrowserReviewService(profile_root=tmp_path, franklin_attempts=2)
    calls = []

    class Context:
        pages = [object()]

        def close(self):
            pass

    class Runtime:
        chromium = None

        def __init__(self):
            self.chromium = self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def launch_persistent_context(self, *args, **kwargs):
            return Context()

    def resolve(page, variant, artifact_directory, *, progress):
        calls.append(variant.sample)
        status = "found" if calls.count(variant.sample) == 2 else "error"
        return DatabaseEvidence("Franklin", status, variant.hgvsc)

    monkeypatch.setattr(
        service, "_browser_api", lambda: (lambda: Runtime(), Exception, TimeoutError)
    )
    monkeypatch.setattr(service, "_resolve_franklin_queries", resolve)
    monkeypatch.setattr(service, "_wait_between_queries", lambda *args, **kwargs: None)

    results = service._search_franklin(
        variants, tmp_path / "franklin", progress=None
    )

    assert calls == ["PATIENT_A", "PATIENT_B", "PATIENT_A", "PATIENT_B"]
    assert all(evidence.status == "found" for evidence in results.values())


def test_franklin_default_runs_only_one_failed_pass(tmp_path, monkeypatch):
    variant = VariantRecord(
        source_file=Path("synthetic.tsv"),
        source_row=1,
        sample="PATIENT_A",
        symbol="LUC7L2",
        hgvsc="NM_016019.4:c.784dup",
        genomic_location="chr7:139097298",
        ref_allele="T",
        alt_allele="TC",
    )
    service = BrowserReviewService(profile_root=tmp_path)
    calls = []

    class Context:
        pages = [object()]

        def close(self):
            pass

    class Runtime:
        chromium = None

        def __init__(self):
            self.chromium = self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def launch_persistent_context(self, *args, **kwargs):
            return Context()

    def resolve(page, current_variant, artifact_directory, *, progress):
        calls.append(current_variant.sample)
        return DatabaseEvidence("Franklin", "error", "temporary failure")

    monkeypatch.setattr(
        service, "_browser_api", lambda: (lambda: Runtime(), Exception, TimeoutError)
    )
    monkeypatch.setattr(service, "_resolve_franklin_queries", resolve)
    monkeypatch.setattr(service, "_wait_between_queries", lambda *args, **kwargs: None)

    service._search_franklin([variant], tmp_path / "franklin", progress=None)

    assert calls == ["PATIENT_A"]


def test_browser_service_default_delay_range_is_three_to_eight_seconds(tmp_path):
    service = BrowserReviewService(profile_root=tmp_path)

    assert service.request_delay_ms == 3_000
    assert service.request_delay_max_ms == 8_000


@pytest.mark.parametrize("status", ["not_found", "identity_mismatch"])
def test_franklin_does_not_repeat_terminal_results(
    tmp_path, monkeypatch, status
):
    variant = VariantRecord(
        source_file=Path("synthetic.tsv"),
        source_row=1,
        sample="PATIENT_A",
        symbol="LUC7L2",
        hgvsc="NM_016019.4:c.784dup",
        genomic_location="chr7:139097298",
        ref_allele="T",
        alt_allele="TC",
    )
    service = BrowserReviewService(profile_root=tmp_path, franklin_attempts=3)
    calls = []

    class Context:
        pages = [object()]

        def close(self):
            pass

    class Runtime:
        chromium = None

        def __init__(self):
            self.chromium = self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def launch_persistent_context(self, *args, **kwargs):
            return Context()

    def resolve(page, current_variant, artifact_directory, *, progress):
        calls.append(current_variant.sample)
        return DatabaseEvidence("Franklin", status, "terminal result")

    monkeypatch.setattr(
        service, "_browser_api", lambda: (lambda: Runtime(), Exception, TimeoutError)
    )
    monkeypatch.setattr(service, "_resolve_franklin_queries", resolve)
    monkeypatch.setattr(service, "_wait_between_queries", lambda *args, **kwargs: None)

    service._search_franklin([variant], tmp_path / "franklin", progress=None)

    assert calls == ["PATIENT_A"]


def test_franklin_category_titles_wait_for_nonempty_de_novo(tmp_path):
    service = BrowserReviewService(profile_root=tmp_path, navigation_timeout_ms=1_000)

    class Categories:
        calls = 0

        def all_inner_texts(self):
            self.calls += 1
            if self.calls == 1:
                return ["", ""]
            return ["Case Control Studies\nLoaded", "De Novo Data\nLoaded"]

    class Page:
        waits = []

        def wait_for_timeout(self, milliseconds):
            self.waits.append(milliseconds)

    page = Page()
    titles = service._wait_for_nonempty_category_titles(
        page, Categories(), required_title="De Novo Data"
    )

    assert titles == ["Case Control Studies", "De Novo Data"]
    assert page.waits == [500]


def test_capture_retries_once_only_after_blank_incident(tmp_path):
    service = BrowserReviewService(profile_root=tmp_path)
    path = tmp_path / "capture.png"
    attempts = []

    class Page:
        waits = []

        def wait_for_timeout(self, milliseconds):
            self.waits.append(milliseconds)

    def capture():
        attempts.append(1)
        image = Image.new("RGB", (800, 500), "white")
        if len(attempts) == 2:
            image.paste("navy", (20, 20, 780, 300))
        image.save(path)

    page = Page()
    validation = service._capture_with_incident_retry(page, path, capture)

    assert validation.valid
    assert len(attempts) == 2
    assert sum(page.waits) == 5_000


def test_clinvar_capture_is_cropped_to_title_and_classification_summary(tmp_path):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(profile_root=tmp_path)
    api_evidence = DatabaseEvidence(
        "ClinVar",
        "found",
        "TP53 variant | Significance: Pathogenic",
        accession="VCV000012345.1",
        clinical_significance="Pathogenic",
        url="https://www.ncbi.nlm.nih.gov/clinvar/variation/12345/",
        raw={"clinvar_id": "12345"},
    )

    class Locator:
        def __init__(self, box, text=""):
            self.box = box
            self.text = text

        def wait_for(self, **kwargs):
            pass

        def bounding_box(self):
            return self.box

        def inner_text(self):
            return self.text

    class Page:
        url = "https://www.ncbi.nlm.nih.gov/clinvar/variation/12345/"

        def __init__(self):
            self.capture = None

        def locator(self, selector):
            if selector == "main div.functions-container":
                return Locator({"x": 100, "y": 200, "width": 1000, "height": 80})
            assert selector == "#germline-somatic-info"
            return Locator(
                {"x": 120, "y": 280, "width": 960, "height": 330},
                "Germline\nClassification\nPathogenic\nSomatic\nNo data submitted",
            )

        shots = 0

        def evaluate(self, script):
            boxes = []
            for key in ("div.functions-container", "#germline-somatic-info"):
                selector = "main " + key if key.startswith("div") else key
                box = self.locator(selector).bounding_box()
                if not self.shots:
                    box["y"] -= 120  # NIH banner arrives during the first screenshot.
                boxes.append(dict(box, key=key))
            return dict(width=1440, height=1000, boxes=boxes, record="12345")

        def wait_for_timeout(self, ms):
            pass

        def screenshot(self, **kwargs):
            self.shots += 1
            self.capture = kwargs
            image = Image.new("RGB", (1000, 410), "white")
            image.paste("black", (0, 0, 100, 40))
            image.save(kwargs["path"])

    page = Page()

    evidence = service._capture_clinvar_result(
        variant, api_evidence, page, tmp_path
    )

    assert evidence.status == "found"
    assert evidence.clinical_significance == "Pathogenic"
    assert evidence.raw["screenshots"][0]["label"] == "Classification summary"
    assert page.shots == 2
    assert Path(evidence.raw["screenshot"]).exists()
    assert page.capture["clip"] == {
        "x": 100,
        "y": 200,
        "width": 1000,
        "height": 410,
    }


def test_clinvar_queries_use_protein_then_transcript_then_grch37_position():
    variant = ArcherTsvReader().read(FIXTURE)[3]

    assert _clinvar_queries(variant) == [
        "TP53 R175H",
        "NM_000546.6:c.524G>A",
        "TP53[gene] AND 17[chr] AND 7578406[chrpos37]",
    ]


def test_clinvar_identity_requires_requested_change_and_grch37_location():
    variant = ArcherTsvReader().read(FIXTURE)[3]
    matching = (
        "NM_000546.6(TP53):c.524G>A (p.Arg175His)\n"
        "Location\n17: 7578406 (GRCh37)"
    )
    wrong_allele = (
        "NM_000546.6(TP53):c.524G>T (p.Arg175Leu)\n"
        "Location\n17: 7578406 (GRCh37)"
    )

    accepted = _clinvar_identity(matching, variant)
    rejected = _clinvar_identity(wrong_allele, variant)

    assert accepted.accepted
    assert accepted.basis == "exact_transcript_grch37"
    assert not rejected.accepted


def test_clinvar_protein_fallback_requires_gene_and_grch37_location(tmp_path, monkeypatch):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(profile_root=tmp_path)
    exact_url = "https://www.ncbi.nlm.nih.gov/clinvar/variation/12374/"
    exact_body = (
        "TP53 p.Arg175His\n"
        "Variation ID: 12374 Accession: VCV000012374.86\n"
        "Location\n17: 7578406 (GRCh37)"
    )

    class Locator:
        def __init__(self, page):
            self.page = page

        def inner_text(self, **kwargs):
            return exact_body if self.page.url == exact_url else "Search results"

        def evaluate_all(self, script):
            if "R175H" not in self.page.url:
                return []
            return [{"text": "TP53 p.Arg175His", "href": exact_url}]

    class Page:
        url = ""

        def goto(self, url, **kwargs):
            self.url = url

        def locator(self, selector):
            return Locator(self)

    monkeypatch.setattr(service, "_capture_clinvar_result", lambda v, e, p, d: e)
    evidence = service._lookup_clinvar_variant(Page(), variant, tmp_path)

    assert evidence.status == "found"
    assert evidence.raw["identity_verification"]["basis"] == "gene_protein_grch37"
    assert evidence.raw["query_attempts"] == ["TP53 R175H"]
    assert not _clinvar_identity(exact_body, variant).accepted
    assert not _clinvar_identity(
        exact_body.replace("7578406", "7578407"), variant, allow_protein=True
    ).accepted
    assert not _clinvar_identity(
        exact_body.replace("TP53", "TP532"), variant, allow_protein=True
    ).accepted
    assert not _clinvar_identity(
        exact_body + "\nNM_000546.6:c.524G>T", variant, allow_protein=True
    ).accepted


def test_clinvar_search_uses_browser_without_database_api(tmp_path, monkeypatch):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(profile_root=tmp_path)

    class Context:
        pages = [object()]

        def close(self):
            pass

    class Runtime:
        chromium = None

        def __init__(self):
            self.chromium = self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def launch_persistent_context(self, *args, **kwargs):
            return Context()

    monkeypatch.setattr(
        service, "_browser_api", lambda: (lambda: Runtime(), Exception, TimeoutError)
    )
    monkeypatch.setattr(
        "archer_processor.services.database_search.DatabaseSearchService.search_variant",
        lambda *args, **kwargs: pytest.fail("ClinVar database API must not be called"),
    )
    monkeypatch.setattr(
        service,
        "_lookup_clinvar_variant",
        lambda page, candidate, directory, **kwargs: DatabaseEvidence(
            "ClinVar", "found", "website result"
        ),
        raising=False,
    )

    results = service._search_clinvar([variant], tmp_path, progress=None)

    assert results[service.variant_key(variant)].status == "found"


def test_clinvar_website_lookup_verifies_redirected_variant_before_capture(
    tmp_path, monkeypatch
):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(profile_root=tmp_path)
    body = (
        "NM_000546.6(TP53):c.524G>A (p.Arg175His)\n"
        "Variation ID: 12374 Accession: VCV000012374.86\n"
        "Location\n17: 7578406 (GRCh37)"
    )

    class Body:
        def inner_text(self, **kwargs):
            return body

    class Links:
        def evaluate_all(self, script):
            return []

    class Page:
        url = ""

        def goto(self, url, **kwargs):
            self.url = "https://www.ncbi.nlm.nih.gov/clinvar/variation/12374/"

        def locator(self, selector):
            if selector == "body":
                return Body()
            assert selector == "a[href*='/clinvar/variation/']"
            return Links()

    captured = []
    monkeypatch.setattr(
        service,
        "_capture_clinvar_result",
        lambda requested, seed, page, directory: (captured.append(seed), seed)[1],
    )

    evidence = service._lookup_clinvar_variant(Page(), variant, tmp_path)

    assert evidence.status == "found"
    assert evidence.accession == "VCV000012374.86"
    assert evidence.raw["assembly_verified"] == "GRCh37"
    assert evidence.raw["query_attempts"] == ["TP53 R175H"]
    assert len(captured) == 1


def test_clinvar_website_lookup_uses_exact_row_from_grch37_fallback(
    tmp_path, monkeypatch
):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(profile_root=tmp_path)
    exact_url = "https://www.ncbi.nlm.nih.gov/clinvar/variation/12374/"
    exact_body = (
        "NM_000546.6(TP53):c.524G>A (p.Arg175His)\n"
        "Variation ID: 12374 Accession: VCV000012374.86\n"
        "Location\n17: 7578406 (GRCh37)"
    )

    class Locator:
        def __init__(self, page, selector):
            self.page = page
            self.selector = selector

        def inner_text(self, **kwargs):
            if self.page.url == exact_url:
                return exact_body
            return "Search results" if "chrpos37" in self.page.last_query else "No items found."

        def evaluate_all(self, script):
            if "chrpos37" not in self.page.last_query:
                return []
            return [
                {
                    "text": "NM_000546.6(TP53):c.524G>T (p.Arg175Leu)",
                    "href": "https://www.ncbi.nlm.nih.gov/clinvar/variation/182963/",
                },
                {
                    "text": "NM_000546.6(TP53):c.524G>A (p.Arg175His)",
                    "href": exact_url,
                },
            ]

    class Page:
        url = ""
        last_query = ""

        def goto(self, url, **kwargs):
            self.url = url
            self.last_query = url

        def locator(self, selector):
            return Locator(self, selector)

    page = Page()
    monkeypatch.setattr(
        service,
        "_capture_clinvar_result",
        lambda requested, seed, page, directory: seed,
    )

    evidence = service._lookup_clinvar_variant(page, variant, tmp_path)

    assert evidence.status == "found"
    assert page.url == exact_url
    assert evidence.raw["query_attempts"] == _clinvar_queries(variant)


def test_clinvar_website_lookup_accepts_updated_transcript_in_result_row_context(
    tmp_path, monkeypatch
):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(profile_root=tmp_path)
    exact_url = "https://www.ncbi.nlm.nih.gov/clinvar/variation/12374/"
    exact_body = (
        "NM_000546.6(TP53):c.524G>A (p.Arg175His)\n"
        "Variation ID: 12374 Accession: VCV000012374.86\n"
        "Location\n17: 7578406 (GRCh37)"
    )

    class Locator:
        def __init__(self, page, selector):
            self.page = page
            self.selector = selector

        def inner_text(self, **kwargs):
            return exact_body if self.page.url == exact_url else "Search results"

        def evaluate_all(self, script):
            if "closest" not in script:
                return [{"text": "VCV000012374.86", "href": exact_url}]
            return [
                {
                    "text": "NM_000546.7(TP53):c.524G>A (p.Arg175His)",
                    "href": exact_url,
                }
            ]

    class Page:
        url = ""

        def goto(self, url, **kwargs):
            self.url = exact_url if "/variation/" in url else url

        def locator(self, selector):
            return Locator(self, selector)

    monkeypatch.setattr(
        service,
        "_capture_clinvar_result",
        lambda requested, seed, page, directory: seed,
    )

    evidence = service._lookup_clinvar_variant(Page(), variant, tmp_path)

    assert evidence.status == "found"
    assert evidence.url == exact_url


def test_franklin_primary_capture_uses_full_page(tmp_path):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(profile_root=tmp_path)

    class Body:
        def inner_text(self, timeout):
            return """
            TP53:c.524G>A
            Suggested classification
            Pathogenic
            """

    class Page:
        url = "https://franklin.genoox.com/clinical-db/variant/snp/example"

        def __init__(self):
            self.capture = None

        def locator(self, selector):
            if selector == "body":
                return Body()

            class MissingPanel:
                def count(self):
                    return 0

            assert selector in {
                "gnx-mini-app-header img.close-btn",
                "gnx-result-page",
            }
            return MissingPanel()

        def screenshot(self, **kwargs):
            self.capture = kwargs

    page = Page()

    evidence = service._capture_result("Franklin", variant, page, tmp_path)

    assert evidence.status == "found"
    assert page.capture["full_page"] is True
    assert evidence.raw["screenshots"][0]["label"] == "Full ACMG classification page"


def test_franklin_assessment_waits_for_dynamic_panels_before_capture(tmp_path):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(
        profile_root=tmp_path, capture_validator=VALID_CAPTURE
    )

    class Heading:
        def __init__(self, name):
            self.name = name

        def wait_for(self, **kwargs):
            pass

        def evaluate(self, script):
            self.scrolled = True

        def bounding_box(self):
            top = 80 if self.name == "Predictions" else 280
            return {"x": 0, "y": top, "width": 900, "height": 40}

    class Section:
        def __init__(self, heading):
            self.heading = heading
            self.captures = []

        def count(self):
            return 1

        def bounding_box(self):
            top = 100 if self.heading.name == "Predictions" else 300
            return {"x": 20, "y": top, "width": 900, "height": 180}

        def evaluate(self, script):
            assert self.heading.scrolled
            return dict(self.bounding_box(), width=980, pending=False, text="Result", bars=[42])

        def screenshot(self, **kwargs):
            self.captures.append(kwargs)

    class Sections:
        def filter(self, *, has):
            return Section(has)

    class Page:
        url = "https://franklin.genoox.com/clinical-db/variant/snp/example"

        def __init__(self):
            self.waits = []
            self.capture = []

        def goto(self, url, **kwargs):
            self.url = url

        def get_by_role(self, role, *, name, exact):
            return Heading(name)

        def locator(self, selector):
            assert selector == "div.section"
            return Sections()

        def wait_for_timeout(self, milliseconds):
            self.waits.append(milliseconds)

        def evaluate(self, script):
            pass

        def screenshot(self, **kwargs):
            self.capture.append(kwargs)
            Path(kwargs["path"]).write_bytes(b"frame")

    page = Page()

    screenshots = service._capture_franklin_assessment(page, variant, tmp_path)

    assert sum(page.waits) == 4000
    assert [item["label"] for item in screenshots] == [
        "Predictions",
        "Population frequencies",
    ]
    assert screenshots[0]["path"].endswith("-predictions.png")
    assert screenshots[1]["path"].endswith("-population-frequencies.png")
    assert len(page.capture) == 2
    assert all(item["clip"]["width"] == 1016 for item in page.capture)


def test_franklin_computed_capture_uses_both_subtabs_and_skips_somatic(
    tmp_path, monkeypatch
):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(profile_root=tmp_path)
    selected = []
    requested_tabs = []

    class Locator:
        def __init__(self, label=""):
            self.label = label

        @property
        def first(self):
            return self

        def count(self):
            return 1

        def is_visible(self):
            return False

        def click(self):
            selected.append(self.label)

        def click_physical(self):
            selected.append(self.label)

        def evaluate(self, script):
            if "getBoundingClientRect" in script:
                classification = self.label or "ACMG Classification"
                return {
                    "x": 16,
                    "width": 1880,
                    "height": 700,
                    "viewport_width": 1920,
                    "text": (
                        f"{classification}\nSuggested Classification\n"
                        + (
                            "Likely Oncogenic"
                            if classification == "Oncogenic Classification"
                            else "Likely Pathogenic"
                        )
                    ),
                }
            selected.append(self.label)
            return True

        def wait_for(self, **kwargs):
            pass

    class Page:
        url = "https://franklin.genoox.com/clinical-db/variant/snpTumor/example"

        def get_by_role(self, role, *, name, exact):
            requested_tabs.append(name)
            return Locator(name)

        def get_by_text(self, text, *, exact):
            return Locator(text)

        def locator(self, selector):
            assert selector in {
                "gnx-mini-app-header img.close-btn",
                "gnx-result-page",
                "gnx-oncogenic-classification-app",
            }
            label = {
                "gnx-result-page": "ACMG Classification",
                "gnx-oncogenic-classification-app": "Oncogenic Classification",
            }.get(selector, "")
            return Locator(label)

        def wait_for_timeout(self, milliseconds):
            pass

        def evaluate(self, script):
            pass

    monkeypatch.setattr(
        service,
        "_capture_franklin_classification",
        lambda *args: [{"label": "ACMG", "path": "acmg.png", "url": Page.url}],
    )
    monkeypatch.setattr(
        service,
        "_capture_franklin_oncogenic_classification",
        lambda *args: [
            {"label": "Oncogenic", "path": "oncogenic.png", "url": Page.url}
        ],
    )

    screenshots = service._capture_franklin_computed_pages(
        Page(), variant, tmp_path
    )

    assert requested_tabs == ["Computed Classification"]
    assert "Somatic Clinical Evidence" not in requested_tabs
    assert selected == [
        "Computed Classification",
        "ACMG Classification",
        "Oncogenic Classification",
        "ACMG Classification",
    ]
    assert [item["label"] for item in screenshots] == ["ACMG", "Oncogenic"]


def test_franklin_subtab_switch_uses_fixed_render_buffer_for_narrow_valid_panel(
    tmp_path,
):
    service = BrowserReviewService(profile_root=tmp_path)

    class TabLocator:
        def count(self):
            return 1

        def evaluate(self, script):
            return True

    class PanelLocator:
        def wait_for(self, **kwargs):
            pass

        def evaluate(self, script):
            raise AssertionError(
                "A valid Franklin panel must not be rejected by a width/text heuristic"
            )

    class Page:
        def __init__(self):
            self.waits = []
            self.panel = PanelLocator()

        def get_by_text(self, label, exact):
            return TabLocator()

        def locator(self, selector):
            assert selector == "gnx-oncogenic-classification-app"
            return self.panel

        def evaluate(self, script):
            pass

        def wait_for_timeout(self, milliseconds):
            self.waits.append(milliseconds)

    page = Page()
    service._activate_franklin_classification_subtab(
        page, "Oncogenic Classification"
    )

    assert page.waits == [1_000]


def test_browser_review_can_be_cancelled_before_opening_edge(tmp_path):
    variant = ArcherTsvReader().read(FIXTURE)[0]
    service = BrowserReviewService(
        profile_root=tmp_path,
        stop_requested=lambda: True,
    )

    with pytest.raises(BrowserReviewCancelled):
        service.search_variants([variant], ["Franklin"], tmp_path / "evidence")


def test_franklin_classification_capture_ends_with_complete_de_novo_card(tmp_path):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(
        profile_root=tmp_path, capture_validator=VALID_CAPTURE
    )

    captures = []

    class Category:
        def __init__(self, index):
            self.index = index

        def screenshot(self, **kwargs):
            captures.append((self.index, kwargs["path"]))

        def scroll_into_view_if_needed(self):
            pass

        def bounding_box(self):
            return {"x": 0, "y": 100 + self.index * 100, "width": 1000, "height": 90}

    class Categories:
        def all_inner_texts(self):
            return [
                "Effect on Protein\nPVS1\nStrong",
                "De Novo Data\nPS2\nStrong",
                "Population Data\nCriteria unmet",
            ]

        def nth(self, index):
            return Category(index)

    class Panel:

        def count(self):
            return 1

        def wait_for(self, **kwargs):
            pass

        def evaluate(self, script, argument=None):
            pass

        def bounding_box(self):
            return {"x": 0, "y": 0, "width": 1000, "height": 500}

        def locator(self, selector):
            assert selector == "gnx-result-category"
            return Categories()

    panel = Panel()
    class Page:
        url = "https://franklin.genoox.com/clinical-db/variant/snp/example"

        def __init__(self):
            self.captures = []

        def locator(self, selector):
            assert selector == "gnx-result-page"
            return panel

        def evaluate(self, script):
            pass

        def screenshot(self, **kwargs):
            self.captures.append(kwargs)

        def wait_for_timeout(self, milliseconds):
            assert milliseconds in {200, 250}

    page = Page()
    screenshots = service._capture_franklin_classification(
        page, variant, tmp_path
    )

    assert len(screenshots) == 3
    assert [item["label"] for item in screenshots] == [
        "ACMG classification overview",
        "ACMG evidence: Effect on Protein",
        "ACMG evidence: De Novo Data",
    ]
    assert [capture[0] for capture in captures] == [0, 1]
    assert page.captures[0]["clip"] == {
        "x": 0,
        "y": 0,
        "width": 1032,
        "height": 100,
    }
    assert not any("Population" in item["label"] for item in screenshots)


def test_franklin_overview_uses_only_active_panel_layout(
    tmp_path, monkeypatch
):
    service = BrowserReviewService(
        profile_root=tmp_path, capture_validator=VALID_CAPTURE
    )
    captures = []
    expanded_selectors = []

    class ActivePanelLayout:
        def __init__(self, selector):
            self.selector = selector

        def __enter__(self):
            expanded_selectors.append(self.selector)

        def __exit__(self, exc_type, exc, traceback):
            return False

    monkeypatch.setattr(
        "archer_processor.services.browser_review.expanded_capture_layout",
        lambda page, selector: ActivePanelLayout(selector),
    )

    class Element:
        def __init__(self, box):
            self.box = box

        def bounding_box(self):
            return self.box

    class Matches:
        def count(self):
            return 1

        def nth(self, index):
            assert index == 0
            return Element({"x": 70, "y": 90, "width": 180, "height": 42})

    class Page:
        def evaluate(self, script):
            pass

        def wait_for_timeout(self, milliseconds):
            assert milliseconds == 200

        def get_by_text(self, text, *, exact):
            assert text == "TP53"
            assert exact is True
            return Matches()

        def screenshot(self, **kwargs):
            captures.append(kwargs)

    class Panel(Element):
        def evaluate(self, script):
            pass

    page = Page()
    service._capture_franklin_classification_overview(
        page,
        Panel({"x": 100, "y": 150, "width": 900, "height": 600}),
        Element({"x": 100, "y": 360, "width": 900, "height": 100}),
        tmp_path / "overview.png",
        panel_selector="gnx-oncogenic-classification-app",
        gene_symbol="TP53",
    )

    assert expanded_selectors == ["gnx-oncogenic-classification-app"]
    assert captures[0]["clip"] == {
        "x": 38,
        "y": 66,
        "width": 994,
        "height": 294,
    }


def test_franklin_overview_ignores_incomplete_document_dimensions(tmp_path):
    service = BrowserReviewService(
        profile_root=tmp_path, capture_validator=VALID_CAPTURE
    )
    captures = []

    class Element:
        def __init__(self, box):
            self.box = box

        def bounding_box(self):
            return self.box

    class Page:
        def evaluate(self, script):
            if "document.documentElement" in script:
                return {"x": 0, "y": 0, "height": 900}

        def wait_for_timeout(self, milliseconds):
            assert milliseconds == 200

        def get_by_text(self, text, *, exact):
            raise AttributeError

        def screenshot(self, **kwargs):
            captures.append(kwargs)

    class Panel(Element):
        def evaluate(self, script):
            pass

    service._capture_franklin_classification_overview(
        Page(),
        Panel({"x": 100, "y": 150, "width": 900, "height": 600}),
        Element({"x": 100, "y": 360, "width": 900, "height": 100}),
        tmp_path / "overview.png",
    )

    assert captures[0]["clip"] == {
        "x": 0.0,
        "y": 0.0,
        "width": 1032.0,
        "height": 360.0,
    }


def test_franklin_oncogenic_capture_uses_named_evidence_boxes(tmp_path):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(
        profile_root=tmp_path, capture_validator=VALID_CAPTURE
    )
    captures = []

    class Category:
        def __init__(self, index):
            self.index = index

        def scroll_into_view_if_needed(self):
            pass

        def screenshot(self, **kwargs):
            captures.append((self.index, kwargs["path"]))

        def bounding_box(self):
            return {
                "x": 20,
                "y": 120 + self.index * 120,
                "width": 1000,
                "height": 110,
            }

    class Categories:
        def all_inner_texts(self):
            return [
                "Population Data\nOP4\nSupportingOncogenic",
                "Functional Data\nOVS3\nVeryStrongOncogenic",
                "Predictive Data\nOS1\nStrongOncogenic",
            ]

        def nth(self, index):
            return Category(index)

    class Panel:
        def count(self):
            return 1

        def wait_for(self, **kwargs):
            pass

        def evaluate(self, script, argument=None):
            pass

        def bounding_box(self):
            return {"x": 20, "y": 20, "width": 1000, "height": 600}

        def locator(self, selector):
            assert selector == "gnx-oncogenic-classification-tile"
            return Categories()

    panel = Panel()

    class Page:
        url = "https://franklin.genoox.com/example?app=oncogenic-classification"

        def __init__(self):
            self.captures = []

        def locator(self, selector):
            assert selector == "gnx-oncogenic-classification-app"
            return panel

        def evaluate(self, script):
            pass

        def wait_for_timeout(self, milliseconds):
            assert milliseconds in {200, 250}

        def screenshot(self, **kwargs):
            self.captures.append(kwargs)

    page = Page()
    screenshots = service._capture_franklin_oncogenic_classification(
        page, variant, tmp_path
    )

    assert [item["label"] for item in screenshots] == [
        "Oncogenic classification overview",
        "Oncogenic evidence: Population Data",
        "Oncogenic evidence: Functional Data",
        "Oncogenic evidence: Predictive Data",
    ]
    assert [capture[0] for capture in captures] == [0, 1, 2]
    assert page.captures[0]["clip"]["height"] == 120


def test_franklin_search_explicitly_selects_hg19_and_somatic(tmp_path):
    service = BrowserReviewService(profile_root=tmp_path)
    selected = []

    class Option:
        def __init__(self, name):
            self.name = name

        def count(self):
            return 1

        def wait_for(self, **kwargs):
            pass

        def click(self):
            selected.append(self.name)

    class Combo:
        def click(self):
            pass

    class Combos:
        def count(self):
            return 2

        def nth(self, index):
            return Combo()

    class Page:
        def get_by_role(self, role, **kwargs):
            if role == "combobox":
                return Combos()
            assert role == "option"
            assert kwargs["exact"]
            return Option(kwargs["name"])

        def wait_for_timeout(self, milliseconds):
            pass

    service._select_franklin_search_mode(Page())

    assert selected == ["hg19", "Somatic"]


def test_franklin_resolver_accepts_somatic_variant_route(tmp_path):
    service = BrowserReviewService(profile_root=tmp_path)
    variant = ArcherTsvReader().read(FIXTURE)[3]

    class Page:
        url = (
            "https://franklin.genoox.com/clinical-db/variant/"
            "snpTumor/chr17-7578406-C-T"
        )

    service._open_franklin_resolved_variant(Page(), variant)


def test_franklin_visible_page_parser_rejects_wrong_variant_identity():
    variant = ArcherTsvReader().read(FIXTURE)[3]
    body = """
    TP53:c.524G>T
    p.Arg175Leu
    Suggested classification
    Likely pathogenic
    """

    evidence = parse_franklin_page(body, variant, "https://franklin.genoox.com/example")

    assert evidence.status == "identity_mismatch"
    assert evidence.clinical_significance == ""


def test_mtbp_report_parser_maps_exact_variant_and_core_evidence():
    variant = ArcherTsvReader().read(FIXTURE)[3]
    body = """
    Analysis run date: 07/31/2026 19:04
    Pipeline version: 7.6.4
    OncoKB: v7.4
    Human genome: GRCh37/hg19
    Cancer type: Blood
    """
    rows = [
        {
            "section": "Putative functionally relevant variants: 1",
            "gene": "TP53",
            "gene_info": "TS SF",
            "alteration": "Mutation\nmissense\np.Arg175His\nexon 5/11",
            "identity_text": "p.Arg175His ENST00000269305.4:c.524G>A",
            "functional_evidence": (
                "Evidence A (curated):\n>Pathogenic, ClinVar\n>Oncogenic, OncoKB"
            ),
            "biomarkers": (
                "Tier 3-Cancer repurposing, 4 assertions\n"
                "Tier 4-Hypothet. (basket match), 3 assertions"
            ),
            "source_links": [
                "https://www.ncbi.nlm.nih.gov/clinvar/variation/12374",
                "https://oncokb.org/#/gene/TP53/alteration/R175H",
            ],
        }
    ]

    results = parse_mtbp_report(
        body,
        rows,
        [variant],
        "https://mtbp.org/patients/1/sample/1/report/1/",
        cancer_type="Blood",
    )
    evidence = results[BrowserReviewService.variant_key(variant)]

    assert evidence.status == "found"
    assert evidence.clinical_significance == "Putative functionally relevant variants"
    assert "Evidence A (curated)" in evidence.summary
    assert evidence.raw["pipeline_version"] == "7.6.4"
    assert evidence.raw["database_versions"]["OncoKB"] == "v7.4"
    assert evidence.raw["cancer_type"] == "Blood"
    assert len(evidence.raw["actionability_tiers"]) == 2


def test_mtbp_screenshot_row_matching_requires_exact_variant_identity():
    variant = ArcherTsvReader().read(FIXTURE)[3]

    assert _mtbp_screenshot_row_matches(
        "TP53 TS Mutation missense p.Arg175His exon 5/11", variant
    )
    assert not _mtbp_screenshot_row_matches(
        "TP53 TS Mutation missense p.Arg248Gln exon 7/11", variant
    )
    assert not _mtbp_screenshot_row_matches(
        "EZH2 TS Mutation missense p.Arg175His exon 5/11", variant
    )


def test_mtbp_screenshot_rediscovers_target_after_hidden_incident(tmp_path, monkeypatch):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(profile_root=tmp_path)
    monkeypatch.setattr(service, "_extract_mtbp_rows", lambda page: [{
        "row_index": 0, "gene": "TP53", "identity_text": "p.Arg175His"
    }])
    attempts = 0

    class Cells:
        def count(self):
            return 0

    class Accordion:
        first = None

        def __init__(self):
            self.first = self

        def count(self):
            return 1

        def is_visible(self):
            return True

        def scroll_into_view_if_needed(self):
            pass

        def screenshot(self, *, path):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise RuntimeError("hidden")
            image = Image.new("RGB", (800, 500), "white")
            image.paste("navy", (20, 20, 780, 300))
            image.save(path)

    class Row(Accordion):
        def locator(self, selector):
            return Cells() if selector == "td" else Accordion()

        def is_visible(self):
            return True

        def wait_for(self, **kwargs):
            pass

        def bounding_box(self):
            return None

    class Rows:
        def all_inner_texts(self):
            return ["TP53 Mutation missense p.Arg175His exon 5/11"]

        def nth(self, index):
            return Row()

    class Page:
        waits = []

        def locator(self, selector):
            assert selector == "table tr"
            return Rows()

        def wait_for_timeout(self, milliseconds):
            self.waits.append(milliseconds)

    path = service._capture_mtbp_variant_screenshot(Page(), variant, tmp_path)

    assert attempts == 2
    assert path.exists()


def test_mtbp_full_patient_report_is_captured_once(tmp_path):
    calls = []

    class Page:
        def evaluate(self, script):
            return {"width": 1200, "height": 800, "rows": []}

        def screenshot(self, *, path, full_page):
            calls.append((Path(path), full_page))
            Image.new("RGB", (1200, 800), "white").save(path)

    service = BrowserReviewService(
        profile_root=tmp_path,
        capture_validator=VALID_CAPTURE,
    )

    output = service._capture_mtbp_full_report(
        Page(), tmp_path / "evidence", "ARCHER-20260903T120000Z-test"
    )

    assert calls == [(output, True)]
    assert output.name == "ARCHER-20260903T120000Z-test-full-report.png"


def test_mtbp_report_parser_fails_closed_on_variant_identity_mismatch():
    variant = ArcherTsvReader().read(FIXTURE)[3]
    rows = [{
        "section": "Putative functionally relevant variants: 1",
        "gene": "TP53",
        "alteration": "p.Arg248Gln",
        "identity_text": "p.Arg248Gln",
        "functional_evidence": "Evidence A (curated)",
        "biomarkers": "",
        "source_links": [],
    }]

    results = parse_mtbp_report("Pipeline version: 7.6.4", rows, [variant], "url", cancer_type="Blood")
    evidence = results[BrowserReviewService.variant_key(variant)]

    assert evidence.status == "not_found"
    assert evidence.raw["candidate_count"] == 0


def test_mtbp_report_parser_ignores_warning_marker_in_gene_cell():
    variant = ArcherTsvReader().read(FIXTURE)[3]
    rows = [{
        "section": "Putative functionally relevant variants: 1",
        "gene": "TP53\n!!",
        "alteration": "Mutation\nmissense\np.Arg175His\nexon 5/11",
        "identity_text": "p.Arg175His ENST00000269305.4:c.524G>A",
        "functional_evidence": "Evidence A (curated)",
        "biomarkers": "",
        "source_links": [],
    }]

    results = parse_mtbp_report(
        "Pipeline version: 7.6.4", rows, [variant], "url", cancer_type="Blood"
    )
    evidence = results[BrowserReviewService.variant_key(variant)]

    assert evidence.status == "found"
    assert evidence.raw["match_basis"] == "protein"


def test_mtbp_report_parser_accepts_unique_gene_row_without_reported_identity():
    variant = VariantRecord(
        source_file=Path("synthetic.tsv"),
        source_row=1,
        sample="SYNTHETIC",
        symbol="KDM6A",
        hgvsc="NM_001291415.1:c.-194T>G",
        hgvsp="",
    )
    rows = [{
        "section": "Putative functionally relevant variants: 1",
        "gene": "KDM6A",
        "alteration": "Mutation\nupstream gene\n-",
        "identity_text": "Mutation upstream gene -",
        "functional_evidence": "Evidence B (curated)",
        "biomarkers": "",
        "source_links": [],
    }]

    results = parse_mtbp_report(
        "Pipeline version: 7.6.4", rows, [variant], "url", cancer_type="Blood"
    )
    evidence = results[BrowserReviewService.variant_key(variant)]

    assert evidence.status == "found"
    assert evidence.raw["match_basis"] == "unique_gene_without_reported_identity"


def test_mtbp_report_parser_matches_protein_duplication_notation():
    variant = VariantRecord(
        source_file=Path("synthetic.tsv"),
        source_row=1,
        sample="SYNTHETIC",
        symbol="CEBPA",
        hgvsc="NM_004364.4:c.584_589dup",
        hgvsp="NP_004355.2:p.His195_Pro196dup",
    )
    rows = [{
        "section": "Putative functionally neutral variants: 1",
        "gene": "CEBPA",
        "gene_info": "TS",
        "alteration": "Mutation\ninframe insertion\np.His195_Pro196dup\nexon 1/1",
        "identity_text": "Mutation inframe insertion p.His195_Pro196dup exon 1/1",
        "functional_evidence": "Evidence A (curated): Benign/Likely benign, ClinVar",
        "biomarkers": "Not contemplated",
        "source_links": [],
    }]

    results = parse_mtbp_report(
        "Pipeline version: 7.6.4", rows, [variant], "url", cancer_type="Blood"
    )
    evidence = results[BrowserReviewService.variant_key(variant)]

    assert evidence.status == "found"
    assert evidence.clinical_significance == "Putative functionally neutral variants"


def test_mtbp_queries_prefer_transcript_qualified_hgvs():
    ezh2 = ArcherTsvReader().read(FIXTURE)[4]
    cebpa = VariantRecord(
        source_file=Path("synthetic.tsv"),
        source_row=1,
        sample="SYNTHETIC",
        symbol="CEBPA",
        hgvsc="NM_004364.4:c.584_589dup",
        hgvsp="NP_004355.2:p.His195_Pro196dup",
        transcript="NM_004364.4",
    )

    assert _mtbp_variant_query(ezh2) == "NM_004456.4:c.118-4dup"
    assert _mtbp_variant_query(cebpa) == "NM_004364.4:c.584_589dup"


def test_mtbp_genomic_queries_convert_vcf_style_indels_to_hgvs():
    cebpa = VariantRecord(
        source_file=Path("synthetic.tsv"),
        source_row=1,
        sample="SYNTHETIC",
        symbol="CEBPA",
        hgvsc="NM_004364.4:c.584_589dup",
        genomic_location="chr19:33792731",
        ref_allele="G",
        alt_allele="GGCGGGT",
    )
    ezh2 = VariantRecord(
        source_file=Path("synthetic.tsv"),
        source_row=2,
        sample="SYNTHETIC",
        symbol="EZH2",
        hgvsc="NM_004456.4:c.118-4dup",
        genomic_location="chr7:148543693",
        ref_allele="T",
        alt_allele="TA",
    )

    assert _mtbp_genomic_query(cebpa) == "chr19:g.33792731_33792732insGCGGGT"
    assert _mtbp_genomic_query(ezh2) == "chr7:g.148543693_148543694insA"


def test_mtbp_reuses_proven_genomic_fallback_after_transcript_rejection(tmp_path):
    variant = VariantRecord(
        source_file=Path("synthetic.tsv"),
        source_row=1,
        sample="SYNTHETIC-MTBP_VPM_S1_R1_001",
        symbol="ASXL1",
        hgvsc="NM_015338.5:c.1854dup",
        hgvsp="NP_056153.2:p.Ala619SerfsTer16",
        genomic_location="chr20:31022366",
        ref_allele="G",
        alt_allele="GA",
    )
    service = BrowserReviewService(profile_root=tmp_path)

    initial_query, attempts, learned = service._mtbp_initial_query(variant)
    assert initial_query == "NM_015338.5:c.1854dup"
    assert attempts == ["NM_015338.5:c.1854dup"]
    assert not learned

    service._mtbp_rejected_transcript_queries.add(initial_query)
    retry_query, retry_attempts, learned = service._mtbp_initial_query(variant)

    assert retry_query == "chr20:g.31022366_31022367insA"
    assert retry_attempts == [
        "NM_015338.5:c.1854dup",
        "chr20:g.31022366_31022367insA",
    ]
    assert learned


def test_mtbp_submits_one_combined_report_for_patient(tmp_path, monkeypatch):
    variants = ArcherTsvReader().read(FIXTURE)[3:5]
    service = BrowserReviewService(
        profile_root=tmp_path,
        request_delay_ms=0,
        request_delay_max_ms=0,
    )
    submitted = []

    def run_one(batch, artifact_directory, *, progress):
        submitted.append([variant.hgvsc for variant in batch])
        return {
            service.variant_key(variant): DatabaseEvidence(
                "MTBP",
                "found",
                "matched",
                url="https://mtbp.org/patients/private/report/1/",
                raw={
                    "screenshots": [
                        {"path": "one.png", "url": "https://mtbp.org/private"}
                    ]
                },
            )
            for variant in batch
        }

    monkeypatch.setattr(service, "_search_mtbp_batch", run_one)
    results = service._search_mtbp(variants, tmp_path / "mtbp", progress=None)

    assert submitted == [[variant.hgvsc for variant in variants]]
    assert len(results) == 2
    assert all(item.url == "" for item in results.values())
    assert all(item.raw["screenshots"][0]["url"] == "" for item in results.values())


def test_mtbp_validation_error_identifies_rejected_entries():
    body = """
    The following mutation(s) cannot be mapped to genomic coordinates:

    CEBPA:p.His195_Pro196dup, EZH2:c.118-4dup

    Please check that the variant is passed following format specifications
    """

    rejected = _mtbp_unmapped_queries(body)

    assert rejected == ["CEBPA:p.His195_Pro196dup", "EZH2:c.118-4dup"]
    assert _mtbp_query_rejected("NM_004456.4:c.118-4dup", rejected)
    assert not _mtbp_query_rejected("NM_000546.6:c.524G>A", rejected)


def test_mtbp_replaces_only_explicitly_rejected_query_with_genomic_fallback():
    accepted, rejected = ArcherTsvReader().read(FIXTURE)[3:5]
    accepted_query = _mtbp_variant_query(accepted)
    rejected_query = _mtbp_variant_query(rejected)
    unmapped = [rejected_query]

    assert _mtbp_retry_query(
        accepted, accepted_query, [accepted_query], unmapped
    ) == accepted_query
    assert _mtbp_retry_query(
        rejected, rejected_query, [rejected_query], unmapped
    ) == _mtbp_genomic_query(rejected)


def test_mtbp_queue_recovers_report_from_reports_list(tmp_path):
    service = BrowserReviewService(
        profile_root=tmp_path,
        navigation_timeout_ms=100,
        analysis_timeout_ms=1_000,
    )
    analysis_id = "ARCHER-20260804T120000Z-test"

    class FakeBrowserTimeout(Exception):
        pass

    class ReportLink:
        def __init__(self, page):
            self.page = page

        def count(self):
            return 1

        def click(self):
            self.page.url = "https://mtbp.org/patients/1/sample/1/report/2/"

    class Page:
        def __init__(self):
            self.url = "https://mtbp.org/queue/123/"
            self.gotos = []

        def wait_for_url(self, pattern, *, timeout):
            if pattern.fullmatch(self.url):
                return
            raise FakeBrowserTimeout()

        def goto(self, url, **kwargs):
            self.url = url
            self.gotos.append(url)

        def get_by_role(self, role, *, name, exact):
            assert role == "link"
            assert name == analysis_id
            assert exact
            return ReportLink(self)

        def wait_for_timeout(self, milliseconds):
            pass

    page = Page()
    service._wait_for_mtbp_report(
        page,
        analysis_id,
        FakeBrowserTimeout,
        progress=None,
    )

    assert page.url.endswith("/report/2/")
    assert page.gotos == ["https://mtbp.org/patients/"]


def test_mtbp_rechecks_late_reports_without_resubmitting(tmp_path, monkeypatch):
    variants = ArcherTsvReader().read(FIXTURE)[3:5]
    service = BrowserReviewService(
        profile_root=tmp_path,
        request_delay_ms=0,
        request_delay_max_ms=0,
    )
    calls = []

    def run_one(batch, artifact_directory, *, progress):
        calls.append(("submit", [variant.hgvsc for variant in batch]))
        return {
            service.variant_key(variant): DatabaseEvidence(
                "MTBP",
                "timeout" if index == 0 else "found",
                "timeout" if index == 0 else "found",
                accession=variant.hgvsc,
                raw={"analysis_id": "ARCHER-late"} if index == 0 else {},
            )
            for index, variant in enumerate(batch)
        }

    def recover(pending, artifact_directory, *, progress):
        calls.append(("recover", pending[0][0].hgvsc))
        variant = pending[0][0]
        return {
            service.variant_key(variant): DatabaseEvidence("MTBP", "found", "late")
        }

    monkeypatch.setattr(service, "_search_mtbp_batch", run_one)
    monkeypatch.setattr(service, "_recover_mtbp_timeouts", recover)

    results = service._search_mtbp(variants, tmp_path / "mtbp", progress=None)

    assert calls == [
        ("submit", [variant.hgvsc for variant in variants]),
        ("recover", variants[0].hgvsc),
    ]
    assert results[service.variant_key(variants[0])].status == "found"


def test_mtbp_resume_recovers_retained_reports_before_new_submission(
    tmp_path, monkeypatch
):
    variants = ArcherTsvReader().read(FIXTURE)[2:5]
    service = BrowserReviewService(
        profile_root=tmp_path,
        request_delay_ms=0,
        request_delay_max_ms=0,
    )
    prior_items = [
        DatabaseEvidence(
            "MTBP", "timeout", "pending", raw={"analysis_id": "ARCHER-timeout"}
        ),
        DatabaseEvidence(
            "MTBP",
            "partial_capture",
            "recapture",
            raw={"analysis_id": "ARCHER-partial"},
        ),
        DatabaseEvidence(
            "MTBP",
            "found",
            "captured",
            raw={
                "analysis_id": "ARCHER-cleanup",
                "remote_report_cleanup": {"status": "failed"},
            },
        ),
    ]
    prior_evidence = {
        service.variant_key(variant): [evidence]
        for variant, evidence in zip(variants, prior_items, strict=True)
    }
    recovered_calls = []

    def recover(pending, artifact_directory, *, progress):
        recovered_calls.extend(pending)
        return {
            service.variant_key(variant): DatabaseEvidence(
                "MTBP",
                "found",
                "recovered",
                raw={"remote_report_cleanup": {"status": "deleted"}},
            )
            for variant, _ in pending
        }

    monkeypatch.setattr(service, "_recover_mtbp_timeouts", recover)
    monkeypatch.setattr(
        service,
        "_search_mtbp_batch",
        lambda *args, **kwargs: pytest.fail(
            "retained MTBP reports must be recovered before resubmission"
        ),
    )

    try:
        results = service._search_mtbp(
            variants,
            tmp_path / "mtbp",
            progress=None,
            prior_evidence=prior_evidence,
        )
    except TypeError as exc:
        pytest.fail(f"MTBP resume must accept restored evidence: {exc}")

    assert [evidence for _, evidence in recovered_calls] == prior_items
    assert all(item.status == "found" for item in results.values())


def test_mtbp_resume_does_not_duplicate_report_when_recovery_is_unavailable(
    tmp_path, monkeypatch
):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(profile_root=tmp_path)
    key = service.variant_key(variant)
    prior = DatabaseEvidence(
        "MTBP", "timeout", "pending", raw={"analysis_id": "ARCHER-pending"}
    )
    def unavailable(*args, **kwargs):
        raise RuntimeError("Edge profile could not start")

    monkeypatch.setattr(service, "_recover_mtbp_timeouts", unavailable)
    monkeypatch.setattr(
        service,
        "_search_mtbp_batch",
        lambda *args, **kwargs: pytest.fail(
            "an unavailable recovery must not create a duplicate report"
        ),
    )

    results = service._search_mtbp(
        [variant],
        tmp_path / "mtbp",
        progress=None,
        prior_evidence={key: [prior]},
    )

    assert results[key] is prior
    assert results[key].raw["analysis_id"] == "ARCHER-pending"


def test_mtbp_ambiguous_submission_preserves_recovery_identity(tmp_path):
    variant = ArcherTsvReader().read(FIXTURE)[3]

    evidence = _mtbp_uncertain_submission_evidence(
        variant,
        variant.hgvsc,
        "ARCHER-uncertain",
        [variant.hgvsc],
        "https://mtbp.org/analyse/",
        TimeoutError("no redirect"),
    )

    assert evidence.status == "submission_unknown"
    assert evidence.raw["analysis_id"] == "ARCHER-uncertain"
    assert evidence.raw["query_attempts"] == [variant.hgvsc]
    assert evidence.raw["failure_stage"] == "submission_acceptance"
    assert evidence.raw["remote_report_recovery"]["status"] == "pending"


def test_oncokb_render_timeout_keeps_diagnostic_capture(tmp_path, monkeypatch):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(profile_root=tmp_path)

    class Body:
        def inner_text(self, **kwargs):
            return "OncoKB page shell without variant evidence"

    class Page:
        url = "https://www.oncokb.org/gene/TP53/R175H"

        def __init__(self):
            self.captures = []

        def goto(self, url, **kwargs):
            self.url = url

        def locator(self, selector):
            assert selector == "body"
            return Body()

        def screenshot(self, **kwargs):
            self.captures.append(kwargs)

    page = Page()
    monkeypatch.setattr(
        service,
        "_wait_for_oncokb_result",
        lambda candidate_page: (_ for _ in ()).throw(TimeoutError("slow render")),
    )

    evidence = service._lookup_oncokb_url(
        page,
        variant,
        "https://www.oncokb.org/gene/TP53/R175H",
        tmp_path / "oncokb",
    )

    assert evidence.status == "error"
    assert evidence.raw["failure_stage"] == "result_rendering"
    assert evidence.raw["failure_kind"] == "transient"
    assert "page shell" in evidence.raw["visible_text_preview"]
    assert evidence.raw["diagnostic_screenshot"].endswith(".png")
    assert len(page.captures) == 1


def test_mtbp_resume_recovers_ambiguous_submission_before_new_submission(
    tmp_path, monkeypatch
):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(profile_root=tmp_path)
    key = service.variant_key(variant)
    prior = DatabaseEvidence(
        "MTBP",
        "submission_unknown",
        "acceptance uncertain",
        raw={"analysis_id": "ARCHER-uncertain"},
    )
    recovered_calls = []

    def recover(pending, artifact_directory, *, progress):
        recovered_calls.extend(pending)
        return {
            key: DatabaseEvidence(
                "MTBP",
                "found",
                "recovered",
                raw={"remote_report_cleanup": {"status": "deleted"}},
            )
        }

    monkeypatch.setattr(service, "_recover_mtbp_timeouts", recover)
    monkeypatch.setattr(
        service,
        "_search_mtbp_batch",
        lambda *args, **kwargs: pytest.fail("uncertain submission must not be duplicated"),
    )

    result = service._search_mtbp(
        [variant],
        tmp_path / "mtbp",
        progress=None,
        prior_evidence={key: [prior]},
    )

    assert recovered_calls == [(variant, prior)]
    assert result[key].status == "found"


def test_mtbp_new_batch_protects_unavailable_retained_report(tmp_path, monkeypatch):
    variants = ArcherTsvReader().read(FIXTURE)[3:5]
    service = BrowserReviewService(profile_root=tmp_path)
    retained_key = service.variant_key(variants[0])
    retained = DatabaseEvidence(
        "MTBP",
        "timeout",
        "pending",
        raw={"analysis_id": "ARCHER-protected"},
    )
    captured_protection = []

    monkeypatch.setattr(
        service,
        "_recover_mtbp_timeouts",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("Edge unavailable")),
    )

    def submit(batch, artifact_directory, *, progress, protected_analysis_ids):
        captured_protection.extend(protected_analysis_ids)
        variant = batch[0]
        return {service.variant_key(variant): DatabaseEvidence("MTBP", "not_found", "")}

    monkeypatch.setattr(service, "_search_mtbp_batch", submit)

    service._search_mtbp(
        variants,
        tmp_path / "mtbp",
        progress=None,
        prior_evidence={retained_key: [retained]},
    )

    assert captured_protection == ["ARCHER-protected"]


def test_mtbp_resume_resubmits_partial_capture_only_after_confirmed_absence(
    tmp_path, monkeypatch
):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(profile_root=tmp_path)
    key = service.variant_key(variant)
    prior = DatabaseEvidence(
        "MTBP",
        "partial_capture",
        "recapture",
        raw={"analysis_id": "ARCHER-gone"},
    )
    submitted = []

    def recover(*args, **kwargs):
        prior.raw["remote_report_recovery"] = {"status": "confirmed_absent"}
        return {key: prior}

    def submit(batch, artifact_directory, *, progress):
        submitted.extend(batch)
        return {key: DatabaseEvidence("MTBP", "found", "new report")}

    monkeypatch.setattr(service, "_recover_mtbp_timeouts", recover)
    monkeypatch.setattr(service, "_search_mtbp_batch", submit)

    results = service._search_mtbp(
        [variant],
        tmp_path / "mtbp",
        progress=None,
        prior_evidence={key: [prior]},
    )

    assert submitted == [variant]
    assert results[key].status == "found"


def test_mtbp_late_recovery_failure_keeps_original_timeout(tmp_path, monkeypatch):
    variant = ArcherTsvReader().read(FIXTURE)[3]
    service = BrowserReviewService(
        profile_root=tmp_path,
        request_delay_ms=0,
        request_delay_max_ms=0,
    )
    timeout = DatabaseEvidence(
        "MTBP", "timeout", "late", raw={"analysis_id": "ARCHER-late"}
    )
    monkeypatch.setattr(
        service,
        "_search_mtbp_batch",
        lambda batch, directory, *, progress: {
            service.variant_key(variant): timeout
        },
    )
    monkeypatch.setattr(
        service,
        "_recover_mtbp_timeouts",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("Edge unavailable")),
    )

    results = service._search_mtbp([variant], tmp_path / "mtbp", progress=None)

    assert results[service.variant_key(variant)] is timeout


def test_mtbp_late_recovery_opens_existing_report_without_form_submission(
    tmp_path, monkeypatch
):
    from dataclasses import replace
    from archer_processor.services.evidence_audit import EvidenceAuditIndex, write_evidence_audit

    variant = ArcherTsvReader().read(FIXTURE)[3]
    second = replace(variant, sample=variant.sample + "-replicate")
    service = BrowserReviewService(profile_root=tmp_path, navigation_timeout_ms=100)
    analysis_id = "ARCHER-late"

    class Locator:
        def __init__(self, text=""):
            self.text = text

        def inner_text(self, **kwargs):
            return self.text

        def count(self):
            return 0

    class Link:
        def __init__(self, page):
            self.page = page

        def count(self):
            return 1

        def click(self):
            self.page.url = "https://mtbp.org/patients/1/sample/1/report/2/"

    class Page:
        def __init__(self):
            self.url = "https://mtbp.org/patients/"

        def get_by_role(self, role, *, name, exact):
            assert (role, name, exact) == ("link", analysis_id, True)
            return Link(self)

        def wait_for_url(self, pattern, *, timeout):
            assert pattern.fullmatch(self.url)

        def locator(self, selector):
            if selector == "body":
                return Locator(
                    "Pipeline version: 7.6.4\nHuman genome: GRCh37/hg19\n"
                    "Cancer type: Blood"
                )
            if selector == "[data-tooltip-html*='VEP:']":
                return Locator()
            raise AssertionError(f"unexpected selector: {selector}")

    page = Page()
    visited = []

    class Context:
        pages = [page]

        def close(self):
            pass

    class Runtime:
        chromium = None

        def __init__(self):
            self.chromium = self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def launch_persistent_context(self, *args, **kwargs):
            return Context()

    monkeypatch.setattr(
        service, "_browser_api", lambda: (lambda: Runtime(), Exception, TimeoutError)
    )
    monkeypatch.setattr(
        service,
        "_goto_with_retries",
        lambda page, url, **kwargs: (
            visited.append(url),
            setattr(page, "url", url),
        )[-1],
    )
    monkeypatch.setattr(service, "_session_authenticated", lambda database, page: True)
    monkeypatch.setattr(
        service,
        "_extract_mtbp_rows",
        lambda page: [
            {
                "section": "Putative functionally relevant variants: 1",
                "gene": "TP53",
                "gene_info": "TS SF",
                "alteration": "Mutation\nmissense\np.Arg175His\nexon 5/11",
                "identity_text": "p.Arg175His ENST00000269305.4:c.524G>A",
                "functional_evidence": "Evidence A: Pathogenic",
                "biomarkers": "Not contemplated",
                "source_links": [],
            }
        ],
    )
    screenshot = tmp_path / "mtbp" / "capture.png"
    captured = []
    monkeypatch.setattr(
        service,
        "_capture_mtbp_variant_screenshot",
        lambda page, variant, directory: (captured.append(variant), screenshot)[1],
    )
    deleted = []

    for candidate in (variant, second):
        write_evidence_audit(
            tmp_path / "mtbp", "MTBP", candidate,
            DatabaseEvidence("MTBP", "not_found", "Stale canonical result."),
        )

    def delete_after_local_persistence(page, candidate_analysis_id):
        assert captured == [variant, second]
        audit_path = service._screenshot_path(
            tmp_path / "mtbp", "MTBP", variant
        ).with_suffix(".audit.json")
        assert audit_path.exists()
        for candidate in (variant, second):
            checkpoint = EvidenceAuditIndex.build(tmp_path).best("MTBP", candidate)
            assert checkpoint[1]["status"] == "found"
            assert checkpoint[1]["requested_identity"]["sample"] == candidate.sample
            assert checkpoint[1]["query_attempts"] == [candidate.hgvsc]
        deleted.append(candidate_analysis_id)
        return {"status": "deleted", "message": "removed"}

    monkeypatch.setattr(
        service, "_delete_mtbp_report", delete_after_local_persistence
    )
    timeout = DatabaseEvidence(
        "MTBP",
        "timeout",
        "late",
        accession=variant.hgvsc,
        raw={"analysis_id": analysis_id, "query_attempts": [variant.hgvsc]},
    )

    recovered = service._recover_mtbp_timeouts(
        [(variant, timeout), (second, replace(timeout, raw=dict(timeout.raw)))],
        tmp_path / "mtbp", progress=None
    )

    assert recovered[service.variant_key(variant)].status == "found"
    assert recovered[service.variant_key(second)].status == "found"
    assert recovered[service.variant_key(variant)].raw["late_report_recovered"] is True
    assert recovered[service.variant_key(variant)].raw["remote_report_cleanup"]["status"] == "deleted"
    assert deleted == [analysis_id]
    assert visited[0] == service.login_url("MTBP")
    assert visited.count(MTBP_REPORTS_URL) == 1
    for candidate in (variant, second):
        checkpoint = EvidenceAuditIndex.build(tmp_path).best("MTBP", candidate)
        assert checkpoint[1]["raw"]["remote_report_cleanup"]["status"] == "deleted"


class _FakeMtbpDialog:
    type = "confirm"

    def __init__(self):
        self.accepted = False

    def accept(self):
        self.accepted = True

    def dismiss(self):
        self.accepted = False


class _FakeMtbpReportLink:
    def __init__(self, page, analysis_id):
        self.page = page
        self.analysis_id = analysis_id

    def count(self):
        return int(self.analysis_id in self.page.reports)

    def locator(self, selector):
        assert selector == "xpath=ancestor::tr[1]"
        return _FakeMtbpRow(self.page, self.analysis_id)

    def wait_for(self, *, state, timeout):
        assert state == "detached"
        assert self.analysis_id not in self.page.reports


class _FakeMtbpRow:
    def __init__(self, page, analysis_id):
        self.page = page
        self.analysis_id = analysis_id

    def locator(self, selector):
        assert selector == "button.delete-patient"
        return _FakeMtbpDeleteButton(self.page, self.analysis_id)


class _FakeMtbpDeleteButton:
    def __init__(self, page, analysis_id):
        self.page = page
        self.analysis_id = analysis_id

    def count(self):
        return int(self.analysis_id in self.page.reports)

    def get_attribute(self, name):
        assert name == "data-patient-name"
        return self.analysis_id

    def click(self):
        dialog = _FakeMtbpDialog()
        self.page.dialog_handler(dialog)
        self.page.dialogs.append(dialog)
        if dialog.accepted:
            self.page.reports.remove(self.analysis_id)


class _FakeMtbpGeneratedButtons:
    def __init__(self, page):
        self.page = page

    def count(self):
        return len([name for name in self.page.reports if name.startswith("ARCHER-")])

    def nth(self, index):
        analysis_id = [
            name for name in self.page.reports if name.startswith("ARCHER-")
        ][index]
        return _FakeMtbpDeleteButton(self.page, analysis_id)


class _FakeMtbpAllDeleteButtons:
    def __init__(self, page):
        self.page = page

    def count(self):
        return len(self.page.reports)


class _FakeMtbpReportsPage:
    def __init__(self, reports):
        self.reports = list(reports)
        self.url = "https://mtbp.org/analyse/"
        self.dialog_handler = None
        self.dialogs = []
        self.waits = []

    def goto(self, url, **kwargs):
        self.url = url

    def get_by_role(self, role, *, name, exact):
        assert role == "link"
        assert exact
        return _FakeMtbpReportLink(self, name)

    def locator(self, selector):
        if selector == "button.delete-patient[data-patient-name^='ARCHER-']":
            return _FakeMtbpGeneratedButtons(self)
        if selector == "button.delete-patient":
            return _FakeMtbpAllDeleteButtons(self)
        raise AssertionError(selector)

    def once(self, event, handler):
        assert event == "dialog"
        self.dialog_handler = handler

    def wait_for_timeout(self, milliseconds):
        self.waits.append(milliseconds)


def test_mtbp_deletes_exact_generated_report_after_confirming(tmp_path):
    service = BrowserReviewService(profile_root=tmp_path)
    page = _FakeMtbpReportsPage(["manual-report", "ARCHER-20260802T120000Z-test"])

    outcome = service._delete_mtbp_report(
        page, "ARCHER-20260802T120000Z-test"
    )

    assert outcome["status"] == "deleted"
    assert page.reports == ["manual-report"]
    assert len(page.dialogs) == 1
    assert page.dialogs[0].accepted
    assert sum(page.waits) >= 3_000


def test_mtbp_delete_is_idempotent_when_exact_report_is_already_absent(tmp_path):
    service = BrowserReviewService(profile_root=tmp_path)
    page = _FakeMtbpReportsPage(["manual-report"])

    outcome = service._delete_mtbp_report(page, "ARCHER-already-gone")

    assert outcome["status"] == "already_absent"
    assert page.reports == ["manual-report"]


def test_mtbp_delete_reopens_report_list_from_detail_page(tmp_path):
    service = BrowserReviewService(profile_root=tmp_path)
    analysis_id = "ARCHER-on-detail-page"
    page = _FakeMtbpReportsPage(["manual-report", analysis_id])
    page.url = "https://mtbp.org/patients/42/sample/7/report/9/"
    visited = []

    def open_reports(candidate_page, url, **kwargs):
        visited.append(url)
        candidate_page.goto(url)

    service._goto_with_retries = open_reports

    outcome = service._delete_mtbp_report(page, analysis_id)

    assert visited == [
        "https://mtbp.org/patients/",
        "https://mtbp.org/patients/",
    ]
    assert outcome["status"] == "deleted"
    assert page.reports == ["manual-report"]


def test_mtbp_resume_retries_failed_cleanup_without_resubmitting(
    tmp_path, monkeypatch
):
    from archer_processor.services.evidence_audit import EvidenceAuditIndex, write_evidence_audit

    variant = ArcherTsvReader().read(FIXTURE)[3]
    analysis_id = "ARCHER-cleanup-retry"
    page = _FakeMtbpReportsPage(["manual-report", analysis_id])
    service = BrowserReviewService(profile_root=tmp_path)

    class Context:
        pages = [page]

        def close(self):
            pass

    class Runtime:
        chromium = None

        def __init__(self):
            self.chromium = self

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def launch_persistent_context(self, *args, **kwargs):
            return Context()

    monkeypatch.setattr(
        service, "_browser_api", lambda: (lambda: Runtime(), Exception, TimeoutError)
    )
    monkeypatch.setattr(
        service,
        "_goto_with_retries",
        lambda candidate_page, url, **kwargs: candidate_page.goto(url),
    )
    monkeypatch.setattr(service, "_session_authenticated", lambda *args: True)
    prior = DatabaseEvidence(
        "MTBP",
        "found",
        "captured",
        raw={
            "analysis_id": analysis_id,
            "screenshots": [{"path": "saved.png", "url": ""}],
            "remote_report_cleanup": {"status": "failed"},
        },
    )
    write_evidence_audit(tmp_path / "mtbp", "MTBP", variant, prior)

    recovered = service._recover_mtbp_timeouts(
        [(variant, prior)], tmp_path / "mtbp", progress=None
    )

    evidence = recovered[service.variant_key(variant)]
    assert evidence is prior
    assert evidence.raw["remote_report_cleanup"]["status"] == "deleted"
    assert page.reports == ["manual-report"]
    checkpoint = EvidenceAuditIndex.build(tmp_path).best("MTBP", variant)
    assert checkpoint[1]["raw"]["remote_report_cleanup"]["status"] == "deleted"


def test_mtbp_finalization_deletes_incomplete_report_after_saving_audit(
    tmp_path, monkeypatch
):
    service = BrowserReviewService(profile_root=tmp_path)
    variant = ArcherTsvReader().read(FIXTURE)[3]
    evidence = DatabaseEvidence(
        "MTBP",
        "partial_capture",
        "Screenshot requires retry.",
        raw={"analysis_id": "ARCHER-incomplete", "screenshots": []},
    )
    audit_path = tmp_path / "mtbp" / "incomplete.audit.json"
    audit_path.parent.mkdir()

    deleted = []
    monkeypatch.setattr(
        service,
        "_delete_mtbp_report",
        lambda page, analysis_id: deleted.append(analysis_id)
        or {"status": "deleted", "message": "deleted"},
    )

    outcome = service._finalize_mtbp_report(
        object(), "ARCHER-incomplete", [(audit_path, variant, evidence)]
    )

    assert outcome["status"] == "deleted"
    assert deleted == ["ARCHER-incomplete"]
    assert audit_path.exists()
    assert evidence.raw["remote_report_cleanup"] == outcome


def test_mtbp_finalization_deletes_complete_report_with_legitimate_not_found(
    tmp_path, monkeypatch
):
    service = BrowserReviewService(profile_root=tmp_path)
    variants = ArcherTsvReader().read(FIXTURE)[3:5]
    found = DatabaseEvidence(
        "MTBP",
        "found",
        "matched",
        raw={"analysis_id": "ARCHER-mixed", "screenshots": [{"path": "saved.png"}]},
    )
    not_found = DatabaseEvidence(
        "MTBP",
        "not_found",
        "no matching row",
        raw={"analysis_id": "ARCHER-mixed", "screenshots": []},
    )
    (tmp_path / "mtbp").mkdir()
    records = [
        (tmp_path / "mtbp" / "found.audit.json", variants[0], found),
        (tmp_path / "mtbp" / "not-found.audit.json", variants[1], not_found),
    ]
    deleted = []
    monkeypatch.setattr(
        service,
        "_delete_mtbp_report",
        lambda page, analysis_id: deleted.append(analysis_id)
        or {"status": "deleted", "message": "deleted"},
    )

    outcome = service._finalize_mtbp_report(object(), "ARCHER-mixed", records)

    assert outcome["status"] == "deleted"
    assert deleted == ["ARCHER-mixed"]
    assert all(item.raw["remote_report_cleanup"]["status"] == "deleted" for _, _, item in records)


def test_mtbp_preflight_removes_every_archer_report_before_submission(tmp_path):
    service = BrowserReviewService(profile_root=tmp_path)
    reports = [
        "manual-1",
        "ARCHER-old-1",
        "ARCHER-old-2",
        "manual-2",
        "ARCHER-old-3",
    ]
    page = _FakeMtbpReportsPage(reports)

    outcome = service._cleanup_stale_mtbp_reports(page, progress=None)

    assert page.reports == ["manual-1", "manual-2"]
    assert outcome["status"] == "deleted_stale"
    assert outcome["deleted_stale_reports"] == [
        "ARCHER-old-1",
        "ARCHER-old-2",
        "ARCHER-old-3",
    ]
    assert outcome["remaining_reports"] == 2
    assert outcome["remaining_archer_reports"] == 0


def test_mtbp_preflight_enforces_one_archer_report_limit_even_below_account_capacity(
    tmp_path,
):
    service = BrowserReviewService(profile_root=tmp_path)
    reports = ["manual-1", "ARCHER-pending", "manual-2", "manual-3"]
    page = _FakeMtbpReportsPage(reports)

    outcome = service._cleanup_stale_mtbp_reports(page, progress=None)

    assert page.reports == ["manual-1", "manual-2", "manual-3"]
    assert outcome["status"] == "deleted_stale"
    assert outcome["remaining_reports"] == 3
    assert outcome["remaining_archer_reports"] == 0


def test_mtbp_preflight_logs_capacity_and_protected_report_counts(tmp_path):
    service = BrowserReviewService(profile_root=tmp_path)
    page = _FakeMtbpReportsPage(
        ["manual-1", "ARCHER-incomplete", "manual-2"]
    )
    messages = []

    outcome = service._cleanup_stale_mtbp_reports(
        page,
        progress=messages.append,
        protected_analysis_ids={"ARCHER-incomplete"},
    )

    assert outcome["remaining_reports"] == 2
    assert messages == [
        "MTBP: removed old app report ARCHER-incomplete",
        "MTBP PREFLIGHT | reports=2 | archer_reports=0 | protected_reports=1 | "
        "available_archer_slots=1 | cleanup=deleted_stale"
    ]


def test_mtbp_preflight_removes_protected_archer_report_before_new_submission(tmp_path):
    service = BrowserReviewService(profile_root=tmp_path)
    page = _FakeMtbpReportsPage(
        ["manual-1", "ARCHER-incomplete", "manual-2", "ARCHER-safe", "manual-3"]
    )

    outcome = service._cleanup_stale_mtbp_reports(
        page,
        progress=None,
        protected_analysis_ids={"ARCHER-incomplete"},
    )

    assert "ARCHER-incomplete" not in page.reports
    assert "ARCHER-safe" not in page.reports
    assert outcome["deleted_stale_reports"] == ["ARCHER-incomplete", "ARCHER-safe"]


def test_mtbp_preflight_never_treats_manual_reports_as_archer_capacity(tmp_path):
    service = BrowserReviewService(profile_root=tmp_path)
    page = _FakeMtbpReportsPage([f"manual-{index}" for index in range(5)])

    outcome = service._cleanup_stale_mtbp_reports(page, progress=None)

    assert page.reports == [f"manual-{index}" for index in range(5)]
    assert outcome["remaining_archer_reports"] == 0
    assert outcome["available_archer_slots"] == 1
