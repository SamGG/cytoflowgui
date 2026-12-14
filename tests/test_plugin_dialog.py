import pytest

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication

from cytoflowgui.services import scaffold
from cytoflowgui.services.settings import plugins_dir


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


def test_dialog_follows_the_name_until_the_id_is_typed(app):
    from cytoflowgui.plugin_dialog import NewPluginDialog
    d = NewPluginDialog()
    assert not d.ok.isEnabled() and d.problem.text()
    d.name.setText("My new tool")
    assert d.id.text() == "my_new_tool"
    d.id.setText("custom_id")
    d.id.textEdited.emit("custom_id")                       # a user edit, not a program change
    d.name.setText("Another name")
    assert d.id.text() == "custom_id"


def test_dialog_checks_the_answers_and_builds_the_spec(app):
    from cytoflowgui.plugin_dialog import NewPluginDialog
    d = NewPluginDialog()
    d.name.setText("My tool")
    d.tooltip.setText("Does a thing.")
    assert d.ok.isEnabled() and d.problem.text() == ""
    d.input.setCurrentIndex(d.input.findData("fcs_dir"))
    assert d.spec() == scaffold.PluginSpec("my_tool", "My tool", "Custom", "Does a thing.", "fcs_dir")
    d.id.setText("Bad Id")
    assert not d.ok.isEnabled() and "id" in d.problem.text().lower()
    d.id.setText("my_tool")
    (plugins_dir() / "my_tool").mkdir()                     # taken after the dialog opened: refused at once
    d.tooltip.setText("Does a thing!")
    assert not d.ok.isEnabled() and "already exists" in d.problem.text()


def test_dialog_lists_the_existing_categories(app):
    from cytoflowgui.plugin_dialog import NewPluginDialog
    scaffold.create_plugin(scaffold.PluginSpec("first", "First", "Zeta", "t"), plugins_dir())
    d = NewPluginDialog()
    assert [d.category.itemText(i) for i in range(d.category.count())] == ["Zeta"]
    d.name.setText("Second")
    d.tooltip.setText("t")
    assert d.id.text() == "second" and d.ok.isEnabled()
    d.id.setText("first")
    assert not d.ok.isEnabled()


def test_plugins_submenu_in_the_help_menu(app):
    from cytoflowgui.main import MainWindow
    w = MainWindow(startup=False)
    assert [a.text() for a in w.menuBar().actions()] == ["&Workspace", "?"]
    help_menu = w.menuBar().actions()[-1].menu()
    plugins = next(a for a in help_menu.actions() if a.text() == "Plugins").menu()
    assert [a.text() for a in plugins.actions() if not a.isSeparator()] == [
        "Reload plugins", "Open plugins folder", "Create a plugin…", "Order of the menus…",
        "Keep a knit-ready script in each step"]
    assert [a.text() for a in help_menu.actions()] == [
        "Check for updates…", "Check setup…", "Preferences…", "Plugins", "About"]


def test_keep_script_checkbox_is_remembered(app):
    from cytoflowgui.main import MainWindow
    from cytoflowgui.services.settings import keep_script
    w = MainWindow(startup=False)
    assert w.keep_script_act.isCheckable() and not w.keep_script_act.isChecked()
    assert w.runs.keep_script is False and keep_script() is False
    w.keep_script_act.setChecked(True)
    assert w.runs.keep_script is True and keep_script() is True
    again = MainWindow(startup=False)                     # next session: still on
    assert again.keep_script_act.isChecked() and again.runs.keep_script is True
    again.keep_script_act.setChecked(False)
    assert again.runs.keep_script is False and keep_script() is False


def test_created_plugin_appears_in_its_category_menu(app, monkeypatch):
    from cytoflowgui import main
    w = main.MainWindow(startup=False)
    folder = scaffold.create_plugin(scaffold.PluginSpec("demo_tool", "Demo tool", "Custom", "t"), plugins_dir())
    monkeypatch.setattr(main, "create_plugin_flow", lambda parent: folder)
    monkeypatch.setattr(main.QMessageBox, "exec", lambda self: 0)           # the information box
    w.create_plugin()
    sub = next(m for m in w.tool_menus if m.title() == "Custom")
    assert [a.text() for a in sub.actions()] == ["Demo tool"] and sub.actions()[0].isEnabled()


def test_steps_panel_opens_as_its_own_window_and_remembers_its_place(app):
    from cytoflowgui.main import MainWindow
    from cytoflowgui.services.settings import settings
    w = MainWindow(startup=False)
    w.show()                                          # a window that is on screen
    w.panel_act.setEnabled(True)                           # it is enabled once a workspace is open
    assert not w.steps_panel.isVisible()
    w.panel_act.trigger()                                  # the menu item
    assert w.steps_panel.isVisible() and w.steps_panel.isFloating()
    w.steps_panel.resize(900, 530)
    w.panel_act.trigger()                                  # hidden: where it is now is remembered
    assert not w.steps_panel.isVisible() and settings().value("ui/steps_panel_rect")
    again = MainWindow(startup=False)                      # next session
    again.show()                                          # a window that is on screen
    again.panel_act.setEnabled(True)
    again.panel_act.trigger()
    assert again.steps_panel.isFloating() and again.steps_panel.size().toTuple() == (900, 530)
    again.steps_panel.setFloating(False)                   # docked back by the user: remembered
    assert settings().value("ui/steps_panel_floating") == "0"
    third = MainWindow(startup=False)
    third.show()                                          # a window that is on screen
    third.panel_act.setEnabled(True)
    third.panel_act.trigger()
    assert not third.steps_panel.isFloating()
