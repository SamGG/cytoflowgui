"""Reusable widgets, available to plugins."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Callable, Sequence

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QPlainTextEdit, QPushButton, QTextBrowser, QVBoxLayout, QWidget,
)

from .services.settings import plugins_dir, settings
from .theme import DEFAULT_THEME, THEMES, apply_theme


class FilePicker(QWidget):
    """Line edit + Browse. The dialog opens in the field's folder if set, else in start_dir()."""
    changed = Signal(str)

    def __init__(self, filter_: str = "All files (*)", start_dir: Callable[[], str] | None = None,
                 parent=None):
        super().__init__(parent)
        self.filter_, self.start_dir = filter_, start_dir
        self.edit = QLineEdit()
        self.edit.setClearButtonEnabled(True)
        btn = QPushButton("Browse…")
        btn.clicked.connect(self._browse)
        self.row = QHBoxLayout()
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.addWidget(self.edit, 1)
        self.row.addWidget(btn)
        self._outer = QVBoxLayout(self)
        self._outer.setContentsMargins(0, 0, 0, 0)
        self._outer.setSpacing(2)
        self._outer.addLayout(self.row)
        self.edit.editingFinished.connect(lambda: self.changed.emit(self.path()))

    def path(self) -> str:
        return self.edit.text().strip()

    def _initial_dir(self) -> str:
        if self.path() and Path(self.path()).parent.is_dir():
            return str(Path(self.path()).parent)
        if self.start_dir:
            d = self.start_dir()
            if d and Path(d).is_dir():
                return d
        return str(Path.home())

    def _browse(self):
        f, _ = QFileDialog.getOpenFileName(self, "Select file", self._initial_dir(), self.filter_)
        if f:
            self.edit.setText(f)
            self.changed.emit(f)


class DirPicker(FilePicker):
    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Select folder", self.path() or self._initial_dir())
        if d:
            self.edit.setText(d)
            self.changed.emit(d)


