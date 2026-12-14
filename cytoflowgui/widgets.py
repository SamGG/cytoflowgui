"""Reusable widgets, available to plugins."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Callable, Sequence

from PySide6.QtCore import Qt, QStringListModel, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QCompleter, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QGroupBox,
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QTabWidget,
    QTextBrowser, QVBoxLayout, QWidget,
)

from .ai_prefs import ClaudeSection
from .services.apikeys import KeyStoreError
from .services.preferences import set_preference
from .services.settings import DEFAULT_CATEGORY_ORDER, category_order, ordered_categories, plugins_dir, settings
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
        self.browse_btn = QPushButton("Browse…")
        self.browse_btn.clicked.connect(self._browse)
        self.row = QHBoxLayout()
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.addWidget(self.edit, 1)
        self.row.addWidget(self.browse_btn)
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
        self.theme = QComboBox()
        for key, label in THEMES.items():
            self.theme.addItem(label, key)
        self.theme.setCurrentIndex(max(0, self.theme.findData(str(settings().value("ui/theme", DEFAULT_THEME)))))
        self.tabs = QTabWidget()
        general = QFormLayout()
        general.addRow("Appearance:", self.theme)
        general.addRow("Plugins folder:", QLabel(str(plugins_dir())))
        # the Rscript executable is chosen in ? > Check setup…; the colour scales of the graphs are options of
        # the workspace (Workspace > Workspace options…)
        self.choices: dict[str, QComboBox] = {}            # preference name -> its list (none defined now)
        self.claude = ClaudeSection()
        ai = QVBoxLayout()
        ai.addWidget(self.claude)
        for title, layout in (("General", general), ("AI", ai)):
            page = QWidget()
            page.setLayout(layout)
            self.tabs.addTab(page, title)
        ai.addStretch(1)
        ok, cancel = QPushButton("OK"), QPushButton("Cancel")
        ok.setDefault(True)
        ok.clicked.connect(self._save)
        cancel.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(cancel)
        row.addWidget(ok)
        lay = QVBoxLayout(self)
        lay.addWidget(self.tabs)
        lay.addLayout(row)

    def _save(self):
        try:
            self.claude.save()          # first: when it fails, nothing else is saved and the dialog stays
        except KeyStoreError as e:
            QMessageBox.warning(self, "API key", str(e))
            return
        s = settings()
        s.setValue("ui/theme", self.theme.currentData())
        apply_theme(self.theme.currentData())
        s.sync()
        for name, combo in self.choices.items():
            set_preference(name, combo.currentData())
        self.accept()


class CategoryOrderDialog(QDialog):
    """? > Plugins > Order of the menus: drag the plugin categories into the order of the menu bar."""

    def __init__(self, categories: Sequence[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Order of the menus")
        self.stored = category_order()
        self.reset = False                     # Reset pressed and nothing moved since: the default again
        lay = QVBoxLayout(self)
        info = QLabel("Drag a menu to move it. The menus of the plugin categories come between Workspace and "
                      "\"?\"; a new category goes after these, by name.")
        info.setWordWrap(True)
        lay.addWidget(info)
        self.list = QListWidget()
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.list.addItems(ordered_categories(categories))
        self.list.model().rowsMoved.connect(lambda *a: setattr(self, "reset", False))
        lay.addWidget(self.list, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
                                   | QDialogButtonBox.StandardButton.Reset)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        reset = buttons.button(QDialogButtonBox.StandardButton.Reset)
        reset.setToolTip("Back to the order of the application: " + ", ".join(DEFAULT_CATEGORY_ORDER))
        reset.clicked.connect(self.restore_default)
        lay.addWidget(buttons)

    def shown(self) -> list[str]:
        return [self.list.item(i).text() for i in range(self.list.count())]

    def restore_default(self) -> None:
        names = ordered_categories(self.shown(), DEFAULT_CATEGORY_ORDER)
        self.list.clear()
        self.list.addItems(names)
        self.reset = True

    def result_order(self) -> list[str] | None:
        """The order to store: None after Reset (the default again), else the categories shown, followed by the
        names stored before that are not installed now (they keep their place for later)."""
        if self.reset:
            return None
        shown = self.shown()
        lower = {n.lower() for n in shown}
        return shown + [n for n in self.stored if n.lower() not in lower]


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


# ---------------------------------------------------------------- several columns, typed or clicked
def split_names(text: str, known: Sequence[str] = ()) -> list[str]:
    """The names in a text, without duplicates, in order. Separated by commas, semicolons or new lines. A space
    separates names only when the text holds none of those, the columns are known (`known`, from the table) and
    none of them has a space in its name (columns come from Excel headers, and 'my column' is one name)."""
    if re.search(r"[,;\n]", text) or not known or any(" " in k.strip() for k in known):
        parts = re.split(r"[,;\n]+", text)
    else:
        parts = text.split()
    out: list[str] = []
    for part in parts:
        part = part.strip()
        if part and part not in out:
            out.append(part)
    return out


class _TokenCompleter(QCompleter):
    """Completes the name being typed (after the last separator), not the whole line."""

    @staticmethod
    def _cut(text: str) -> int:
        return max(text.rfind(","), text.rfind(";"))

    def splitPath(self, path: str) -> list[str]:
        return [path[self._cut(path) + 1:].strip()]

    def pathFromIndex(self, index) -> str:
        chosen = super().pathFromIndex(index)
        text = self.widget().text()
        cut = self._cut(text)
        return (text[:cut + 1] + " " if cut >= 0 else "") + chosen


class ColumnPickDialog(QDialog):
    """Tick columns in a list, with a filter box. `chosen()` keeps the order of `selected` and adds the newly
    ticked columns at the end; the names of `selected` that are not in the list are kept."""

    def __init__(self, columns: Sequence[str], selected: Sequence[str] = (), table=None, parent=None,
                 title: str = "Choose the columns"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(360, 420)
        self.initial = list(selected)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Filter the columns")
        self.filter.setClearButtonEnabled(True)
        self.list = QListWidget()
        for name in columns:
            li = QListWidgetItem(name)
            li.setFlags(li.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            li.setCheckState(Qt.CheckState.Checked if name in self.initial else Qt.CheckState.Unchecked)
            if table is not None:
                li.setToolTip(describe_column(table, name))
            self.list.addItem(li)
        self.all_btn, self.none_btn = QPushButton("All shown"), QPushButton("None shown")
        self.info = QLabel()
        self.info.setStyleSheet("color: gray")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        row = QHBoxLayout()
        row.addWidget(self.all_btn)
        row.addWidget(self.none_btn)
        row.addWidget(self.info, 1)
        lay = QVBoxLayout(self)
        lay.addWidget(self.filter)
        lay.addWidget(self.list, 1)
        lay.addLayout(row)
        lay.addWidget(buttons)
        self.filter.textChanged.connect(self._apply_filter)
        self.all_btn.clicked.connect(lambda: self._set_shown(Qt.CheckState.Checked))
        self.none_btn.clicked.connect(lambda: self._set_shown(Qt.CheckState.Unchecked))
        self.list.itemChanged.connect(lambda _: self._update_info())
        self.list.itemDoubleClicked.connect(self._toggle)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self._update_info()

    def _items(self):
        return [self.list.item(i) for i in range(self.list.count())]

    def _apply_filter(self, text: str) -> None:
        key = text.strip().lower()
        for li in self._items():
            li.setHidden(bool(key) and key not in li.text().lower())

    def _set_shown(self, state) -> None:
        for li in self._items():
            if not li.isHidden():
                li.setCheckState(state)

    def _toggle(self, li) -> None:
        li.setCheckState(Qt.CheckState.Unchecked if li.checkState() == Qt.CheckState.Checked
                         else Qt.CheckState.Checked)

    def _update_info(self) -> None:
        n = sum(li.checkState() == Qt.CheckState.Checked for li in self._items())
        self.info.setText(f"{n} of {self.list.count()} selected")

    def chosen(self) -> list[str]:
        listed = {li.text() for li in self._items()}
        ticked = {li.text() for li in self._items() if li.checkState() == Qt.CheckState.Checked}
        kept = [n for n in self.initial if n in ticked or n not in listed]
        return kept + [li.text() for li in self._items() if li.text() in ticked and li.text() not in kept]


class ColumnListEdit(QWidget):
    """Several columns of a sheet of a flowBunch's metadata, in a form: a line of names separated by commas, with
    completion of the name being typed, and a 'Choose…' button that opens a list to tick (see `ColumnPickDialog`).
    `exclude`, `include_regex` and `numeric_only` filter what is offered, like `ColumnCombo`; a name can still be
    typed, and one the table does not have is marked in red (the xlsx may differ from the snapshot)."""
    changed = Signal()

    def __init__(self, parent=None, numeric_only: bool = False, exclude: Sequence[str] = (),
                 include_regex: str = ""):
        super().__init__(parent)
        self.numeric_only = numeric_only
        self.exclude, self.include = tuple(exclude), compile_include(include_regex)
        self.table = None
        self._tip = ""
        self._model = QStringListModel(self)
        self.completer = _TokenCompleter(self._model, self)
        self.completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self.completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self.edit = QLineEdit()
        self.edit.setCompleter(self.completer)
        self.edit.setClearButtonEnabled(True)
        self.button = QPushButton("Choose…")
        self.button.setToolTip("Tick the columns in a list")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.edit, 1)
        lay.addWidget(self.button)
        self.edit.textChanged.connect(self._on_text)
        self.button.clicked.connect(self.choose)
        self._update_state()

    # ---- content
    def set_table(self, table) -> None:
        """List the columns of a `metatable.Table` (None empties the list). The text is kept."""
        self.table = table
        names = []
        for name in (table.columns if table is not None else []):
            if self.numeric_only and not table.is_numeric(name):
                continue
            if column_listed(name, self.exclude, self.include):
                names.append(name)
        self._model.setStringList(names)
        self._update_state()

    def columns(self) -> list[str]:
        return list(self._model.stringList())

    def selected(self) -> list[str]:
        return split_names(self.edit.text(), self.columns())

    def set_selected(self, names: Sequence[str]) -> list[str]:
        """Write the names in the field; returns those the list does not have (empty when there is no table)."""
        listed = {c.lower(): c for c in self.columns()}
        self.edit.setText(", ".join(listed.get(n.lower(), n) if self.table is not None else n for n in names))
        return [n for n in names if n.lower() not in listed] if self.table is not None else []

    def text(self) -> str:
        return self.edit.text().strip()

    def setText(self, text: str) -> None:
        self.edit.setText(text or "")

    def setPlaceholderText(self, text: str) -> None:
        self.edit.setPlaceholderText(text)

    def setToolTip(self, text: str) -> None:                      # the field carries it
        self._tip = text
        self._update_state()

    def unknown(self) -> list[str]:
        """The names typed that the table does not have (empty without a table)."""
        if self.table is None:
            return []
        have = {c.lower() for c in self.table.columns}
        return [n for n in self.selected() if n.lower() not in have]

    # ---- the dialog
    def choose(self) -> None:
        listed = {c.lower(): c for c in self.columns()}
        typed = [listed.get(n.lower(), n) for n in self.selected()]      # 'Batch' ticks 'batch'
        dlg = ColumnPickDialog(self.columns(), typed, self.table, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.edit.setText(", ".join(dlg.chosen()))

    def _on_text(self, _text: str) -> None:
        self._update_state()
        self.changed.emit()

    def _update_state(self) -> None:
        self.button.setEnabled(bool(self._model.stringList()))
        bad = self.unknown()
        self.edit.setStyleSheet("color: #c62828" if bad else "")
        tip = self._tip
        if bad:
            tip = (tip + "\n\n" if tip else "") + "Not in the table: " + ", ".join(bad)
        self.edit.setToolTip(tip)
