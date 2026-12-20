"""Local previews and opt-in, per-source browser preferences."""
from __future__ import annotations

from copy import deepcopy
import re
from dataclasses import replace
from pathlib import Path

from PyQt6.QtCore import QSize, QRectF, QSignalBlocker, QThread, Qt, pyqtSignal
from PyQt6.QtGui import QIcon, QColor, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QMessageBox,
    QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from archer_processor.core.models import DatabaseEvidence, VariantRecord
from archer_processor.gui.theme import Palette
from archer_processor.services.browser_review import BrowserReviewService
from archer_processor.services.capture_areas import (
    EXAMPLES, MAX_AREAS, area_clip, area_slots, areas_for, preview_sections, structure_signature,
)
from archer_processor.services.profile_store import save_profile
from archer_processor.services.survey import SURVEY_LABELS, try_survey
from archer_processor.services.edge_actions import ACTION_NAMES, example_session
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
        return "Ingen tidligere søk."
    raw = item.raw
    attempts = raw.get("query_attempts")
    if item.database == "MTBP" and "clicked_queries" in raw:
        attempts = raw["clicked_queries"]
    lines = ["Gjenbrukt fra samme kjøring"] if raw.get("reused") else []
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
    status = {"found": "Treff", "not_found": "Ingen treff", "partial_capture": "Ufullstendig bilde",
              "identity_mismatch": "Variantavvik", "layout_changed": "Sjekk nettsiden",
              "login_required": "Logg inn", "manual_review": "Manuell vurdering",
              "verification_required": "Bekreftelse kreves", "deferred": "Utsatt",
              "timeout": "Tidsavbrudd", "error": "Feil"}.get(item.status, item.status)
    lines.extend(["", status, item.summary])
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


class ScreenDialog(QDialog):
    """Leave room for the title bar and taskbar on small or scaled displays."""

    def showEvent(self, event):
        super().showEvent(event)
        screen = self.parentWidget().screen() if self.parentWidget() else self.screen()
        if screen is None:
            return
        bounds = screen.availableGeometry().adjusted(8, 8, -8, -8)
        frame = self.frameGeometry()
        self.resize(min(self.width(), bounds.width() - max(0, frame.width() - self.width())),
                    min(self.height(), bounds.height() - max(40, frame.height() - self.height())))
        frame = self.frameGeometry()
        self.move(max(bounds.left(), min(frame.left(), bounds.right() - frame.width() + 1)),
                  max(bounds.top(), min(frame.top(), bounds.bottom() - frame.height() + 1)))


class AreaPicker(ScreenDialog):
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


class ImageReview(ScreenDialog):
    """Display one full resolution example at a time, with numbered thumbnails."""

    def __init__(self, database, images, parent):
        super().__init__(parent)
        self.setWindowTitle(f"{database} · Testbilder")
        self.resize(930, 680)
        layout = QVBoxLayout(self)
        strip = QHBoxLayout()
        layout.addLayout(strip)
        self.images = images
        self.buttons = []
        for i, data in enumerate(images):
            image = QPixmap()
            if not image.loadFromData(data, "PNG"):
                raise ValueError("Testbildet kunne ikke vises.")
            button = QPushButton(f"{i + 1}")
            button.setAccessibleName(f"Bilde {i + 1}")
            button.setCheckable(True)
            button.setIconSize(QSize(100, 58))
            button.setIcon(QIcon(image.scaled(button.iconSize(), Qt.AspectRatioMode.KeepAspectRatio,
                                              Qt.TransformationMode.SmoothTransformation)))
            button.clicked.connect(lambda _, n=i: self.select(n))
            self.buttons.append(button)
            strip.addWidget(button)
        strip.addStretch()
        self.scroll = QScrollArea()
        self.scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image = QLabel()
        self.scroll.setWidget(self.image)
        layout.addWidget(self.scroll, 1)
        row = QHBoxLayout()
        self.info = QLabel()
        row.addWidget(self.info, 1)
        self.zoom = QCheckBox("100 %")
        self.zoom.toggled.connect(self.render_image)
        row.addWidget(self.zoom)
        edit = QPushButton("Endre i Edge…")
        edit.clicked.connect(self.accept)
        row.addWidget(edit)
        close = QPushButton("Tilbake")
        close.clicked.connect(self.reject)
        close.setDefault(True)
        row.addWidget(close)
        layout.addLayout(row)
        self.select(0)

    def select(self, index):
        self.index = index
        for n, button in enumerate(self.buttons):
            button.setChecked(n == index)
        self.full = QPixmap()
        self.full.loadFromData(self.images[index], "PNG")
        self.info.setText(f"Bilde {index+1} av {len(self.images)} · {self.full.width()} × {self.full.height()}")
        self.render_image()
        self.scroll.verticalScrollBar().setValue(0)
        self.scroll.horizontalScrollBar().setValue(0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "full"):
            self.render_image()

    def render_image(self):
        image = self.full
        width = max(1, self.scroll.width() - 25)
        if not self.zoom.isChecked() and image.width() > width:
            image = image.scaledToWidth(width, Qt.TransformationMode.SmoothTransformation)
        self.image.setPixmap(image)
        self.image.resize(image.size())


