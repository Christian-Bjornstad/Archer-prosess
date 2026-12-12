"""Progress and strictly allowlisted support data without free text or patient keys."""
from collections import Counter
from math import isfinite
import re

from archer_processor import __version__
from .browser_review import BROWSER_DATABASES
from .evidence_audit import RETRYABLE_EVIDENCE_STATUSES


def support_report(evidence, revision, edge_version):
    def number(value, limit):
        return value if type(value) is int and 0 <= value <= limit else 0

    incidents = []
    for items in evidence.values():
        for item in items:
            if item.database not in BROWSER_DATABASES or item.status not in RETRYABLE_EVIDENCE_STATUSES:
                continue
            raw = item.raw
            seconds = raw.get("run_seconds")
            incidents.append({
                "source":item.database, "status":item.status,
                "frame":number(raw.get("failed_frame"), 5),
                "step":number(raw.get("failed_step"), 6),
                "setup_revision":number(raw.get("setup_revision"), 99999999),
                "retries":number(raw.get("run_retries"), 1),
                "layout":bool(raw.get("layout_warning")),
                "seconds":round(seconds) if type(seconds) in (int,float) and 0 <= seconds <= 86400
                          and isfinite(seconds) else None,
            })
    return {"app":__version__, "setup_revision":number(revision,99999999),
            "edge":edge_version if re.fullmatch(r"[0-9]{1,5}(?:\.[0-9]{1,5}){3}",edge_version) else None,
            "incidents": sorted(incidents,key=lambda row: (row["source"],row["status"]))}


def duration(seconds):
    seconds = max(0, round(seconds))
    return f"{seconds//60} min {seconds%60} s" if seconds >= 60 else f"{seconds} s"


class RunProgress:
    def __init__(self, pairs, now):
        self.pairs = set(pairs)
        self.started = now
        self.done = set()
        self.reused = set()
        self.active = {}
        self.spent = Counter()
        self.totals = Counter(db for _, db in pairs)

    def record(self, evidence):
        for key, items in evidence.items():
            for item in items:
                pair = (key, item.database)
                if pair in self.pairs:
                    self.done.add(pair)
                    if item.raw.get("reused"):
                        self.reused.add(pair)

    def source(self, db, running, now):
        if running:
            self.active.setdefault(db, now)
        else:
            self.spent[db] += now - self.active.pop(db, now)

    def summary(self, now):
        n, total = len(self.done), len(self.pairs)
        elapsed = now - self.started
        text = f"{n}/{total} oppslag · {duration(elapsed)}"
        if 0 < n < total:
            text += f" · ca. {duration(elapsed * (total - n) / n)} igjen"
        if self.reused:
            text += f" · {len(self.reused)} gjenbrukt"
        return text

    def details(self, now):
        counts = Counter(db for _, db in self.done)
        lines = []
        for db, total in sorted(self.totals.items()):
            elapsed = self.spent[db] + now - self.active.get(db, now)
            lines.append(f"{db} · {counts[db]}/{total} · {duration(elapsed)}")
        return "\n".join(lines)
