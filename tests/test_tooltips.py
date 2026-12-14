import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QHelpEvent, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QApplication, QListView, QMenu, QPushButton, QToolTip

from cytoflowgui import tooltips
from cytoflowgui.tooltips import WIDTH, TooltipWrapper, tooltip_of, wrap_tooltip

LONG = " ".join(f"word{i}" for i in range(60))                # about 400 characters


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def test_wrap_tooltip():
    wrapped = wrap_tooltip(LONG)
    assert wrapped.replace("\n", " ") == LONG and all(len(line) <= WIDTH for line in wrapped.split("\n"))
    assert len(wrapped.split("\n")) == 4
    assert wrap_tooltip("short") == "short" and wrap_tooltip("") == ""
    two = "first line\n" + LONG                                # line breaks kept
    assert wrap_tooltip(two).split("\n")[0] == "first line"
    path = "C:/" + "a" * 150 + "/file.fcs"                     # a long path stays whole
    assert path in wrap_tooltip("Folder: " + path).split("\n")
    rich = "<b>bold</b> " + LONG                               # rich text: Qt wraps it
    assert wrap_tooltip(rich) == rich


def help_event(widget, pos=QPoint(5, 5)):
    return QHelpEvent(QEvent.Type.ToolTip, pos, widget.mapToGlobal(pos))


def test_a_widget_shows_its_long_tooltip_wrapped(app, monkeypatch):
    shown = []
    monkeypatch.setattr(QToolTip, "showText", lambda pos, text, w=None: shown.append(text))
    f = TooltipWrapper()
    b = QPushButton("x")
    b.setToolTip(LONG)
    assert f.eventFilter(b, help_event(b)) and shown == [wrap_tooltip(LONG)]
    b.setToolTip("short")
    assert not f.eventFilter(b, help_event(b)) and len(shown) == 1    # left to Qt
    assert not f.eventFilter(b, QEvent(QEvent.Type.Enter))


def test_menu_items_and_list_items(app):
    menu = QMenu()
    menu.setToolTipsVisible(True)
    a = menu.addAction("Tool")
    a.setToolTip(LONG)
    menu.resize(menu.sizeHint())
    pos = menu.actionGeometry(a).center()
    assert tooltip_of(menu, pos) == LONG
    menu.setToolTipsVisible(False)
    assert tooltip_of(menu, pos) == ""                         # Qt would show none
    view = QListView()
    model = QStandardItemModel()
    item = QStandardItem("step")
    item.setData(LONG, Qt.ItemDataRole.ToolTipRole)
    model.appendRow(item)
    view.setModel(model)
    view.resize(200, 100)
    pos = view.visualRect(model.index(0, 0)).center()
    assert tooltip_of(view.viewport(), pos) == LONG


def test_installed_on_the_application(app):
    wrapper = tooltips.install(app)
    try:
        assert wrapper.parent() is app
    finally:
        app.removeEventFilter(wrapper)
