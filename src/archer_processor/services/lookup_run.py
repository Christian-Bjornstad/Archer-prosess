"""Transient state for a single Edge lane in one run. Never restored from a workbook."""
from collections import Counter
from copy import deepcopy
from pathlib import Path
import shutil
from time import monotonic
from uuid import uuid4

from archer_processor.core.models import DatabaseEvidence
from .capture_validation import validate_capture
from .variant_identity import genomic_identity


def _key(service, db, v):
    if db == "MTBP" or not all((v.symbol, v.hgvsc, v.genomic_location, v.ref_allele, v.alt_allele)):
        return None
    identity = genomic_identity(v)
    if not identity:
        return None
    return (db, identity, v.symbol, v.hgvsc, v.hgvsp, v.transcript, v.genomic_location,
            v.ref_allele, v.alt_allele, v.variant_type, v.cosmic_id, v.dbsnp_id,
            tuple(service.query_plan(db, v)))


def _paths(item):
    paths = [row.get("path") for row in item.raw.get("screenshots", [])]
    if item.raw.get("screenshot"):
        paths.append(item.raw["screenshot"])
    return paths


def _check_images(item):
    if item.database == "MTBP" or item.status != "found":
        return
    paths = _paths(item)
    if any(not path or not validate_capture(Path(path)).valid for path in set(paths)):
        item.status = "partial_capture"
        item.raw["lookup_status"] = "found"
        item.raw["failure_stage"] = "capture"
        item.raw.pop("screenshot", None)
        item.raw.pop("screenshots", None)
        item.summary += " Et bilde mangler eller er uleselig."


def _reuse(evidence, folder):
    if not evidence:
        return None
    item = deepcopy(evidence)
    paths = _paths(item)
    if not paths or not all(isinstance(p, str) and p for p in paths):
        return None
    copies = {}
    try:
        if not all(validate_capture(Path(path)).valid for path in set(paths)):
            return None
        folder.mkdir(parents=True, exist_ok=True)
        for path in set(paths):
            target = folder / f"{uuid4().hex}.png"
            copies[path] = str(target)
            shutil.copyfile(path, target)
    except OSError:
        for path in copies.values():
            Path(path).unlink(missing_ok=True)
        return None
    for row in item.raw.get("screenshots", []):
        row["path"] = copies[row["path"]]
    if item.raw.get("screenshot"):
        item.raw["screenshot"] = copies[item.raw["screenshot"]]
    item.raw["reused"] = True
    return item


def _transient(item):
    return (item.status in {"error", "timeout", "session_lost", "partial_capture", "transient"}
            and not item.raw.get("layout_warning")
            and item.raw.get("failure_kind") in (None, "", "transient"))


class LookupRun:
    def __init__(self, revision=0):
        self.revision = revision
        self.retrying = False
        self.cache = {}
        self.failures = Counter()
        self.paused = set()
        self.clinvar_blocked = False

    def annotate(self, item, elapsed):
        _check_images(item)
        item.raw["setup_revision"] = self.revision
        item.raw["run_seconds"] = round(elapsed, 2)
        if self.retrying:
            item.raw["run_retries"] = 1

    def search(self, service, db, variants, folder, published, progress, prior):
        key = service.variant_key
        started = monotonic()
        results = {}
        pending = []
        self.retrying = False
        def interrupted(variant, status, message):
            if db == "MTBP":
                items = (prior or {}).get(key(variant), [])
                for old in items:
                    if old.database == db and old.raw.get("analysis_id"):
                        return deepcopy(old)
            return DatabaseEvidence(db, status, message)

        for variant in variants:
            service._check_cancelled()
            cached = _reuse(self.cache.get(_key(service, db, variant)), folder)
            if cached:
                cached.raw.pop("run_retries", None)
                self.annotate(cached, 0)
                results[key(variant)] = cached
            elif db in self.paused:
                item = interrupted(variant, "deferred", "Kilden er satt på pause for denne kjøringen.")
                if db == "ClinVar" and self.clinvar_blocked:
                    item.raw["failure_stage"] = "browser_verification"
                results[key(variant)] = item
            else:
                pending.append(variant)
        if not pending:
            return results

        def attempt(batch):
            service._check_cancelled()
            before = dict(published)
            try:
                found = service._search_database(db, batch, folder, progress=progress, prior_evidence=prior)
            except Exception as exc:
                # A disconnected Edge window may have delivered earlier results.
                found = {k: v for k, v in published.items() if before.get(k) is not v}
                progress(f"{db} · avbrutt i Edge ({type(exc).__name__})")
            for variant in batch:
                k = key(variant)
                if k not in found:
                    found[k] = interrupted(variant, "submission_unknown" if db == "MTBP" else "error",
                                                "Oppslag avbrutt i Edge.")
                if published.get(k) is not found[k]:
                    self.annotate(found[k], monotonic() - started)
                results[k] = found[k]

        attempt(pending)
        retry = [v for v in pending if db != "MTBP" and _transient(results[key(v)])]
        blocked = {"login_required", "unauthorized", "verification_required", "quota_exhausted", "rate_limited"}
        if any(item.status in blocked for item in results.values()):
            self.paused.add(db)
            retry = []
        if retry and any(results[key(v)].status == "session_lost" for v in retry):
            from .browser_sessions import BrowserSessionCheckService

            service._check_cancelled()
            session = BrowserSessionCheckService(service).check(db)
            if session.status not in {"authenticated", "public"}:
                self.paused.add(db)
                for variant in retry:
                    k = key(variant)
                    if results[k].status == "session_lost" and session.status == "login_required":
                        results[k] = deepcopy(results[k])
                        results[k].status = "login_required"
                retry = []
        if retry:
            progress(f"{db} · prøver {len(retry)} uferdige på nytt")
            service._check_cancelled()
            self.retrying = True
            attempt(retry)
        live = [results[key(v)] for v in pending]
        if db == "ClinVar" and any(v.raw.get("failure_stage") == "browser_verification" for v in live):
            self.clinvar_blocked = True
        failed = all(_transient(item) or item.status == "layout_changed" or item.raw.get("layout_warning")
                     for item in live)
        self.failures[db] = self.failures[db] + 1 if failed else 0
        if (self.failures[db] >= 2 or any(item.status in blocked for item in live)
                or db == "MTBP" and any(item.status in {"submission_unknown", "timeout", "error"}
                                        or item.raw.get("analysis_id") and item.status == "partial_capture"
                                        for item in live)):
            self.paused.add(db)
        if db in self.paused:
            progress(f"{db} · satt på pause. Andre kilder fortsetter.")
        for variant, item in zip(pending, live):
            cache_key = _key(service, db, variant)
            if (cache_key and item.status == "found" and not item.raw.get("layout_warning")
                    and not item.raw.get("screenshot_warning") and not item.raw.get("diagnostic_screenshot")):
                self.cache[cache_key] = deepcopy(item)
        self.retrying = False
        return results
