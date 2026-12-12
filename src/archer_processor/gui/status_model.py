from __future__ import annotations

from dataclasses import dataclass
from collections import Counter
from datetime import datetime
from enum import Enum
from typing import Sequence

from archer_processor.core.models import DatabaseEvidence, VariantRecord
from archer_processor.services.evidence_audit import is_completed_evidence


class RunPhase(str, Enum):
    READY = "ready"
    LOADING = "loading"
    RUNNING = "running"
    PAUSING = "pausing"
    PAUSED = "paused"
    STOPPING = "stopping"
    INTERRUPTED = "interrupted"
    RETRY_AVAILABLE = "retry_available"
    COMPLETE = "complete"
    REPORT_PENDING = "report_pending"

    @property
    def label(self) -> str:
        return {
            RunPhase.READY: "Ready",
            RunPhase.LOADING: "Loading workbook",
            RunPhase.RUNNING: "Running",
            RunPhase.PAUSING: "Pausing",
            RunPhase.PAUSED: "Paused",
            RunPhase.STOPPING: "Stopping",
            RunPhase.INTERRUPTED: "Interrupted · resume available",
            RunPhase.RETRY_AVAILABLE: "Complete · retry available",
            RunPhase.COMPLETE: "Complete",
            RunPhase.REPORT_PENDING: "Report save pending",
        }[self]


