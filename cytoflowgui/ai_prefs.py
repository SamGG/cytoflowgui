"""The "Claude API" section of ? > Preferences > AI."""
from __future__ import annotations

from PySide6.QtCore import QThread, Signal
from PySide6.QtWidgets import (
    QApplication, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPushButton, QWidget,
)

from .services import claude
from .services.apikeys import (
    ANTHROPIC, ENVIRONMENT, SAVED, delete_key, environment_key, find_key, save_key, saved_key,
)

_RUNNING: set = set()      # the tests under way: a thread must outlive a dialog closed before its end


class KeyCheck(QThread):
    done = Signal(bool, str)

    def __init__(self, key: str):
        super().__init__(QApplication.instance())
        self.key = key

    def run(self):
        self.done.emit(*claude.check_key(self.key))


class ClaudeSection(QGroupBox):
    """The key of the Claude API. Nothing is saved or removed before save(), called by OK."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__("Claude API", parent)
        self.removing = False
        self._check: KeyCheck | None = None
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setClearButtonEnabled(True)
        self.remove = QPushButton("Remove saved key")
        self.test = QPushButton("Test")
        self.test.setToolTip("Ask the Claude API whether the key is accepted (no tokens are used).\n"
                             "Tests the key typed above, or else the one that would be used.")
        for button in (self.remove, self.test):
            button.setAutoDefault(False)
        self.status = QLabel()
        self.result = QLabel()
        for label in (self.status, self.result):
            label.setWordWrap(True)
        about = QLabel('A key of the <a href="https://platform.claude.com/">Claude Console</a>, billed by use: '
                       "a claude.ai subscription does not give one. It is kept in the credential store of "
                       "the system and given to the tools that ask for it.")
        about.setWordWrap(True)
        about.setOpenExternalLinks(True)
        about.setStyleSheet("color: gray")
        buttons = QHBoxLayout()
        buttons.addWidget(self.test)
        buttons.addWidget(self.remove)
        buttons.addStretch(1)
        form = QFormLayout(self)
        form.addRow("API key:", self.key)
        form.addRow("In use:", self.status)
        form.addRow("", buttons)
        form.addRow("", self.result)
        form.addRow(about)
        self.test.clicked.connect(self.start_test)
        self.remove.clicked.connect(self._remove)
        self.key.textChanged.connect(self._refresh)
        self._refresh()

    def typed(self) -> str:
        return self.key.text().strip()

    def _effective(self) -> tuple[str, str]:
        """The key that would be used after OK, and where it comes from ('typed' for a new one)."""
        if self.typed():
            return self.typed(), "typed"
        if self.removing:
            value = environment_key(ANTHROPIC)
            return value, ENVIRONMENT if value else ""
        return find_key(ANTHROPIC)

    def _refresh(self):
        saved = bool(saved_key(ANTHROPIC)) and not self.removing
        source = self._effective()[1]
        text = {"typed": "the key typed above, saved by OK", SAVED: "the saved key",
                ENVIRONMENT: f"the environment variable {ANTHROPIC}"}.get(source, "no key")
        if self.removing and not self.typed():
            text += " (the saved key is removed by OK)"
        self.status.setText(text)
        self.key.setPlaceholderText("a key is saved: type to replace it" if saved
                                    else f"empty = use the environment variable {ANTHROPIC}")
        self.remove.setEnabled(saved)
        self.test.setEnabled(bool(source) and self._check is None)
        self.result.clear()

    def _remove(self):
        self.removing = True
        self.key.clear()
        self._refresh()

    def start_test(self):
        key = self._effective()[0]
        if not key or self._check is not None:
            return
        check = self._check = KeyCheck(key)
        _RUNNING.add(check)
        check.done.connect(self._tested)
        check.finished.connect(lambda c=check: (_RUNNING.discard(c), c.deleteLater()))
        self.test.setEnabled(False)
        self.result.setStyleSheet("color: gray")
        self.result.setText("Testing…")
        check.start()

    def _tested(self, ok: bool, message: str):
        check, self._check = self._check, None
        current = self._effective()[0]
        self.test.setEnabled(bool(current))
        if check is not None and check.key != current:      # the field changed meanwhile
            self.result.clear()
            return
        self.result.setStyleSheet(f"color: {'#2e7d32' if ok else '#c62828'}")
        self.result.setText(("✔ " if ok else "✖ ") + message)

    def save(self):
        """Apply what the user did; raises apikeys.KeyStoreError."""
        if self.typed():
            save_key(ANTHROPIC, self.typed())
        elif self.removing:
            delete_key(ANTHROPIC)
