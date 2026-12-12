"""Edit bounded display steps for one screenshot."""
from PyQt6.QtCore import Qt, QThread
from PyQt6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout,
)

from archer_processor.services.edge_actions import ACTION_NAMES, BASE_ACTIONS, MAX_STEPS, valid_steps


class StepTest(QThread):
    def __init__(self, run, parent):
        super().__init__(parent)
        self.run_test = run
        self.message = ""

    def run(self):
        try:
            self.message = self.run_test(self.isInterruptionRequested)
        except Exception as exc:
            self.message = str(exc)


class StepEditor(QDialog):
    def __init__(self, commands, test, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Trinn før skjermbildet")
        self.resize(570, 350)
        self.test = test
        self.worker = None
        layout = QVBoxLayout(self)
        self.steps = QListWidget()
        self.steps.setSpacing(4)
        self.steps.setAlternatingRowColors(True)
        self.steps.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.steps.setDefaultDropAction(Qt.DropAction.MoveAction)
        layout.addWidget(self.steps, 1)
        row = QHBoxLayout()
        self.action = QComboBox()
        for key, name in BASE_ACTIONS.items():
            self.action.addItem(name, key)
        self.field = QLineEdit()
        self.field.setMaxLength(70)
        self.field.setPlaceholderText("Navn på nettsiden")
        self.mode = QComboBox()
        for title, prefix in [("Alltid",""), ("Hvis synlig","maybe:"), ("Av","off:")]:
            self.mode.addItem(title, prefix)
        row.addWidget(self.action)
        row.addWidget(self.field, 1)
        row.addWidget(self.mode)
        layout.addLayout(row)
        buttons = QHBoxLayout()
        for title, callback in [("↑", lambda: self.move(-1)), ("↓", lambda: self.move(1)),
                                ("Legg til", lambda: self.apply_change(new=True)),
                                ("Oppdater", self.apply_change), ("Fjern", self.remove),
                                ("Test trinn", self.try_step)]:
            button = QPushButton(title)
            button.setAutoDefault(False)
            button.clicked.connect(callback)
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self.message = QLabel()
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.controls.button(QDialogButtonBox.StandardButton.Ok).setText("Bruk trinn")
        self.controls.button(QDialogButtonBox.StandardButton.Cancel).setText("Avbryt")
        self.controls.accepted.connect(self.confirm)
        self.controls.rejected.connect(self.reject)
        layout.addWidget(self.controls)
        self.steps.currentItemChanged.connect(self.select)
        for command in commands:
            self.steps.addItem(self.item(command))
        self.steps.setCurrentRow(0)

    @staticmethod
    def item(command):
        item = QListWidgetItem(f"{ACTION_NAMES[command[0]]} · {command[1]}")
        item.setData(Qt.ItemDataRole.UserRole, command)
        return item

    def commands(self):
        return [self.steps.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.steps.count())]

    def select(self, item):
        if item:
            op, name = item.data(Qt.ItemDataRole.UserRole)
            prefix, _, key = op.rpartition(":")
            self.action.setCurrentIndex(self.action.findData(key))
            self.mode.setCurrentIndex(self.mode.findData(prefix + ":" if prefix else ""))
            self.field.setText(name)

    def move(self, direction):
        i = self.steps.currentRow()
        if i >= 0 and 0 <= i + direction < self.steps.count():
            item = self.steps.takeItem(i)
            self.steps.insertItem(i + direction, item)
            self.steps.setCurrentItem(item)

    def remove(self):
        self.steps.takeItem(self.steps.currentRow())
        if not self.steps.count():
            self.field.clear()

    def apply_change(self, checked=False, *, new=False):
        i = self.steps.currentRow()
        command = [self.mode.currentData() + self.action.currentData(), " ".join(self.field.text().split())]
        if not valid_steps([command]):
            self.message.setText("Kontroller navnet på feltet.")
            return
        if new or i < 0:
            if self.steps.count() >= MAX_STEPS:
                self.message.setText(f"Maks {MAX_STEPS} trinn per bilde.")
                return
            i = self.steps.count()
        else:
            self.steps.takeItem(i)
        self.steps.insertItem(i, self.item(command))
        self.steps.setCurrentRow(i)
        self.message.clear()
        return True

    def confirm(self):
        if self.worker:
            return
        if self.steps.currentRow() >= 0 or self.field.text().strip():
            if not self.apply_change():
                return
        self.accept()

    def try_step(self):
        i = self.steps.currentRow()
        if self.worker or i < 0 or not self.apply_change():
            return
        commands = self.commands()
        if commands[i][0].startswith("off:"):
            self.message.setText("Trinnet er slått av.")
            return
        self.worker = StepTest(lambda stop: self.test(commands, i, stop), self)
        self.worker.finished.connect(self.test_done)
        self.message.setText(f"Tester til og med trinn {i+1} …")
        for widget in self.findChildren((QComboBox, QLineEdit, QPushButton, QListWidget)):
            if widget != self.controls.button(QDialogButtonBox.StandardButton.Cancel):
                widget.setEnabled(False)
        self.worker.start()

    def test_done(self):
        for widget in self.findChildren((QComboBox, QLineEdit, QPushButton, QListWidget)):
            widget.setEnabled(True)
        self.message.setText(self.worker.message)
        self.worker.deleteLater()
        self.worker = None

    def reject(self):
        if self.worker:
            self.message.setText("Avbryter …")
            self.worker.requestInterruption()
            return
        super().reject()
