import pytest

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication, QDialog

from cytoflowgui.services import scaffold
from cytoflowgui.services.settings import (DEFAULT_CATEGORY_ORDER, category_order, ordered_categories,
                                           plugins_dir, set_category_order)


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def test_ordered_categories():
    assert ordered_categories(["FCS", "Zeta", "FlowBunch", "Alpha"], ["FlowBunch", "FCS"]) == [
        "FlowBunch", "FCS", "Alpha", "Zeta"]                        # listed first, the others by name
    assert ordered_categories(["fcs", "FLOWBUNCH"], ["FlowBunch", "FCS"]) == ["FLOWBUNCH", "fcs"]   # no case
    assert ordered_categories(["FCS"], ["Gone", "FCS"]) == ["FCS"]  # a name of no category is ignored
    assert ordered_categories(["B", "A", "B"], []) == ["A", "B"]


def test_category_order_setting():
    assert category_order() == list(DEFAULT_CATEGORY_ORDER)        # nothing stored: the default
    set_category_order(["FCS", "Custom"])
    assert category_order() == ["FCS", "Custom"]
    set_category_order(["Only"])
    assert category_order() == ["Only"]                            # one name reads back as a list
    set_category_order(None)
    assert category_order() == list(DEFAULT_CATEGORY_ORDER)


def make(category, plugin_id):
    scaffold.create_plugin(scaffold.PluginSpec(plugin_id, plugin_id.title(), category, "t"), plugins_dir())


def titles(w):
    return [a.text() for a in w.menuBar().actions()]


def test_menu_bar_follows_the_order(app, monkeypatch):
    from cytoflowgui import main
    for category, pid in (("FCS", "fcs_tool"), ("FlowBunch", "fb_tool"), ("Alpha", "alpha_tool")):
        make(category, pid)
    w = main.MainWindow(startup=False)
    assert titles(w) == ["&Workspace", "FlowBunch", "FCS", "Alpha", "?"]   # the default, then by name
    set_category_order(["Alpha", "FCS"])
    w.build_tools_menu()
    assert titles(w) == ["&Workspace", "Alpha", "FCS", "FlowBunch", "?"]
    # the dialog: shows the current order, stores what is dragged, Reset goes back to the default
    stored = []

    class Fake:
        def __init__(self, categories, parent):
            self.categories = list(categories)

        def exec(self):
            return QDialog.DialogCode.Accepted

        def result_order(self):
            return ["FlowBunch", "Alpha", "FCS"]

    monkeypatch.setattr(main, "CategoryOrderDialog", Fake)
    w.order_menus()
    assert titles(w) == ["&Workspace", "FlowBunch", "Alpha", "FCS", "?"] and category_order()[0] == "FlowBunch"


def test_order_dialog(app):
    from cytoflowgui.widgets import CategoryOrderDialog
    set_category_order(["FCS", "Old", "FlowBunch"])
    d = CategoryOrderDialog(["FlowBunch", "FCS", "Custom"])
    assert d.shown() == ["FCS", "FlowBunch", "Custom"]
    item = d.list.takeItem(2)                                      # Custom first
    d.list.insertItem(0, item)
    assert d.result_order() == ["Custom", "FCS", "FlowBunch", "Old"]   # a name not installed keeps its place
    d.restore_default()
    assert d.shown() == ["FlowBunch", "FCS", "Custom"] and d.result_order() is None
