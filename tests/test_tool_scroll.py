"""The form of a tool scrolls in a short window (no rows squeezed on top of each other); Help and Run stay visible,
and the wheel over a drop-down scrolls the form until the drop-down is clicked."""
import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication, QComboBox, QLineEdit, QScrollArea, QSpinBox

from cytoflowgui.api import ToolContext, ToolPlugin
from cytoflowgui.manifest import read_manifest

from helpers import make_plugin

ROWS = 30


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app
    for w in QApplication.topLevelWidgets():
        w.close()
        w.deleteLater()
    app.processEvents()


class Long(ToolPlugin):
    def build_ui(self):
        self.intro.setText("A long form.")
        self.combos = []
        for i in range(ROWS):
            combo = QComboBox()
            combo.addItems(["a", "b", "c"])
            self.combos.append(combo)
            self.form.addRow(f"Row {i}:", combo)
        self.spin = QSpinBox()
        self.form.addRow("Number:", self.spin)
        self.form.addRow("Text:", QLineEdit())

    def collect_parameters(self):
        return {}


@pytest.fixture
def tool(qapp, tmp_path):
    t = Long(read_manifest(make_plugin(tmp_path / "pl")), ToolContext(lambda: None, None))
    t.resize(500, 300)
    t.show()
    qapp.processEvents()
    yield t
    t.close()
    t.deleteLater()
    qapp.processEvents()


def wheel(widget, up=False):
    pos = QPointF(widget.rect().center())
    event = QWheelEvent(pos, QPointF(widget.mapToGlobal(pos.toPoint())), QPoint(),
                        QPoint(0, 120 if up else -120), Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                        Qt.ScrollPhase.NoScrollPhase, False)
    QApplication.sendEvent(widget, event)
    QApplication.processEvents()


def test_the_form_scrolls_and_the_buttons_stay_out(tool):
    area = tool.findChild(QScrollArea)
    assert area is tool.scroll_area and area.widget().isAncestorOf(tool.intro)
    assert area.widget().isAncestorOf(tool.combos[0]) and area.widget().isAncestorOf(tool.label_edit)
    assert not area.isAncestorOf(tool.run_btn) and not area.isAncestorOf(tool.help_btn)
    assert tool.run_btn.isVisible() and tool.run_btn.geometry().bottom() <= tool.height()
    assert area.verticalScrollBar().isVisible() and area.verticalScrollBar().maximum() > 0


def test_rows_never_overlap_in_a_short_window(tool):
    tops = []
    for row in range(tool.form.rowCount()):
        item = tool.form.itemAt(row, tool.form.ItemRole.FieldRole) or \
            tool.form.itemAt(row, tool.form.ItemRole.SpanningRole)
        if item is not None and item.widget() is not None and not item.widget().isHidden():
            g = item.widget().geometry()
            tops.append((g.top(), g.bottom()))
    tops.sort()
    assert len(tops) > ROWS
    assert all(prev[1] < cur[0] for prev, cur in zip(tops, tops[1:]))


def test_size_hint_covers_the_whole_form(tool):
    hint = tool.sizeHint()
    assert hint.height() >= tool.scroll_area.widget().sizeHint().height() + tool.run_btn.sizeHint().height()
    assert hint.height() > tool.height()


def test_window_grows_for_a_tool_within_the_screen(qapp):
    from PySide6.QtCore import QSize

    from cytoflowgui.main import MainWindow
    w = MainWindow(startup=False)
    w.resize(400, 300)
    screen = w.screen().availableGeometry().size()
    assert w.tool_window_size(QSize(600, 500)) == QSize(600, 500)
    assert w.tool_window_size(QSize(200, 100)) == QSize(400, 300)            # never shrinks
    big = w.tool_window_size(QSize(600, screen.height() * 3))
    assert big.width() == 600 and big.height() <= screen.height()
    w.close()
    w.deleteLater()


def test_wheel_scrolls_the_form_until_a_drop_down_is_clicked(tool):
    combo, bar = tool.combos[0], tool.scroll_area.verticalScrollBar()
    assert combo.focusPolicy() == Qt.FocusPolicy.StrongFocus and tool.spin.focusPolicy() == Qt.FocusPolicy.StrongFocus
    wheel(combo)
    assert combo.currentIndex() == 0 and bar.value() > 0
    value = bar.value()
    wheel(tool.spin, up=True)
    assert tool.spin.value() == 0 and bar.value() < value
    tool.activateWindow()
    combo.setFocus()
    QApplication.processEvents()
    if not combo.hasFocus():
        pytest.skip("no keyboard focus on this platform")
    wheel(combo)
    assert combo.currentIndex() == 1
