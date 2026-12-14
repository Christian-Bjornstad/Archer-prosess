from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtWidgets import (QDialog, QHeaderView, QHBoxLayout, QLabel, QPushButton,
                             QTableWidget, QTableWidgetItem, QVBoxLayout)

from archer_processor.services.browser_review import BrowserReviewCancelled
from archer_processor.services.browser_sessions import BrowserSessionCheckService
from archer_processor.services.source_check import check_source


class CheckThread(QThread):
    result = pyqtSignal(int, tuple)
    access_checked = pyqtSignal(object)

    def __init__(self, sources, review, parent):
        super().__init__(parent)
        self.sources = sources
        self.review = review
        self.only = None

    def run(self):
        self.review.stop_requested = self.isInterruptionRequested
        access = BrowserSessionCheckService(self.review, settle_timeout_ms=5000)
        for index, db in enumerate(self.sources):
            if self.only is not None and index != self.only:
                continue
            if self.isInterruptionRequested():
                break
            self.result.emit(index, ("Tester …", "–", "–"))
            access.on_verification = lambda status, i=index: self.result.emit(i, ("Bekreft i Edge", "–", "–"))
            if db == "ClinVar":
                self.review.clinvar_interactive = True
            try:
                row = check_source(self.review, access, db, on_access=self.access_checked.emit)
            except BrowserReviewCancelled:
                break
            except Exception:
                row = ("Sjekk Edge", "Ikke fullført", "–")
            finally:
                if db == "ClinVar":
                    self.review.clinvar_interactive = False
            self.result.emit(index, row)


class SourceCheckDialog(QDialog):
    def __init__(self, sources, review, parent):
        super().__init__(parent)
        self.setWindowTitle("Test alle kilder")
        self.resize(740, 345)
        layout = QVBoxLayout(self)
        note = QLabel("Faste eksempler i Edge. Oppslag kan bruke kvote. MTBP sjekkes kun for tilgang.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.table = QTableWidget(len(sources), 4)
        self.table.setTabKeyNavigation(False)
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setHorizontalHeaderLabels(["Kilde", "Tilgang", "Eksempeloppslag", "Skjermbilder"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().hide()
        layout.addWidget(self.table, 1)
        for i, name in enumerate(sources):
            self.table.setItem(i, 0, QTableWidgetItem(name))
        self.worker = CheckThread(sources, review, self)
        self.worker.result.connect(self.set_result)
        self.worker.finished.connect(self.done_testing)
        buttons = QHBoxLayout()
        self.retry_btn = QPushButton("Test valgt kilde")
        self.retry_btn.setEnabled(False)
        self.retry_btn.clicked.connect(lambda: self.start(only=self.table.currentRow()))
        self.table.currentCellChanged.connect(
            lambda row, *_: self.retry_btn.setEnabled(row >= 0 and self.start_btn.isEnabled()))
        buttons.addWidget(self.retry_btn)
        buttons.addStretch()
        self.close_btn = QPushButton("Lukk")
        self.close_btn.clicked.connect(self.reject)
        self.start_btn = QPushButton("Start test")
        self.start_btn.clicked.connect(self.start)
        buttons.addWidget(self.close_btn)
        buttons.addWidget(self.start_btn)
        layout.addLayout(buttons)

    def set_result(self, i, row):
        for col, value in enumerate(row, 1):
            self.table.setItem(i, col, QTableWidgetItem(value))

    def start(self, *, only=None):
        if self.worker.isRunning() or (only is not None and only < 0):
            return
        self.worker.only = only
        self.retry_btn.setEnabled(False)
        self.start_btn.setEnabled(False)
        self.close_btn.setText("Stopp")
        for i in range(self.table.rowCount()):
            if only is None or only == i:
                self.set_result(i, ("Venter", "–", "–"))
        self.worker.start()

    def done_testing(self):
        self.start_btn.setEnabled(True)
        self.retry_btn.setEnabled(self.table.currentRow() >= 0)
        self.close_btn.setText("Lukk")
        for i in range(self.table.rowCount()):
            if self.table.item(i, 1) and self.table.item(i, 1).text() in {"Venter", "Tester …"}:
                self.set_result(i, ("Avbrutt", "–", "–"))

    def reject(self):
        if self.worker.isRunning():
            self.worker.requestInterruption()
            self.close_btn.setText("Stopper …")
            return
        super().reject()