class CellState(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETE = "complete"
    NOT_FOUND = "not_found"
    MANUAL_REVIEW = "manual_review"
    RETRY = "retry"
    STOPPED = "stopped"
    SKIPPED = "skipped"
    REPORT_SAVED = "report_saved"
    SAVE_PENDING = "save_pending"
    NOT_READY = "not_ready"
    NOT_SELECTED = "not_selected"


@dataclass(frozen=True, slots=True)
class RunActivity:
    occurred_at: datetime
    patient_id: str = ""
    database: str = ""
    variant_label: str = ""
    action: str = ""
    message: str = ""
    severity: str = "info"


@dataclass(frozen=True, slots=True)
class RunSnapshot:
    phase: RunPhase = RunPhase.READY
    current_patient: int = 0
    patient_total: int = 0
    patient_id: str = ""
    database: str = ""
    variant_label: str = ""
    action: str = ""
    completed_sources: int = 0
    source_total: int = 0
    started_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class StatusCell:
    state: CellState
    label: str
    detail: str = ""
    coverage: str = ""
    missing: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PatientStatusRow:
    patient_id: str
    variant_count: int
    cells: dict[str, StatusCell]


STATE_LABELS = {
    CellState.QUEUED: "Queued",
    CellState.RUNNING: "Running",
    CellState.COMPLETE: "Complete",
    CellState.NOT_FOUND: "Not found",
    CellState.MANUAL_REVIEW: "Manual review",
    CellState.RETRY: "Retry",
    CellState.STOPPED: "Stopped",
    CellState.SKIPPED: "Skipped",
    CellState.REPORT_SAVED: "Report saved",
    CellState.SAVE_PENDING: "Save pending",
    CellState.NOT_READY: "Not ready",
    CellState.NOT_SELECTED: "Not selected",
}

STATE_PRIORITY = {
    CellState.RUNNING: 6,
    CellState.RETRY: 5,
    CellState.QUEUED: 4,
    CellState.NOT_FOUND: 3,
    CellState.MANUAL_REVIEW: 4,
    CellState.COMPLETE: 2,
    CellState.SKIPPED: 1,
    CellState.NOT_SELECTED: 1,
}


def cell_state_for_evidence(evidence: DatabaseEvidence) -> CellState:
    if evidence.status.strip().casefold() in {"skipped", "not_applicable"}:
        return CellState.SKIPPED
    if evidence.status.strip().casefold() in {"manual_review", "manual"}:
        return CellState.MANUAL_REVIEW
    if evidence.status.strip().casefold() == "not_found":
        return CellState.NOT_FOUND
    if is_completed_evidence(evidence):
        return CellState.COMPLETE
    return CellState.RETRY


def build_patient_status_rows(
    variants: Sequence[VariantRecord],
    *,
    databases: Sequence[str],
    evidence: dict[str, list[DatabaseEvidence]],
    skipped_keys: set[str],
    report_outcomes: dict[str, str],
    active: tuple[str, str] | set[tuple[str, str]] | None = None,
    active_keys: set[tuple[str, str]] | None = None,
    selected_sources: set[str] | None = None,
    search_variants: Sequence[VariantRecord] | None = None,
) -> list[PatientStatusRow]:
    grouped: dict[str, list[VariantRecord]] = {}
    for variant in variants:
        grouped.setdefault(variant.patient_id, []).append(variant)

    # Use the exact row selection from the queue, including duplicate TSV keys.
    eligible = {}
    for variant in variants if search_variants is None else search_variants:
        if f"{variant.sample}|{variant.hgvsc}" not in skipped_keys:
            eligible.setdefault(variant.patient_id, []).append(variant)
    rows: list[PatientStatusRow] = []
    active_sources = {active} if isinstance(active, tuple) else (active or set())
    for patient_id, patient_variants in grouped.items():
        wanted = eligible.get(patient_id, [])
        total = len(wanted)
        excluded = len(patient_variants) - total
        cells: dict[str, StatusCell] = {}
        for database in databases:
            states: list[CellState] = []
            details: list[str] = []
            missing = []
            hits = attempted = 0
            layout_warning = False
            for variant in wanted:
                key = f"{variant.sample}|{variant.hgvsc}"
                item = next(
                    (
                        candidate
                        for candidate in evidence.get(key, [])
                        if candidate.database == database
                    ),
                    None,
                )
                if item is None:
                    state = (
                        CellState.NOT_SELECTED
                        if selected_sources is not None and database not in selected_sources
                        else CellState.QUEUED
                    )
                else:
                    state = cell_state_for_evidence(item)
                    if (database == "MTBP" and state == CellState.COMPLETE
                            and item.raw.get("match_basis") == "unique_gene_without_reported_identity"):
                        state = CellState.MANUAL_REVIEW
                if (
                    (patient_id, database) in active_sources
                    and (active_keys is None or (key, database) in active_keys)
                    and state in {CellState.QUEUED, CellState.RETRY}
                ):
                    state = CellState.RUNNING
                states.append(state)
                lookup = ""
                if item is not None:
                    attempted += 1
                    lookup = item.status
                    if database == "MTBP" or item.status == "partial_capture":
                        lookup = item.raw.get("lookup_status", item.status)
                    hits += int(lookup == "found" and state != CellState.MANUAL_REVIEW)
                    layout_warning |= bool(item.raw.get("layout_warning") or item.status == "layout_changed"
                                           or item.raw.get("failure_kind") == "layout_changed")
                    details.append(f"{variant.display_name} · {item.status} · {item.summary}")
                elif state is CellState.NOT_SELECTED:
                    details.append("This source is not selected for the current search.")
                else:
                    details.append(f"{variant.display_name} · {STATE_LABELS[state]}")
                if lookup != "found" or state != CellState.COMPLETE:
                    missing.append(variant.display_name)
            state = max(states, key=STATE_PRIORITY.get, default=CellState.SKIPPED)
            counts = Counter(states)
            label = STATE_LABELS[state]
            if len(counts) > 1:
                label += f" ({counts[state]}/{total})"
            coverage = ""
            if attempted:
                if state in {CellState.QUEUED, CellState.RUNNING, CellState.NOT_SELECTED}:
                    if hits:
                        label += f"\nTreff {hits}/{total}"
                else:
                    complete = counts[CellState.COMPLETE] == total and hits == total
                    coverage = "green" if complete else "yellow" if hits else "red"
                    if layout_warning:
                        label = "Sjekk nettsiden"
                        coverage = "yellow" if hits else "red"
                    elif state in {CellState.COMPLETE, CellState.NOT_FOUND}:
                        label = "" if hits or counts[CellState.NOT_FOUND] == total else "Uten resultat"
                    if counts[CellState.NOT_FOUND] == total and not layout_warning:
                        label = f"Ingen treff 0/{total}"
                    else:
                        label = (label + "\n" if label else "") + f"Treff {hits}/{total}"
            summary = " · ".join(
                f"{STATE_LABELS[item_state]}: {count}"
                for item_state, count in counts.items()
            )
            scope = f"{total} til søk · {excluded} utelatt"
            cells[database] = StatusCell(state, label, "\n".join([scope, summary, *details]), coverage, tuple(missing))

        report_state = {
            "created": CellState.REPORT_SAVED,
            "updated": CellState.REPORT_SAVED,
            "locked": CellState.SAVE_PENDING,
            "failed": CellState.RETRY,
        }.get(report_outcomes.get(patient_id, ""), CellState.NOT_READY)
        required = set(databases) if selected_sources is None else set(databases) & selected_sources
        ready = bool(required and total and all(cells[db].coverage == "green" for db in required))
        label = "Klar for vedlegg" if ready and report_state == CellState.NOT_READY else STATE_LABELS[report_state]
        cells["Report"] = StatusCell(report_state, label)
        rows.append(PatientStatusRow(patient_id, total, cells))
    return rows
