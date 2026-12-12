"""Workspace > Workspace options…: the options shared by the plugins of a workspace (services/wsoptions.py), in
three tabs: Heatmaps, Density plot and Markers."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QBrush, QGuiApplication, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QFormLayout, QGroupBox, QHBoxLayout, QLabel, QListWidget,
    QListWidgetItem, QMessageBox, QPushButton, QTabWidget, QVBoxLayout, QWidget,
)

from .services import wsoptions
from .services.workspace import Workspace


def _combo(name: str, value: str) -> QComboBox:
    spec = wsoptions.CHOICES[name]
    combo = QComboBox()
    for key, text in spec.choices.items():
        combo.addItem(text, key)
    combo.setCurrentIndex(max(0, combo.findData(value)))
    combo.setToolTip(spec.tooltip)
    return combo


class MarkerOrder(QWidget):
    """The ordered list of the markers of the workspace: Scan (the panels of the steps), Copy, Paste, and the
    order changed by drag and drop or with Top / Up / Down."""

    def __init__(self, ws: Workspace, order: list[str], parent=None):
        super().__init__(parent)
        self.ws = ws
        self.missing: set[str] = set()           # listed, but not found by the last scan
        self.list = QListWidget()
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.scan_btn, self.copy_btn, self.paste_btn = QPushButton("Scan"), QPushButton("Copy"), QPushButton("Paste")
        self.top_btn, self.up_btn, self.down_btn = QPushButton("Top"), QPushButton("Up"), QPushButton("Down")
        self.scan_btn.setToolTip("Add the markers of the panels of the flowBunches of the steps; the order is kept, "
                                 "the markers found for the first time are added at the end")
        self.copy_btn.setToolTip("Copy the markers, in this order, to the clipboard (separated by tabs)")
        self.paste_btn.setToolTip(
            "Order the markers as in the clipboard (separated by tabs, new lines, commas or semicolons): the "
            "listed markers that are pasted come first, in the order of the clipboard, then the others; the "
            "pasted markers not listed yet are added at the end. Paste twice to get the order of the clipboard.")
        self.info = QLabel()
        self.info.setStyleSheet("color: gray")
        self.info.setWordWrap(True)
        buttons = QVBoxLayout()
        for b in (self.scan_btn, self.copy_btn, self.paste_btn, None, self.top_btn, self.up_btn, self.down_btn):
            if b is None:
                buttons.addSpacing(12)
            else:
                buttons.addWidget(b)
        buttons.addStretch(1)
        top = QHBoxLayout()
        top.addWidget(self.list, 1)
        top.addLayout(buttons)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addLayout(top)
        lay.addWidget(self.info)
        self.scan_btn.clicked.connect(self.scan)
        self.copy_btn.clicked.connect(self.copy)
        self.paste_btn.clicked.connect(self.paste)
        self.top_btn.clicked.connect(lambda: self._move("top"))
        self.up_btn.clicked.connect(lambda: self._move("up"))
        self.down_btn.clicked.connect(lambda: self._move("down"))
        self.set_markers(order)

    # ---- content
    def markers(self) -> list[str]:
        return [self.list.item(i).text() for i in range(self.list.count())]

    def set_markers(self, markers: list[str], current: str | None = None) -> None:
        self.list.clear()
        grey = QBrush(self.palette().color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text))
        for m in markers:
            item = QListWidgetItem(m)
            if m in self.missing:
                item.setForeground(grey)
                item.setToolTip("Not found in the panels by the last scan")
            self.list.addItem(item)
            if m == current:
                self.list.setCurrentItem(item)
        n = len(markers)
        self.info.setText(
            "No marker yet: press Scan to list the markers of the flowBunches of the steps, or paste a list."
            if not n else f"{n} marker(s). Plots show the markers in this order; the others come after them."
            + (f" {len(self.missing)} not found by the last scan (greyed)." if self.missing else ""))

    # ---- actions
    def scan(self) -> None:
        QGuiApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            scanned = wsoptions.scan_markers(self.ws)
        finally:
            QGuiApplication.restoreOverrideCursor()
        merged, self.missing = wsoptions.merge_scan(self.markers(), scanned)
        self.set_markers(merged)
        if not scanned:
            self.info.setText("No flowBunch with a panel was found in the steps of this workspace.")

    def copy(self) -> None:
        QGuiApplication.clipboard().setText("\t".join(self.markers()))

    def paste(self) -> None:
        pasted = wsoptions.split_markers(QGuiApplication.clipboard().text() or "")
        if pasted:
            self.set_markers(wsoptions.paste_order(self.markers(), pasted))

    def _move(self, where: str) -> None:
        row = self.list.currentRow()
        markers = self.markers()
        if row < 0 or not markers:
            return
        target = {"top": 0, "up": max(0, row - 1), "down": min(len(markers) - 1, row + 1)}[where]
        m = markers.pop(row)
        markers.insert(target, m)
        self.set_markers(markers, current=m)


class WorkspaceOptionsDialog(QDialog):
    def __init__(self, ws: Workspace, parent=None):
        super().__init__(parent)
        self.ws = ws
        self.setWindowTitle(f"Workspace options: {ws.name or ws.root.name}")
        self.setMinimumWidth(560)
        opts = wsoptions.load(ws)
        self.combos: dict[str, QComboBox] = {}
        self.tabs = QTabWidget()

        heatmaps = QVBoxLayout()
        for title, prefix in (("MFI heatmap", "mfi"), ("Frequency heatmap", "freq")):
            box = QGroupBox(title)
            rows = QFormLayout(box)
            for name in (f"{prefix}_color_scale", f"{prefix}_color_scaling"):
                self.combos[name] = _combo(name, opts[name])
                rows.addRow(f"{wsoptions.CHOICES[name].label}:", self.combos[name])
            heatmaps.addWidget(box)
        heatmaps.addStretch(1)

        density = QVBoxLayout()
        drows = QFormLayout()
        self.combos["density_color_scale"] = _combo("density_color_scale", opts["density_color_scale"])
        drows.addRow("Color scale:", self.combos["density_color_scale"])
        self.contours = QCheckBox(wsoptions.FLAGS["density_contours"][0])
        self.contours.setToolTip("Lines that enclose 95, 80, 50, 30 and 5 % of the cells")
        self.contours.setChecked(bool(opts["density_contours"]))
        drows.addRow("", self.contours)
        density.addLayout(drows)
        density.addStretch(1)

        markers = QVBoxLayout()
        mrows = QFormLayout()
        self.combos["marker_color_scale"] = _combo("marker_color_scale", opts["marker_color_scale"])
        mrows.addRow("Color scale:", self.combos["marker_color_scale"])
        markers.addLayout(mrows)
        self.markers = MarkerOrder(ws, opts["markers_order"])
        markers.addWidget(self.markers, 1)

        for title, layout in (("Heatmaps", heatmaps), ("Density plot", density), ("Markers", markers)):
            page = QWidget()
            page.setLayout(layout)
            self.tabs.addTab(page, title)

        self.ok_btn, cancel = QPushButton("OK"), QPushButton("Cancel")
        self.ok_btn.setDefault(True)
        self.ok_btn.clicked.connect(self._save)
        cancel.clicked.connect(self.reject)
        row = QHBoxLayout()
        if ws.read_only:
            note = QLabel("This workspace is open read-only: its options cannot be changed.")
            note.setStyleSheet("color: gray")
            row.addWidget(note)
            for i in range(self.tabs.count()):
                self.tabs.widget(i).setEnabled(False)
            self.ok_btn.setEnabled(False)
        row.addStretch(1)
        row.addWidget(cancel)
        row.addWidget(self.ok_btn)
        lay = QVBoxLayout(self)
        lay.addWidget(self.tabs)
        lay.addLayout(row)

    def values(self) -> dict:
        out = {name: combo.currentData() for name, combo in self.combos.items()}
        out["density_contours"] = self.contours.isChecked()
        out["markers_order"] = self.markers.markers()
        return out

    def _save(self) -> None:
        try:
            wsoptions.save(self.ws, self.values())
        except OSError as e:          # PermissionError included
            QMessageBox.warning(self, "Workspace options", f"The options cannot be saved: {e}")
            return
        self.accept()