class HelpDialog(QDialog):
    def __init__(self, html: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Help")
        self.setModal(True)
        self.resize(640, 480)
        view = QTextBrowser()
        view.setOpenExternalLinks(True)
        view.setHtml(html)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(close)
        lay = QVBoxLayout(self)
        lay.addWidget(view)
        lay.addLayout(row)


class LogDialog(QDialog):
    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(760, 420)
        self.text = QPlainTextEdit(readOnly=True)
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        lay = QVBoxLayout(self)
        lay.addWidget(self.text)

    def append(self, s: str):
        self.text.appendPlainText(s.rstrip("\n"))


class PreferencesDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Preferences")
        self.setMinimumWidth(560)
        self.rscript = FilePicker("Rscript (Rscript*);;All files (*)")
        self.rscript.edit.setText(str(settings().value("R/rscript", "") or ""))
        self.rscript.edit.setPlaceholderText("empty = detect automatically")
        self.theme = QComboBox()
        for key, label in THEMES.items():
            self.theme.addItem(label, key)
        self.theme.setCurrentIndex(max(0, self.theme.findData(str(settings().value("ui/theme", DEFAULT_THEME)))))
        form = QFormLayout()
        form.addRow("Rscript executable:", self.rscript)
        form.addRow("Appearance:", self.theme)
        form.addRow("Plugins folder:", QLabel(str(plugins_dir())))
        ok, cancel = QPushButton("OK"), QPushButton("Cancel")
        ok.setDefault(True)
        ok.clicked.connect(self._save)
        cancel.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addLayout(row)

    def _save(self):
        s = settings()
        s.setValue("R/rscript", self.rscript.path())
        s.setValue("ui/theme", self.theme.currentData())
        apply_theme(self.theme.currentData())
        s.sync()
        self.accept()


class MarkerSelector(QWidget):
    """Multi-select list of markers with Copy / Paste buttons.

    Copy puts the selected markers on the clipboard, separated by tabs. Paste replaces the selection with
    the markers found in the clipboard (separated by tabs, new lines, commas or semicolons; matched
    case-insensitively on marker or channel name). Reusable by any plugin.
    """
    changed = Signal()
    CHANNEL_ROLE = Qt.ItemDataRole.UserRole

    def __init__(self, parent=None, rows: int = 6):
        super().__init__(parent)
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)  # click toggles
        self.list.setMinimumHeight(self.list.fontMetrics().height() * rows + 12)
        self.copy_btn = QPushButton("Copy")
        self.paste_btn = QPushButton("Paste")
        self.copy_btn.setToolTip("Copy the selected markers to the clipboard (separated by tabs)")
        self.paste_btn.setToolTip("Replace the selection with the markers in the clipboard "
                                  "(separated by tabs; new lines, commas and semicolons are accepted too)")
        self.info = QLabel()
        self.info.setStyleSheet("color: gray")

        buttons = QVBoxLayout()
        buttons.addWidget(self.copy_btn)
        buttons.addWidget(self.paste_btn)
        buttons.addStretch(1)
        top = QHBoxLayout()
        top.addWidget(self.list, 1)
        top.addLayout(buttons)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(top)
        lay.addWidget(self.info)

        self.copy_btn.clicked.connect(self.copy)
        self.paste_btn.clicked.connect(self.paste)
        self.list.itemSelectionChanged.connect(self._on_selection)
        self._update_info()

    # ---- content
    def set_markers(self, items: Sequence[str | tuple[str, str]], keep_selection: bool = True) -> None:
        """items: marker names, or (marker, channel) pairs. Keeps the selection of markers still present."""
        keep = set(self.selected()) if keep_selection else set()
        self.list.blockSignals(True)
        self.list.clear()
        for it in items:
            marker, channel = (it, "") if isinstance(it, str) else it
            li = QListWidgetItem(marker)
            li.setData(self.CHANNEL_ROLE, channel)
            if channel and channel != marker:
                li.setToolTip(f"Channel: {channel}")
            self.list.addItem(li)
            li.setSelected(marker in keep)
        self.list.blockSignals(False)
        self._on_selection()

    def markers(self) -> list[str]:
        return [self.list.item(i).text() for i in range(self.list.count())]

    def selected(self) -> list[str]:
        return [li.text() for li in self._selected_items()]

    def selected_pairs(self) -> list[tuple[str, str]]:
        return [(li.text(), li.data(self.CHANNEL_ROLE) or li.text()) for li in self._selected_items()]

    def set_selected(self, names: Sequence[str]) -> list[str]:
        """Select the given markers; returns the names that were not found."""
        lookup = {}
        for i in range(self.list.count()):
            li = self.list.item(i)
            lookup.setdefault(li.text().lower(), li)
            ch = li.data(self.CHANNEL_ROLE)
            if ch:
                lookup.setdefault(ch.lower(), li)
        found, missing = [], []
        for n in names:
            (found if n.lower() in lookup else missing).append(lookup.get(n.lower()) or n)
        self.list.clearSelection()
        for li in found:
            li.setSelected(True)
        if found:
            self.list.scrollToItem(found[0])
        return missing

    def _selected_items(self):
        return [li for i in range(self.list.count()) if (li := self.list.item(i)).isSelected()]

    # ---- clipboard
    def copy(self) -> None:
        sel = self.selected()
        if sel:
            QGuiApplication.clipboard().setText("\t".join(sel))
            self.info.setText(f"{len(sel)} marker(s) copied")
            self.info.setToolTip("")

    def paste(self) -> None:
        names = [n.strip() for n in re.split(r"[\r\n\t,;]+", QGuiApplication.clipboard().text())]
        names = list(dict.fromkeys(n for n in names if n))
        if not names:
            self.info.setText("The clipboard holds no marker")
            return
        missing = self.set_selected(names)
        self._update_info()
        if missing:
            self.info.setText(f"{len(self.selected())} selected, {len(missing)} not found")
            self.info.setToolTip("Not found: " + ", ".join(missing))

    def _on_selection(self) -> None:
        self._update_info()
        self.changed.emit()

    def _update_info(self) -> None:
        n, total = len(self._selected_items()), self.list.count()
        self.info.setText(f"{n} of {total} selected" if total else "Load an FCS file to list its markers")
        self.info.setToolTip("")
        self.copy_btn.setEnabled(n > 0)
        self.paste_btn.setEnabled(total > 0)


