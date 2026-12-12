from dataclasses import replace
from pathlib import Path

from PIL import Image, ImageDraw
from archer_processor.core.models import VariantRecord, DatabaseEvidence
from archer_processor.services.browser_review import BrowserReviewService
from archer_processor.services.lookup_run import LookupRun

V = VariantRecord(Path("example.tsv"),1,"A","TP53","NM_000546.6:c.524G>A","p.Arg175His",
                  genomic_location="chr17:7578406",ref_allele="C",alt_allele="T")


def test_strict_per_run_reuse_and_missing_file(tmp_path):
    service = BrowserReviewService()
    service.lookup_run = LookupRun()
    calls = []
    def lookup(db, variants, folder, **kwargs):
        calls.append(db)
        folder.mkdir(exist_ok=True)
        image = Image.new("RGB",(300,120))
        ImageDraw.Draw(image).rectangle((0,0,120,60),fill="white")
        image.save(folder / "test.png")
        return {service.variant_key(v): DatabaseEvidence(db,"found", raw={"screenshot":str(folder / "test.png")}) for v in variants}
    service._search_database = lookup
    def run(v, db="ClinVar"):
        return service.search_variants([v], [db], tmp_path/v.sample)[service.variant_key(v)][0]
    first = run(V)
    second = run(replace(V,sample="B"))
    assert second.raw["reused"] and "reused" not in first.raw
    assert Path(second.raw["screenshot"]).parent == tmp_path / "B" / "clinvar"
    assert calls == ["ClinVar"]
    Path(first.raw["screenshot"]).unlink()
    run(replace(V,sample="C"))
    run(replace(V,alt_allele="G"))
    run(replace(V,transcript="NM_2"))
    service.lookup_run = LookupRun()
    run(V)
    assert len(calls) == 5
    run(V,"MTBP")
    run(replace(V,sample="B"),"MTBP")
    assert len(calls) == 7


def test_crash_resumes_only_unpublished_and_pauses_only_broken_site(tmp_path):
    s = BrowserReviewService()
    s.lookup_run = LookupRun()
    other = replace(V,sample="B")
    calls = []
    def lookup(db, variants, folder, **kwargs):
        calls.append(len(variants))
        if len(variants) == 2:
            s._publish_variant_result(V,DatabaseEvidence(db,"not_found"))
        raise RuntimeError("Edge disconnected")
    s._search_database = lookup
    result = s.search_variants([V,other],["ClinVar"],tmp_path)
    assert calls == [2,1] and result[s.variant_key(V)][0].status == "not_found"
    for _ in range(2):
        s.search_variants([V],["ClinVar"],tmp_path)
    n = len(calls)
    assert s.search_variants([V],["ClinVar"],tmp_path)[s.variant_key(V)][0].status == "deferred"
    assert len(calls) == n
    s.search_variants([V],["Franklin"],tmp_path)
    assert len(calls) == n + 2


def test_no_retry_on_layout_login_or_quota(tmp_path):
    for issue in ("login_required","quota_exhausted","identity_mismatch","layout_changed"):
        s = BrowserReviewService()
        s.lookup_run = LookupRun()
        calls = []
        def lookup(db, variants, *args, **kwargs):
            calls.append(db)
            return {s.variant_key(V):DatabaseEvidence(db, issue)}
        s._search_database = lookup
        s.search_variants([V],["Franklin"],tmp_path)
        assert len(calls) == 1


def test_mtbp_checkpoint_survives_crash_and_paused_lane(tmp_path):
    service = BrowserReviewService()
    service.lookup_run = LookupRun()
    attempted = []
    def crash(db, batch, folder, **kwargs):
        attempted.append(db)
        service._publish_mtbp_results({service.variant_key(V): DatabaseEvidence("MTBP","found",raw={"analysis_id":"ARCHER-1"})})
        raise RuntimeError("Edge disconnected")
    service._search_database = crash
    result = service.search_variants([V],["MTBP"],tmp_path)
    saved = result[service.variant_key(V)][0]
    assert saved.status == "partial_capture" and saved.raw["analysis_id"] == "ARCHER-1"
    other = replace(V,sample="B")
    key = service.variant_key(other)
    prior = {key:[DatabaseEvidence("MTBP","timeout",raw={"analysis_id":"ARCHER-2"})]}
    new = service.search_variants([other],["MTBP"],tmp_path,prior_evidence=prior)
    assert new[key][0].raw["analysis_id"] == "ARCHER-2"
    assert attempted == ["MTBP"]


def test_published_results_checkpoint_once_with_retries_and_revision(tmp_path):
    service = BrowserReviewService()
    service.lookup_run = LookupRun(7)
    callbacks = []
    def lookup(db, batch, folder, **kwargs):
        item = DatabaseEvidence(db, "timeout" if not callbacks else "found")
        service._publish_variant_result(V,item)
        return {service.variant_key(V):item}
    service._search_database = lookup
    service.search_variants([V],["Franklin"],tmp_path,checkpoint=callbacks.append)
    assert len(callbacks) == 2
    raw = callbacks[-1][service.variant_key(V)][0].raw
    assert raw["run_retries"] == 1 and raw["setup_revision"] == 7


def test_session_lost_checks_access_once_before_retry(tmp_path,monkeypatch):
    from archer_processor.services.browser_sessions import BrowserSessionCheckService, BrowserSessionStatus
    s = BrowserReviewService()
    s.lookup_run = LookupRun()
    calls = []
    def lookup(db, variants, *args, **kwargs):
        calls.append(db)
        return {s.variant_key(V):DatabaseEvidence(db,"session_lost")}
    def check(self,db):
        calls.append("check")
        return BrowserSessionStatus(db,"login_required","")
    s._search_database = lookup
    monkeypatch.setattr(BrowserSessionCheckService,"check",check)
    result = s.search_variants([V],["Franklin"],tmp_path)
    assert calls == ["Franklin","check"]
    assert result[s.variant_key(V)][0].status == "login_required"
    assert "Franklin" in s.lookup_run.paused


def test_bad_screenshot_is_retried_once_and_never_reused(tmp_path):
    s = BrowserReviewService()
    s.lookup_run = LookupRun()
    calls = []
    def lookup(db, variants, *args, **kwargs):
        calls.append(db)
        return {s.variant_key(V):DatabaseEvidence(db,"found",raw={"screenshot":str(tmp_path/"absent.png")})}
    s._search_database = lookup
    result = s.search_variants([V],["ClinVar"],tmp_path)
    assert calls == ["ClinVar","ClinVar"]
    assert result[s.variant_key(V)][0].status == "partial_capture"
    assert not s.lookup_run.cache