class PreviewThread(QThread):
    verification = pyqtSignal(bool)

    def __init__(self, profile: Path, database: str, parent, mode="preview"):
        super().__init__(parent)
        self.mode = mode
        self.areas = deepcopy(parent.areas)
        self.signatures = dict(parent.signatures)
        self.options = deepcopy(parent.actions.get(database, {}))
        self.index = parent.slot_choice.currentIndex()
        self.profile = profile
        self.database = database
        self.error = ""
        self.result = None
        self.images = []
        self.cancelled = False

    def run(self):
        try:
            if self.mode == "survey":
                try_survey(self.options["survey"], self.isInterruptionRequested)
            elif self.mode == "preview":
                self.result = preview_sections(self.profile, self.database, self.isInterruptionRequested,
                                               reject=self.options.get("reject", False), survey=self.options.get("survey"),
                                               on_check=self.verification.emit)
            else:
                self.result = example_session(self.profile, self.database, self.areas, self.signatures,
                                              self.options, self.index, self.isInterruptionRequested,
                                              test=self.mode == "test", on_check=self.verification.emit,
                                              on_preview=lambda i, data: self.images.append(data))
        except Exception as exc:
            self.error = str(exc)


class SearchPlanDialog(ScreenDialog):
    def __init__(self, settings: AppSettings, variants: list[VariantRecord],
                 evidence: dict[str, list[DatabaseEvidence]], parent=None, *,
                 excluded: set[str] | None = None, selected: set[str] | None = None):
        super().__init__(parent)
        self.setWindowTitle("Søk og skjermbilder")
        self.resize(890, 586)
        self.settings = settings
        self.tested = {}
        self.images = []
        self.image_key = None
        self.evidence = evidence
        self.excluded = excluded or set()
        self.selected = selected
        self.preferences = dict(settings.search_preferences)
        self.areas = deepcopy(settings.capture_areas)
        self.signatures = dict(settings.capture_signatures)
        self.actions = deepcopy(settings.edge_actions)
        self.worker = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 16)
        outer.setSpacing(7)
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
        order = QHBoxLayout()
        self.next_choice = QComboBox()
        self.next_choice.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.choice.setAccessibleName("Første søk")
        self.next_choice.setAccessibleName("Andre søk")
        order.addWidget(self.choice, 1)
        self.then_label = label("Deretter")
        order.addWidget(self.then_label)
        order.addWidget(self.next_choice, 1)
        header.addLayout(order, 2, 1)
        header.setColumnStretch(1, 1)
        outer.addLayout(header)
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
            text.setMinimumHeight(72)
            column.addWidget(text, 1)
            compare.addLayout(column, 1)
        outer.addLayout(compare, 1)
        self.note = label("")
        outer.addWidget(self.note)
        frame = QFrame()
        frame.setObjectName("ToolbarCard")
        box = QVBoxLayout(frame)
        box.setSpacing(4)
        box.setContentsMargins(10, 5, 10, 7)
        capture = QHBoxLayout()
        box.addLayout(capture)
        self.capture_info = label("")
        capture.addWidget(self.capture_info, 1)
        self.pick_button = QPushButton("Rediger i Edge…")
        self.pick_button.clicked.connect(lambda: self.start_preview("record"))
        self.preview_button = QPushButton("Fra sidebilde…")
        self.preview_button.clicked.connect(lambda: self.start_preview("preview"))
        self.test_button = QPushButton("Test oppsett")
        self.test_button.clicked.connect(lambda: self.start_preview("test"))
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
        capture.addWidget(self.preview_button)
        capture.addWidget(self.pick_button)
        controls = QHBoxLayout()
        box.addLayout(controls)
        self.reject_box = QCheckBox("Avvis valgfrie informasjonskapsler")
        self.reject_box.setToolTip("Ekstra kontroll av banneret på denne kilden. Standardhåndtering beholdes.")
        self.reject_box.toggled.connect(self.toggle_cookie)
        self.steps_info = label("")
        self.steps_info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.clear_steps = QPushButton("Fjern trinn")
        self.clear_steps.clicked.connect(self.remove_steps)
        controls.addWidget(self.reject_box)
        controls.addWidget(self.steps_info, 1)
        self.steps_btn = QPushButton("Trinn…")
        self.steps_btn.clicked.connect(self.edit_steps)
        controls.addWidget(self.steps_btn)
        controls.addWidget(self.clear_steps)
        self.review_btn = QPushButton("Vis testbilder…")
        self.review_btn.clicked.connect(self.review_images)
        controls.addWidget(self.review_btn)
        controls.addWidget(self.test_button)
        self.survey_row = QWidget()
        survey_layout = QHBoxLayout(self.survey_row)
        survey_layout.setContentsMargins(0, 0, 0, 0)
        survey_layout.addWidget(QLabel("Spørreundersøkelse"))
        self.survey_choice = QComboBox()
        self.survey_choice.setAccessibleName("Knapp ved spørreundersøkelse")
        self.survey_choice.addItem("Av", "")
        for name in SURVEY_LABELS:
            self.survey_choice.addItem(name, name)
        self.survey_choice.setToolTip("Klikk bare denne knappen hvis en spørreundersøkelse vises.")
        self.survey_choice.currentIndexChanged.connect(self.change_survey)
        survey_layout.addWidget(self.survey_choice)
        self.survey_demo = QPushButton("Prøv på øvelsesside")
        self.survey_demo.setToolTip("Prøv knappen på en lokal øvelsesside uten pasientdata.")
        self.survey_demo.clicked.connect(lambda: self.start_preview("survey"))
        survey_layout.addWidget(self.survey_demo)
        self.survey_status = QLabel()
        survey_layout.addWidget(self.survey_status, 1)
        box.addWidget(self.survey_row)
        outer.addWidget(frame)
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
        actions.addWidget(QLabel(f"Felles · v{settings.setup_revision}" if settings.setup_folder else "Personlig"))
        cancel = QPushButton("Lukk")
        cancel.clicked.connect(self.reject)
        actions.addWidget(cancel)
        self.save_button = QPushButton("Lagre for alle" if settings.setup_folder else "Lagre valg")
        self.save_button.setObjectName("PrimaryButton")
        self.save_button.setDefault(True)
        self.save_button.setToolTip("Gjelder neste uferdige oppslag. Fullførte resultater beholdes.")
        self.save_button.clicked.connect(self.save)
        actions.addWidget(self.save_button)
        outer.addLayout(actions)
        self.database.currentIndexChanged.connect(self.reload)
        self.variant.currentIndexChanged.connect(self.reload)
        self.choice.currentIndexChanged.connect(self.change_choice)
        self.next_choice.currentIndexChanged.connect(self.change_second)
        self.reload()

    def export_profile(self):
        path, _ = QFileDialog.getSaveFileName(self, "Eksporter søk og utsnitt", "VPM-oppsett.json",
                                               "VPM-oppsett (*.json)")
        if not path:
            return
        try:
            if Path(path).resolve() == AppSettings.config_path().resolve():
                raise ValueError("Velg et annet filnavn enn innstillingsfilen.")
            data = encode_profile(self.preferences, self.areas, self.signatures, self.actions)
            Path(path).write_text(data, encoding="utf-8")
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "Kunne ikke eksportere", str(exc))

    def import_profile(self):
        path, _ = QFileDialog.getOpenFileName(self, "Importer søk og utsnitt", "", "VPM-oppsett (*.json)")
        if not path:
            return
        try:
            with Path(path).open(encoding="utf-8-sig") as stream:
                preferences, areas, signatures, *extra = decode_profile(stream.read(65537))
                actions = extra[0] if extra else {}
        except (ValueError, OSError, RecursionError) as exc:
            QMessageBox.warning(self, "Kunne ikke importere", str(exc))
            return
        lines = []
        for db, options in PREFERENCES.items():
            modes = []
            for suffix in ("", ":dup"):
                name = options.get(preferences.get(db + suffix), "auto")
                following = preferences.get(db + suffix + ":next")
                modes.append(name + (" → " + options[following] if following else ""))
            pictures = len(areas_for(areas, db)) or "standard"
            options_for_site = actions.get(db, {})
            n = sum(map(len, options_for_site.get("steps", {}).values()))
            cookies = " · avvis valgfrie" if options_for_site.get("reject") else ""
            if options_for_site.get("survey"):
                cookies += " · undersøkelse: " + options_for_site["survey"]
            lines.append(f"{db} · {' / '.join(modes)} · bilder {pictures} · {n} trinn{cookies}")
        answer = QMessageBox.question(
            self, "Erstatt søk og utsnitt for alle kilder?",
            "Bruk bare oppsett fra en kjent avsender. Øvrige / DUP og bilder per kilde\n\n"
            + "\n".join(lines) + "\n\nKontroller valgene før du trykker Lagre valg.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer == QMessageBox.StandardButton.Yes:
            self.preferences, self.areas, self.signatures = preferences, areas, signatures
            self.actions = actions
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
        self.database.setToolTip(SOURCE_INFO[db] + (
            f" Krefttype · {self.settings.mtbp_cancer_type}" if db == "MTBP" else ""))
        self.fill_second()
        for control in (self.pick_button, self.preview_button, self.reject_box):
            control.setVisible(db in EXAMPLES)
        self.survey_row.setVisible(db in EXAMPLES)
        with QSignalBlocker(self.survey_choice):
            self.survey_choice.setCurrentIndex(self.survey_choice.findData(self.actions.get(db, {}).get("survey", "")))
        self.survey_demo.setEnabled(bool(self.survey_choice.currentData()))
        self.survey_status.clear()
        with QSignalBlocker(self.reject_box):
            self.reject_box.setChecked(self.actions.get(db, {}).get("reject", False))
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

    def image_settings(self, db, original=False):
        source = self.settings if original else self
        areas = source.capture_areas if original else self.areas
        signatures = source.capture_signatures if original else self.signatures
        actions = source.edge_actions if original else self.actions
        return (db, [(areas[k][:], signatures.get(k)) for k in area_slots(db) if k in areas],
                deepcopy(actions.get(db, {})))

    def review_images(self):
        if not self.images or self.image_key != self.image_settings(self.database.currentText()):
            return
        try:
            review = ImageReview(self.database.currentText(), self.images, self)
        except ValueError as exc:
            QMessageBox.warning(self, "Testbilder", str(exc))
            return
        edit = review.exec()
        self.slot_choice.setCurrentIndex(review.index)
        review.deleteLater()
        if edit:
            self.start_preview("record")

    def show_slot(self):
        db = self.database.currentText()
        groups = areas_for(self.areas, db)
        i = self.slot_choice.currentIndex()
        if self.image_key != self.image_settings(db):
            self.images = []
        self.review_btn.setVisible(bool(self.images))
        self.remove_area.setEnabled(0 <= i < len(groups))
        options = self.actions.get(db, {})
        steps = options.get("steps", {}).get(str(i + 1), [])
        text = " → ".join(f"{ACTION_NAMES[op]} · {title}" for op, title in steps)
        self.steps_info.setToolTip(text)
        self.steps_info.setText(text if len(text) <= 50 else f"{len(steps)} trinn · {text[:34]}…")
        self.steps_btn.setVisible(0 <= i < len(groups))
        self.clear_steps.setVisible(bool(steps))
        self.test_button.setVisible(db == "ClinVar" or bool(groups or options.get("reject") or options.get("survey")))
        self.capture_info.setToolTip("")
        self.preview_button.setVisible(db in EXAMPLES and not options.get("steps"))
        self.preview_button.setToolTip("Velg bokser på et stillbilde fra Edge.")
        self.test_button.setToolTip("Prøver oppsettet på en fast eksempelside i Edge.")
        if not groups:
            self.capture_info.setText(CAPTURE_INFO[db])
        elif i < len(groups):
            self.capture_info.setText("Eget utsnitt")
            self.capture_info.setToolTip(" → ".join(groups[i]))
        else:
            self.capture_info.setText(f"Bilde {i + 1} av maks {MAX_AREAS}")

    def set_actions(self, reject, steps):
        db = self.database.currentText()
        survey = self.survey_choice.currentData() if db in EXAMPLES else ""
        if reject or steps or survey:
            self.actions[db] = {"reject": reject, "steps": steps}
            if survey:
                self.actions[db]["survey"] = survey
        else:
            self.actions.pop(db, None)

    def change_survey(self):
        self.survey_demo.setEnabled(bool(self.survey_choice.currentData()))
        self.survey_status.clear()
        self.toggle_cookie(self.reject_box.isChecked())

    def toggle_cookie(self, checked):
        options = self.actions.get(self.database.currentText(), {})
        self.set_actions(checked, options.get("steps", {}))
        self.show_slot()
        self.refresh()

    def edit_steps(self):
        from .step_editor import StepEditor

        db = self.database.currentText()
        index = self.slot_choice.currentIndex()
        number = str(index + 1)
        options = deepcopy(self.actions.get(db, {"reject": False, "steps": {}}))
        profile = self.settings.browser_profile_root_path / db.lower()

        def test(commands, i, stop):
            trial = deepcopy(options)
            trial["steps"][number] = commands
            return example_session(profile, db, self.areas, self.signatures, trial,
                                   index, stop, test=True, through=i + 1)

        editor = StepEditor(options["steps"].get(number, []), test, self)
        if editor.exec():
            if editor.commands():
                options["steps"][number] = editor.commands()
            else:
                options["steps"].pop(number, None)
            self.set_actions(options["reject"], options["steps"])
            self.show_slot()
            self.refresh()
        editor.deleteLater()

    def remove_steps(self):
        number = str(self.slot_choice.currentIndex() + 1)
        options = self.actions[self.database.currentText()]
        self.set_actions(options["reject"], {n: v for n, v in options["steps"].items() if n != number})
        self.show_slot()
        self.refresh()

    def update_areas(self, groups, layout=None, changed=(), removed=None):
        db = self.database.currentText()
        slots = area_slots(db)
        old = {tuple(self.areas[key]): self.signatures[key] for key in slots if key in self.signatures}
        options = self.actions.get(db, {})
        steps = {}
        for n, commands in options.get("steps", {}).items():
            i = int(n) - 1
            if i != removed:
                new_i = i - 1 if removed is not None and i > removed else i
                if new_i < len(groups):
                    steps[str(new_i + 1)] = commands
        self.set_actions(options.get("reject", False), steps)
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
        i = self.slot_choice.currentIndex()
        groups.pop(i)
        self.update_areas(groups, removed=i)

    def apply_area(self, keys, additional=(), layout=None):
        groups = areas_for(self.areas, self.database.currentText())
        i = self.slot_choice.currentIndex()
        groups[i:i + 1] = [keys]
        groups.extend(additional)
        self.update_areas(groups, layout, [keys, *additional])
        self.slot_choice.setCurrentIndex(len(groups) - 1 if additional else i)

    def fill_second(self):
        db = self.database.currentText()
        first = self.choice.currentData()
        visible = db in ("ClinVar", "Franklin")
        self.then_label.setVisible(visible)
        self.next_choice.setVisible(visible)
        self.next_choice.setEnabled(bool(first))
        with QSignalBlocker(self.next_choice):
            self.next_choice.clear()
            self.next_choice.addItem("Automatisk", "")
            for key, name in PREFERENCES[db].items():
                if key != first:
                    self.next_choice.addItem(name, key)
            self.next_choice.setCurrentIndex(self.next_choice.findData(self.preferences.get(self.key + ":next", "")))

    def change_second(self):
        key = self.key + ":next"
        if self.next_choice.currentData():
            self.preferences[key] = self.next_choice.currentData()
        else:
            self.preferences.pop(key, None)
        self.refresh()

    def change_choice(self):
        choice = self.choice.currentData()
        if choice:
            self.preferences[self.key] = choice
        else:
            self.preferences.pop(self.key, None)
        if not choice or choice == self.preferences.get(self.key + ":next"):
            self.preferences.pop(self.key + ":next", None)
        self.fill_second()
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
        self.observed.setText("Fra kilden · " + observed if item else "")
        warning = observed.startswith(("Avvik", "Avvist", "Sjekk nettsiden"))
        self.observed.setStyleSheet(f"color: {Palette.red if warning else Palette.ink}; font-weight: 600;")
        note = ""
        if key in self.excluded:
            note = "Utelatt fra søk."
        elif self.selected is not None and db not in self.selected:
            note = "Kilden er ikke valgt."
        if db == "Franklin" and db in self.areas:
            note += " Egne utsnitt erstatter også Assessment Tools."
        elif db == "COSMIC" and db in self.areas:
            note += " Samples er filtrert på lymphoid."
        self.note.setText(note.strip())
        self.note.setVisible(bool(note))
        self.save_button.setEnabled(self.actions != self.settings.edge_actions
                                    or self.preferences != self.settings.search_preferences
                                    or self.areas != self.settings.capture_areas
                                    or self.signatures != self.settings.capture_signatures)

    def reset_source(self):
        db = self.database.currentText()
        self.actions.pop(db, None)
        with QSignalBlocker(self.survey_choice):
            self.survey_choice.setCurrentIndex(0)
        for key in (db, db + ":dup", db + ":next", db + ":dup:next"):
            self.preferences.pop(key, None)
        self.update_areas([])

    def clear_area(self):
        self.update_areas([])

    def set_busy(self, busy):
        self.survey_row.setEnabled(not busy)
        for control in (self.database, self.variant, self.choice, self.next_choice, self.reset_button,
                        self.reset_area, self.slot_choice, self.remove_area, self.save_button,
                        self.import_btn, self.export_btn, self.reject_box, self.preview_button,
                        self.test_button, self.review_btn, self.clear_steps, self.steps_btn):
            control.setEnabled(not busy)
        self.pick_button.setText("Avbryt" if busy else "Rediger i Edge…")
        if not busy:
            self.fill_second()
            self.show_slot()
            self.refresh()

    def start_preview(self, mode="record"):
        if self.worker:
            self.worker.cancelled = True
            self.worker.requestInterruption()
            self.capture_info.setText("Avbryter …")
            return
        db = self.database.currentText()
        profile = self.settings.browser_profile_root_path / db.lower()
        if mode != "survey":
            self.images = []
            self.review_btn.hide()
        self.survey_status.clear()
        if mode == "test":
            self.tested.pop(db, None)
        self.worker = PreviewThread(profile, db, self, mode)
        self.worker.verification.connect(self.verification_changed)
        self.worker.finished.connect(self.show_preview)
        self.capture_info.setText("Tester i Edge …" if mode in ("test", "survey") else "Velg i Edge …")
        self.set_busy(True)
        self.worker.start()

    def verification_changed(self, waiting):
        if self.worker is not self.sender() or self.worker.cancelled:
            return
        self.capture_info.setText("Fullfør reCAPTCHA i Edge" if waiting else
                                  "Tester i Edge …" if self.worker.mode == "test" else "Velg i Edge …")

    def show_preview(self):
        worker, self.worker = self.worker, None
        worker.deleteLater()
        self.set_busy(False)
        if worker.error == "Avbrutt" or worker.cancelled:
            return
        if worker.error:
            failed = re.match(r"Bilde (\d+) ·", worker.error)
            if failed and 1 <= int(failed[1]) <= len(areas_for(self.areas, worker.database)):
                self.slot_choice.setCurrentIndex(int(failed[1]) - 1)
                self.capture_info.setText(f"Bilde {failed[1]} · Sjekk utsnitt")
            QMessageBox.warning(self, "Edge", worker.error)
            return
        if worker.mode == "survey":
            self.survey_status.setText(f"Øvelsesside · «{worker.options['survey']}» valgt")
            return
        if worker.mode == "test":
            count = worker.result
            if len(worker.images) == count:
                self.images = worker.images
                self.image_key = self.image_settings(worker.database)
                self.tested[worker.database] = self.image_key
                self.review_btn.setVisible(bool(self.images))
            self.capture_info.setText(f"Test OK · {count} av {count} bilder" if count else "Eksempelsiden åpnet")
            if self.images:
                self.review_images()
            return
        if worker.mode == "record":
            db = worker.database
            if isinstance(worker.result, dict) and worker.result.get("survey") in SURVEY_LABELS:
                self.survey_choice.setCurrentText(worker.result["survey"])
                self.survey_status.setText("Valgt i Edge")
                return
            steps = dict(self.actions.get(db, {}).get("steps", {}))
            for i, (keys, signature, commands, reject) in enumerate(worker.result, worker.index):
                number = str(i + 1)
                if commands:
                    steps[number] = commands
                else:
                    steps.pop(number, None)
                slot = area_slots(db)[i]
                self.areas[slot] = keys
                self.signatures[slot] = signature
            self.set_actions(reject, steps)
            self.reload()
            self.slot_choice.setCurrentIndex(worker.index + len(worker.result) - 1)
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
            self.worker.cancelled = True
            self.worker.requestInterruption()
            self.capture_info.setText("Avbryter …")
            return
        super().reject()

    def save(self):
        if self.settings.setup_folder:
            changes = []
            for db in EXAMPLES:
                current = self.image_settings(db)
                if current == self.image_settings(db, original=True):
                    continue
                if (current[1] or current[2]) and self.tested.get(db) != current:
                    self.database.setCurrentText(db)
                    QMessageBox.information(self, "Test oppsett", f"Test {db} før du deler endringene.")
                    return
                changes.append(f"{db} · {len(current[1])} egne bilder" if current[1] else f"{db} · standardbilder")
                if current[2].get("survey") != self.image_settings(db, original=True)[2].get("survey"):
                    changes[-1] += " · spørreundersøkelse: " + current[2].get("survey", "Av")
            if self.preferences != self.settings.search_preferences:
                changes.append("Endret søkerekkefølge")
            if changes and QMessageBox.question(self, "Lagre for alle", "\n".join(changes) +
                    "\n\nLagre som ny felles versjon?", defaultButton=QMessageBox.StandardButton.No
                    ) != QMessageBox.StandardButton.Yes:
                return
        candidate = replace(self.settings, search_preferences=self.preferences, capture_areas=self.areas,
                            capture_signatures=self.signatures, edge_actions=self.actions)
        try:
            candidate = save_profile(candidate)
        except (OSError, ValueError, CredentialStoreError) as exc:
            QMessageBox.warning(self, "Kunne ikke lagre valgene", str(exc))
            return
        self.settings = candidate
        self.accept()