def describe_column(table, name: str) -> str:
    """Tooltip text of a column of a `metatable.Table`: number of different values, empty cells, examples."""
    try:
        distinct = table.distinct(name)
        empty = table.n_empty(name)
    except Exception:  # noqa: BLE001 - a tooltip must never break the form
        return ""
    shown = ", ".join(v for v, _ in distinct[:5]) + (", ..." if len(distinct) > 5 else "")
    text = f"{len(distinct)} different value(s)" + (f", {empty} empty" if empty else "")
    return f"{text}\n{shown}" if shown else text


def compile_include(include_regex: str):
    """The compiled pattern of `include_regex` (None when empty). ValueError with a readable message when wrong."""
    if not include_regex or not include_regex.strip():
        return None
    try:
        return re.compile(include_regex.strip(), re.IGNORECASE)
    except re.error as e:
        raise ValueError(f"Invalid include_regex '{include_regex}': {e}") from None


def column_listed(name: str, exclude: Sequence[str] = (), include=None) -> bool:
    """Whether a column is offered: not in `exclude` (ignoring case), and, when `include` (a compiled pattern from
    `compile_include`) is given, found in the name by it (a search, ignoring case: '^TOT' or 'count|TOT')."""
    if name.strip().lower() in {e.strip().lower() for e in exclude}:
        return False
    return include is None or include.search(name) is not None


class ColumnCombo(QComboBox):
    """Choice of one column of a sheet of a flowBunch's metadata, in a form. Editable: a name can be typed when
    the table is not available, and a name that is not in the list is kept. Used like a line edit
    (`text()`, `setText()`); `editTextChanged` tells that it changed. `numeric_only` lists the columns holding
    numbers; `allow_empty` adds an empty choice (no column). `exclude` lists column names that are not offered
    (ignoring case) and `include_regex`, when not empty, keeps only the columns whose name it finds (ignoring
    case). They only filter the list: a name can still be typed. The tooltip of a column gives its values."""

    def __init__(self, parent=None, numeric_only: bool = False, allow_empty: bool = False,
                 exclude: Sequence[str] = (), include_regex: str = ""):
        super().__init__(parent)
        self.numeric_only, self.allow_empty = numeric_only, allow_empty
        self.exclude, self.include = tuple(exclude), compile_include(include_regex)
        self.table = None
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)

    def set_table(self, table) -> None:
        """List the columns of a `metatable.Table` (None empties the list). The text is kept."""
        current = self.text()
        self.table = table
        self.blockSignals(True)
        self.clear()
        if self.allow_empty:
            self.addItem("")
        for name in (table.columns if table is not None else []):
            if self.numeric_only and not table.is_numeric(name):
                continue
            if not column_listed(name, self.exclude, self.include):
                continue
            self.addItem(name)
            self.setItemData(self.count() - 1, describe_column(table, name), Qt.ItemDataRole.ToolTipRole)
        self.setEditText(current)
        self.blockSignals(False)

    def columns(self) -> list[str]:
        return [self.itemText(i) for i in range(self.count()) if self.itemText(i)]

    def text(self) -> str:
        return self.currentText().strip()

    def setText(self, text: str) -> None:
        self.setEditText(text or "")

    def setPlaceholderText(self, text: str) -> None:
        self.lineEdit().setPlaceholderText(text)


