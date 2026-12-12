"""Local previews and opt-in, per-source browser preferences."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import replace
from pathlib import Path

from PyQt6.QtCore import QRectF, QSignalBlocker, QThread, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QComboBox, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox,
    QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from archer_processor.core.models import DatabaseEvidence, VariantRecord
from archer_processor.gui.theme import Palette
from archer_processor.services.browser_review import BrowserReviewService
from archer_processor.services.capture_areas import (
    EXAMPLES, MAX_AREAS, area_clip, area_slots, areas_for, preview_sections, structure_signature,
)
from archer_processor.services.credentials import CredentialStoreError
from archer_processor.services.search_options import PREFERENCES, preference_key
from archer_processor.services.settings import AppSettings
from archer_processor.services.source_profiles import decode_profile, encode_profile


SOURCE_INFO = {
    "ClinVar": "Kontrollerer gen, endring og posisjon på GRCh37. Flere mulige treff krever kontroll.",
    "OncoKB": "Åpner en somatisk genside eller en genomisk HGVS-adresse på GRCh37.",
    "COSMIC": "Prøver ID-ene i TSV-filen. Uten COSM- eller COSV-ID blir det ingen forespørsel. "
              "Samples filtreres på lymphoid.",
    "Franklin": "Søker i somatisk modus på hg19. Genomisk søk bruker posisjon og begge alleler.",
    "MTBP": "Sender variantene samlet med en generert rapport-ID. Et alternativ brukes ved avvist navn. "
            "En tidligere avvisning i samme kjøring kan endre rekkefølgen.",
}
CAPTURE_INFO = {
    "ClinVar": "Tittel og klassifiseringsoversikt",
    "OncoKB": "Den synlige delen av variantsiden",
    "COSMIC": "Automatisk oversikt, vevsfordeling og filtrerte prøver",
    "Franklin": "Automatiske bilder fra klassifisering og vurderingsverktøy",
    "MTBP": "Automatisk utsnitt av riktig variantrad i pasientrapporten",
}


def examples() -> list[VariantRecord]:
    item = VariantRecord(Path("eksempel.tsv"), 1, "Eksempel", "GENE", "NM_999999.1:c.10A>T",
                         "p.Lys4Ter", genomic_location="chr17:1000", ref_allele="A",
                         alt_allele="T", cosmic_id="COSM123, COSV456")
    return [item, replace(item, hgvsc="NM_999999.1:c.10dup", alt_allele="AA", hgvsp="p.?")]


def observed_identity(item):
    """Only display identities supported by source data, never an echoed query."""
    if item is None:
        return "Ingen oppslag registrert"
    raw = item.raw
    verification = raw.get("identity_verification") or {}
    if not isinstance(verification, dict):
        verification = {}
    mismatch = (verification.get("accepted") is False or item.status == "identity_mismatch"
                or raw.get("failure_kind") == "identity_mismatch")
    prefix = "Avvik · " if mismatch else ""
    identity = ""
    if item.database == "Franklin":
        data = verification.get("returned")
        if isinstance(data, dict) and all(data.get(k) for k in
                                          ("chromosome", "position", "reference", "alternate")):
            identity = (f"chr{data['chromosome']}:{data['position']} "
                        f"{data['reference']}>{data['alternate']} · GRCh37")
        elif verification.get("accepted"):
            identity = str(verification.get("reason", ""))
    elif item.database == "ClinVar":
        # Older ClinVar verification.returned mirrors the input coordinates.
        if verification.get("accepted"):
            identity = " · ".join(filter(None, [item.accession, raw.get("matched_change"),
                                                verification.get("reason")]))
        elif raw.get("rejected_records"):
            prefix = "Avvist · "
            identity = str(raw["rejected_records"][-1].get("reason", ""))
    elif item.database == "COSMIC" and raw.get("record_ids"):
        identity = "ID på siden · " + ", ".join(raw["record_ids"])
    elif item.database == "MTBP":
        identity = " ".join(str(raw.get(k) or "") for k in ("gene", "alteration")).strip()
        if raw.get("match_basis") == "unique_gene_without_reported_identity":
            identity += " · kun gen, kontroller manuelt"
    elif item.database == "OncoKB":
        identity = raw.get("matched_change", "")
    if not identity:
        identity = "Ingen treff" if item.status == "not_found" else "Ingen separat variantverdi registrert"
    if raw.get("layout_warning"):
        prefix += "Sjekk nettsiden · "
    return prefix + identity


def attempt_text(item: DatabaseEvidence | None) -> str:
    if item is None:
        return "Ingen lagrede forsøk for denne varianten og kilden."
    raw = item.raw
    attempts = raw.get("query_attempts")
    if item.database == "MTBP" and "clicked_queries" in raw:
        attempts = raw["clicked_queries"]
    lines = []
    timings = raw.get("query_timings") or []
    if isinstance(attempts, list):
        for index, query in enumerate(attempts):
            if not isinstance(query, str):
                continue
            suffix = ""
            if query in (raw.get("cache_hits") or []):
                suffix = " · gjenbrukt resultat"
            elif isinstance(timings, list) and index < len(timings) and isinstance(timings[index], dict):
                detail = timings[index]
                suffix = " · ikke sendt" if detail.get("submitted") is False else ""
            lines.append(f"{index + 1}. {query}{suffix}")
    if not lines:
        lines.append("Ingen registrerte søkestrenger.")
    if item.database == "MTBP" and raw.get("cancer_type"):
        lines.append(f"Krefttype · {raw['cancer_type']}")
    if item.database == "COSMIC" and raw.get("resolved_cosmic_id"):
        lines.append(f"Ny ID · {raw['resolved_cosmic_id']}")
    if item.accession:
        caption = "Referanse" if item.database in {"ClinVar", "COSMIC"} else "Søkegrunnlag"
        lines.append(f"{caption} · {item.accession}")
    verification = raw.get("identity_verification")
    if isinstance(verification, dict) and verification.get("reason"):
        lines.append(str(verification["reason"]))
    for record in raw.get("rejected_records") or []:
        if isinstance(record, dict):
            lines.append(f"Avvist · {record.get('query', '')}\n{record.get('reason', '')}")
    if item.url and item.database in {"ClinVar", "OncoKB"}:
        lines.append(f"Side · {item.url}")
    if raw.get("capture_area"):
        for i, keys in enumerate(raw.get("capture_areas") or [raw["capture_area"]], 1):
            lines.append(f"Utsnitt {i} · {keys}")
    lines.extend(["", item.status, item.summary])
    return "\n".join(lines).strip()


def label(text: str, role: str = "HelperText") -> QLabel:
    value = QLabel(text)
    value.setObjectName(role)
    value.setTextFormat(Qt.TextFormat.PlainText)
    value.setWordWrap(True)
    return value


class SectionCanvas(QWidget):
    picked = pyqtSignal(str)

    def __init__(self, image: QPixmap, layout: dict):
        super().__init__()
        self.image = image
        self.boxes = layout["boxes"]
        self.scale = min(1., 760 / layout["width"])
        self.setFixedSize(round(layout["width"] * self.scale), round(layout["height"] * self.scale))
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.hover = ""
        self.keys = []
        self.clip = None

    def box(self, area):
        return QRectF(*(area[name] * self.scale for name in ("x", "y", "width", "height")))

    def target(self, point):
        candidates = [key for key, box in self.boxes.items() if self.box(box).contains(point)]
        return min(candidates, key=lambda key: self.boxes[key]["width"] * self.boxes[key]["height"],
                   default="")

    def mouseMoveEvent(self, event):
        self.hover = self.target(event.position())
        self.update()

    def leaveEvent(self, event):
        self.hover = ""
        self.update()

    def mousePressEvent(self, event):
        key = self.target(event.position())
        if key and event.button() == Qt.MouseButton.LeftButton:
            self.picked.emit(key)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.drawPixmap(self.rect(), self.image)
        if self.clip:
            painter.setPen(QPen(QColor(Palette.green), 3))
            painter.setBrush(QColor(24, 121, 78, 28))
            painter.drawRect(self.box(self.clip))
        for key in self.keys + [self.hover]:
            if key:
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(QColor(Palette.blue if key == self.hover else Palette.green), 2))
                painter.drawRect(self.box(self.boxes[key]))
        painter.end()


class AreaPicker(QDialog):
    def __init__(self, image: QPixmap, layout: dict, parent=None, *, capacity=MAX_AREAS):
        super().__init__(parent)
        self.setWindowTitle("Velg bildeutsnitt på eksempelsiden")
        self.resize(840, 620)
        self.page_layout = layout
        self.capacity = capacity
        self.completed = []
        outer = QVBoxLayout(self)
        outer.addWidget(label("Klikk på én boks eller velg øverste og nederste boks. "
                              "Alt innenfor den grønne rammen blir med. Klikk igjen for å starte på nytt."))
        self.canvas = SectionCanvas(image, layout)
        self.canvas.picked.connect(self.pick)
        scroll = QScrollArea()
        scroll.setWidget(self.canvas)
        scroll.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        outer.addWidget(scroll, 1)
        choices = QHBoxLayout()
        self.start, self.end = QComboBox(), QComboBox()
        for combo, hint in [(self.start, "Velg første boks"), (self.end, "Bare én boks")]:
            combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            combo.addItem(hint, "")
            combo.setAccessibleName(hint)
            for key in sorted(layout["boxes"], key=lambda k: layout["boxes"][k]["y"]):
                combo.addItem(key.lstrip("#").replace(".", " · "), key)
            choices.addWidget(combo, 1)
            combo.currentIndexChanged.connect(self.refresh)
        outer.addLayout(choices)
        actions = QHBoxLayout()
        self.info = label("")
        actions.addWidget(self.info, 1)
        cancel = QPushButton("Avbryt")
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        self.next_button = QPushButton("+ Neste bilde")
        self.next_button.setToolTip("Behold utsnittet og velg et nytt fra samme side.")
        self.next_button.clicked.connect(self.next_image)
        actions.addWidget(self.next_button)
        self.apply_button = QPushButton("Bruk utsnitt")
        self.apply_button.setObjectName("PrimaryButton")
        self.apply_button.clicked.connect(self.accept)
        actions.addWidget(self.apply_button)
        outer.addLayout(actions)
        self.refresh()

    @property
    def keys(self):
        return [c.currentData() for c in (self.start, self.end) if c.currentData()]

    def restore(self, keys):
        self.end.setCurrentIndex(0)
        self.start.setCurrentIndex(0)
        if any(key not in self.canvas.boxes for key in keys):
            self.info.setText("En valgt boks mangler. Velg utsnitt på nytt.")
            return
        for combo, key in zip((self.start, self.end), keys):
            combo.setCurrentIndex(combo.findData(key))

    def next_image(self):
        self.completed.append(self.keys)
        self.restore([])
        self.refresh()

    def pick(self, key):
        if self.start.currentIndex() and not self.end.currentIndex() and self.start.currentData() != key:
            self.end.setCurrentIndex(self.end.findData(key))
        else:
            self.end.setCurrentIndex(0)
            self.start.setCurrentIndex(self.start.findData(key))

    def refresh(self):
        self.canvas.keys = self.keys
        self.canvas.clip = None
        text = "Velg en boks i bildet."
        if self.start.currentData() and len(set(self.keys)) == len(self.keys):
            try:
                clip = area_clip(self.page_layout, self.keys)
                self.canvas.clip = clip
                text = f"Utsnitt på eksempelsiden · {round(clip['width'])} × {round(clip['height'])}"
            except ValueError as exc:
                text = str(exc)
        if self.completed:
            text = f"{len(self.completed)} valgt · {text}"
        self.info.setText(text)
        self.next_button.setVisible(len(self.completed) + 1 < self.capacity)
        self.next_button.setEnabled(bool(self.canvas.clip))
        self.apply_button.setEnabled(bool(self.canvas.clip or (self.completed and not self.keys)))
        self.canvas.update()


class PreviewThread(QThread):
    def __init__(self, profile: Path, database: str, parent):
        super().__init__(parent)
        self.profile = profile
        self.database = database
        self.error = ""
        self.result = None

    def run(self):
        try:
            self.result = preview_sections(self.profile, self.database, self.isInterruptionRequested)
        except Exception as exc:
            self.error = str(exc)


class SearchPlanDialog(QDialog):
    def __init__(self, settings: AppSettings, variants: list[VariantRecord],
                 evidence: dict[str, list[DatabaseEvidence]], parent=None, *,
                 excluded: set[str] | None = None, selected: set[str] | None = None):
        super().__init__(parent)
        self.setWindowTitle("Søk og skjermbilder")
        self.resize(850, 570)
        self.settings = settings
        self.evidence = evidence
        self.excluded = excluded or set()
        self.selected = selected
        self.preferences = dict(settings.search_preferences)
        self.areas = deepcopy(settings.capture_areas)
        self.signatures = dict(settings.capture_signatures)
        self.worker = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 16)
        outer.setSpacing(10)
        header = QGridLayout()
        self.database = QComboBox()
        self.database.addItems(PREFERENCES)
        self.variant = QComboBox()
        self.variant.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        for item in [*variants, *examples()]:
            self.variant.addItem(f"{item.sample}   ·   {item.display_name}   {item.hgvsp}", item)
        self.choice = QComboBox()
        self.choice.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.scope = label("", "FieldLabel")
        for col, (title, combo) in enumerate([("Kilde", self.database), ("Variant", self.variant)]):
            header.addWidget(label(title, "FieldLabel"), 0, col)
            combo.setAccessibleName(title)
            header.addWidget(combo, 1, col)
        header.addWidget(self.scope, 2, 0)
        header.addWidget(self.choice, 2, 1)
        self.choice.setAccessibleName("Første søk")
        header.setColumnStretch(1, 1)
        outer.addLayout(header)
        self.source_info = label("")
        outer.addWidget(self.source_info)
        identity = QHBoxLayout()
        self.requested, self.observed = label(""), label("")
        for field in (self.requested, self.observed):
            field.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            field.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            identity.addWidget(field, 1)
        outer.addLayout(identity)
        compare = QHBoxLayout()
        self.plan, self.history = QPlainTextEdit(), QPlainTextEdit()
        for title, text in [("Planlagt rekkefølge", self.plan), ("Siste registrerte oppslag", self.history)]:
            column = QVBoxLayout()
            column.addWidget(label(title, "SectionTitle"))
            text.setReadOnly(True)
            text.setAccessibleName(title)
            text.setMinimumHeight(105)
            column.addWidget(text, 1)
            compare.addLayout(column, 1)
        outer.addLayout(compare, 1)
        self.note = label("")
        outer.addWidget(self.note)
        frame = QFrame()
        frame.setObjectName("ToolbarCard")
        capture = QHBoxLayout(frame)
        self.capture_info = label("")
        capture.addWidget(self.capture_info, 1)
        self.pick_button = QPushButton("Velg utsnitt i Edge…")
        self.pick_button.clicked.connect(self.start_preview)
        self.reset_area = QPushButton("Standardutsnitt")
        self.reset_area.clicked.connect(self.clear_area)
        self.slot_choice = QComboBox()
        self.slot_choice.setAccessibleName("Velg bilde å endre eller legg til et nytt")
        self.slot_choice.currentIndexChanged.connect(self.show_slot)
        self.remove_area = QPushButton("Fjern")
        self.remove_area.clicked.connect(self.remove_slot)
        capture.addWidget(self.slot_choice)
        capture.addWidget(self.remove_area)
        capture.addWidget(self.reset_area)
        capture.addWidget(self.pick_button)
        outer.addWidget(frame)
        outer.addWidget(label("Første søk gjelder valgt kilde og variantgruppe. Bildeutsnitt gjelder hele kilden. "
                              "Lagrede resultater beholdes. Nye valg brukes ved neste uferdige oppslag."))
        actions = QHBoxLayout()
        self.reset_button = QPushButton("Tilbakestill kilden")
        self.reset_button.clicked.connect(self.reset_source)
        actions.addWidget(self.reset_button)
        self.import_btn = QPushButton("Importer oppsett…")
        self.export_btn = QPushButton("Eksporter oppsett…")
        self.import_btn.clicked.connect(self.import_profile)
        self.export_btn.clicked.connect(self.export_profile)
        actions.addWidget(self.import_btn)
        actions.addWidget(self.export_btn)
        actions.addStretch()
        cancel = QPushButton("Lukk")
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        self.save_button = QPushButton("Lagre valg")
        self.save_button.setObjectName("PrimaryButton")
        self.save_button.clicked.connect(self.save)
        actions.addWidget(self.save_button)
        outer.addLayout(actions)
        self.database.currentIndexChanged.connect(self.reload)
        self.variant.currentIndexChanged.connect(self.reload)
        self.choice.currentIndexChanged.connect(self.change_choice)
        self.reload()

    def export_profile(self):
        path, _ = QFileDialog.getSaveFileName(self, "Eksporter søk og utsnitt", "VPM-oppsett.json",
                                               "VPM-oppsett (*.json)")
        if not path:
            return
        try:
            data = encode_profile(self.preferences, self.areas, self.signatures)
            Path(path).write_text(data, encoding="utf-8")
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Kunne ikke eksportere", str(exc))

    def import_profile(self):
        path, _ = QFileDialog.getOpenFileName(self, "Importer søk og utsnitt", "", "VPM-oppsett (*.json)")
        if not path:
            return
        try:
            with Path(path).open(encoding="utf-8-sig") as stream:
                preferences, areas, signatures = decode_profile(stream.read(32769))
        except (ValueError, OSError, RecursionError) as exc:
            QMessageBox.warning(self, "Kunne ikke importere", str(exc))
            return
        lines = []
        for db, options in PREFERENCES.items():
            modes = [options.get(preferences.get(db + suffix), "auto") for suffix in ("", ":dup")]
            pictures = len(areas_for(areas, db)) or "standard"
            lines.append(f"{db} · {' / '.join(modes)} · bilder {pictures}")
        answer = QMessageBox.question(
            self, "Erstatt søk og utsnitt for alle kilder?",
            "Bruk bare oppsett fra en kjent avsender. Øvrige / DUP og bilder per kilde\n\n"
            + "\n".join(lines) + "\n\nKontroller valgene før du trykker Lagre valg.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes:
            self.preferences, self.areas, self.signatures = preferences, areas, signatures
            self.reload()

    def reload(self):
        db = self.database.currentText()
        variant = self.variant.currentData()
        self.key = preference_key(db, variant)
        self.scope.setText("Første søk · DUP" if self.key.endswith(":dup") else "Første søk · øvrige")
        with QSignalBlocker(self.choice):
            self.choice.clear()
            self.choice.addItem("Automatisk rekkefølge", "")
            for key, name in PREFERENCES[db].items():
                self.choice.addItem(name, key)
            self.choice.setCurrentIndex(self.choice.findData(self.preferences.get(self.key, "")))
        self.source_info.setText(SOURCE_INFO[db] + (
            f" Krefttype · {self.settings.mtbp_cancer_type}" if db == "MTBP" else ""))
        self.pick_button.setVisible(db in EXAMPLES)
        self.reset_area.setVisible(db in self.areas)
        self.pick_button.setToolTip("Henter en fast eksempelside i VPMs Edge-profil. Sjekk innlogging først.")
        groups = areas_for(self.areas, db)
        self.slot_choice.setVisible(bool(groups))
        self.remove_area.setVisible(bool(groups))
        with QSignalBlocker(self.slot_choice):
            self.slot_choice.clear()
            for i in range(len(groups)):
                self.slot_choice.addItem(f"Bilde {i + 1} av {len(groups)}")
            if len(groups) < MAX_AREAS:
                self.slot_choice.addItem("+ Nytt bilde")
        self.show_slot()
        self.refresh()

    def show_slot(self):
        db = self.database.currentText()
        groups = areas_for(self.areas, db)
        i = self.slot_choice.currentIndex()
        self.remove_area.setEnabled(0 <= i < len(groups))
        if not groups:
            self.capture_info.setText(CAPTURE_INFO[db])
        elif i < len(groups):
            self.capture_info.setText(" → ".join(groups[i]))
        else:
            self.capture_info.setText(f"Velg neste utsnitt. Maks {MAX_AREAS} bilder.")

    def update_areas(self, groups, layout=None, changed=()):
        db = self.database.currentText()
        slots = area_slots(db)
        old = {tuple(self.areas[key]): self.signatures[key] for key in slots if key in self.signatures}
        for key in slots:
            self.areas.pop(key, None)
            self.signatures.pop(key, None)
        for key, group in zip(slots, groups):
            self.areas[key] = group
            if layout and group in changed:
                self.signatures[key] = structure_signature(layout, group)
            elif tuple(group) in old:
                self.signatures[key] = old[tuple(group)]
        self.reload()

    def remove_slot(self):
        groups = areas_for(self.areas, self.database.currentText())
        groups.pop(self.slot_choice.currentIndex())
        self.update_areas(groups)

    def apply_area(self, keys, additional=(), layout=None):
        groups = areas_for(self.areas, self.database.currentText())
        i = self.slot_choice.currentIndex()
        groups[i:i + 1] = [keys]
        groups.extend(additional)
        self.update_areas(groups, layout, [keys, *additional])
        self.slot_choice.setCurrentIndex(len(groups) - 1 if additional else i)

    def change_choice(self):
        choice = self.choice.currentData()
        if choice:
            self.preferences[self.key] = choice
        else:
            self.preferences.pop(self.key, None)
        self.refresh()

    def refresh(self):
        db, variant = self.database.currentText(), self.variant.currentData()
        service = BrowserReviewService(search_preferences=self.preferences)
        key = service.variant_key(variant)
        planned = service.query_plan(db, variant)
        self.plan.setPlainText("\n".join(f"{i}. {q}" for i, q in enumerate(planned, 1))
                               or "Ingen tilgjengelige søkeverdier.")
        item = next((e for e in self.evidence.get(key, []) if e.database == db), None)
        self.history.setPlainText(attempt_text(item))
        locus = variant.genomic_location or ""
        if locus and variant.ref_allele and variant.alt_allele:
            locus += f" {variant.ref_allele}>{variant.alt_allele}"
        values = [variant.symbol, variant.hgvsc, variant.hgvsp, locus]
        if db == "COSMIC":
            values.append(variant.cosmic_id)
        self.requested.setText("Fra TSV · " + " · ".join(filter(None, values)))
        observed = observed_identity(item)
        self.observed.setText("Fra kilden · " + observed)
        warning = observed.startswith(("Avvik", "Avvist", "Sjekk nettsiden"))
        self.observed.setStyleSheet(f"color: {Palette.red if warning else Palette.ink}; font-weight: 600;")
        if key in self.excluded:
            note = "Utelatt fra søk i denne analysen. Planen vises kun som eksempel."
        elif self.selected is not None and db not in self.selected:
            note = "Kilden er ikke valgt for søk."
        else:
            note = "Alternativer prøves ved behov. Mangler et felt, brukes neste mulighet."
        if self.key.endswith(":dup"):
            note += " DUP kan vises som innsetting (ins) i genomisk søk."
        if db == "Franklin":
            note += " Egne bilder erstatter alle automatiske bilder, også Assessment Tools."
        elif db == "COSMIC":
            note += " Egne bilder erstatter standardbildene. Samples filtreres fortsatt på lymphoid."
        self.note.setText(note)
        self.save_button.setEnabled(self.preferences != self.settings.search_preferences
                                    or self.areas != self.settings.capture_areas
                                    or self.signatures != self.settings.capture_signatures)

    def reset_source(self):
        db = self.database.currentText()
        for key in (db, db + ":dup"):
            self.preferences.pop(key, None)
        self.update_areas([])

    def clear_area(self):
        self.update_areas([])

    def start_preview(self):
        if self.worker:
            self.worker.requestInterruption()
            self.capture_info.setText("Avbryter …")
            return
        db = self.database.currentText()
        profile = self.settings.browser_profile_root_path / db.lower()
        self.worker = PreviewThread(profile, db, self)
        self.worker.finished.connect(self.show_preview)
        self.capture_info.setText("Henter eksempel. Fullfør eventuell nettleserkontroll i Edge.")
        self.pick_button.setText("Avbryt henting")
        for control in (self.database, self.variant, self.choice, self.reset_button,
                        self.reset_area, self.slot_choice, self.remove_area, self.save_button, self.import_btn, self.export_btn):
            control.setEnabled(False)
        self.worker.start()

    def show_preview(self):
        worker, self.worker = self.worker, None
        worker.deleteLater()
        self.pick_button.setText("Velg utsnitt i Edge…")
        for control in (self.database, self.variant, self.choice, self.reset_button, self.reset_area, self.slot_choice,
                        self.import_btn, self.export_btn):
            control.setEnabled(True)
        self.show_slot()
        self.refresh()
        if worker.error == "Avbrutt":
            return
        image = QPixmap()
        if not worker.result or not image.loadFromData(worker.result[0]):
            QMessageBox.warning(self, "Eksempelsiden kunne ikke åpnes", worker.error or "Tomt bilde.")
            return
        groups = areas_for(self.areas, worker.database)
        index = self.slot_choice.currentIndex()
        capacity = MAX_AREAS - len(groups) + int(index < len(groups))
        picker = AreaPicker(image, worker.result[1], self, capacity=capacity)
        if index < len(groups):
            picker.restore(groups[index])
        if picker.exec():
            chosen = [*picker.completed, *([picker.keys] if picker.keys else [])]
            self.apply_area(chosen[0], chosen[1:], worker.result[1])
        picker.deleteLater()

    def reject(self):
        if self.worker is not None:
            self.worker.requestInterruption()
            self.capture_info.setText("Avbryter …")
            return
        super().reject()

    def save(self):
        candidate = replace(self.settings, search_preferences=self.preferences, capture_areas=self.areas,
                            capture_signatures=self.signatures)
        try:
            candidate.save()
        except (OSError, ValueError, CredentialStoreError) as exc:
            QMessageBox.warning(self, "Kunne ikke lagre valgene", str(exc))
            return
        self.settings = candidate
        self.accept()