class ColumnSelector(QWidget):
    """List of the columns of one sheet of a flowBunch's metadata (see `services.metatable`).

    `multi=False`: one column at a time (click to choose); `multi=True`: click toggles. Columns named in
    `protected` (for instance `file_name`) are left out of the list, so they cannot be chosen; so are those in
    `exclude`, and, when `include_regex` is not empty, those whose name it does not find (ignoring case). The tooltip of a
    column gives its number of different values, its empty cells and a few examples. Reusable by any plugin.
    """
    changed = Signal()

    def __init__(self, parent=None, multi: bool = False, protected: Sequence[str] = (), rows: int = 6,
                 exclude: Sequence[str] = (), include_regex: str = ""):
        super().__init__(parent)
        self.multi = multi
        self.protected = {p.lower() for p in protected}
        self.exclude, self.include = tuple(exclude), compile_include(include_regex)
        self.table = None
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection if multi
                                   else QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setMinimumHeight(self.list.fontMetrics().height() * rows + 12)
        self.info = QLabel()
        self.info.setStyleSheet("color: gray")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.list, 1)
        self.status_row = QHBoxLayout()                  # the status line, and the buttons added by add_button
        self.status_row.setContentsMargins(0, 0, 0, 0)
        self.status_row.addWidget(self.info, 1)
        lay.addLayout(self.status_row)
        self.list.itemSelectionChanged.connect(self._on_selection)
        self._update_info()

    def add_button(self, button: QPushButton) -> None:
        """Put a button at the right end of the status line (the one that counts the selected columns)."""
        self.status_row.addWidget(button)

    # ---- content
    def set_table(self, table, keep_selection: bool = True) -> None:
        """Show the columns of a `metatable.Table` (None empties the list). Keeps the selection of the
        columns still present."""
        keep = set(self.selected()) if keep_selection else set()
        self.table = table
        self.list.blockSignals(True)
        self.list.clear()
        for name in (table.columns if table is not None else []):
            if name.lower() in self.protected or not column_listed(name, self.exclude, self.include):
                continue
            li = QListWidgetItem(name)
            li.setToolTip(self._describe(name))
            self.list.addItem(li)
            li.setSelected(name in keep)
        self.list.blockSignals(False)
        self._on_selection()

    def columns(self) -> list[str]:
        return [self.list.item(i).text() for i in range(self.list.count())]

    def selected(self) -> list[str]:
        return [li.text() for li in self._selected_items()]

    def current(self) -> str | None:
        """The chosen column (the first one when several are selected), or None."""
        sel = self.selected()
        return sel[0] if sel else None

    def set_selected(self, names: Sequence[str]) -> list[str]:
        """Select the given columns (case-insensitive); returns the names not in the list (not found, or protected)."""
        lookup = {li.text().lower(): li for li in self._items()}
        wanted = list(names) if self.multi else list(names)[:1]
        found = [lookup[n.lower()] for n in wanted if n.lower() in lookup]
        missing = [n for n in names if n.lower() not in lookup]
        self.list.clearSelection()
        for li in found:
            li.setSelected(True)
        if found:
            self.list.scrollToItem(found[0])
        return missing

    # ---- helpers
    def _items(self):
        return [self.list.item(i) for i in range(self.list.count())]

    def _selected_items(self):
        return [li for li in self._items() if li.isSelected()]

    def _describe(self, name: str) -> str:
        return describe_column(self.table, name)

    def _on_selection(self) -> None:
        self._update_info()
        self.changed.emit()

    def _update_info(self) -> None:
        total = self.list.count()
        if self.table is None:
            self.info.setText("No table loaded")
        elif self.multi:
            self.info.setText(f"{len(self.selected())} of {total} column(s) selected, {self.table.n_rows} row(s)")
        else:
            self.info.setText(f"{total} column(s), {self.table.n_rows} row(s)")
