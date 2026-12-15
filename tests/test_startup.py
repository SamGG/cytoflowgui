"""Startup: a first start (setup never completed or no usable plugin) only shows a guide to the first steps;
once ready, the last workspace is reopened (else the chooser) and the daily update check starts."""
import pytest

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication, QDialog

from cytoflowgui.services import scaffold
from cytoflowgui.services.settings import plugins_dir, settings


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def calls(monkeypatch):
    """Records the dialogs and checks the startup might open."""
    from cytoflowgui import main
    seen = []

    class FakeSetup:
        def __init__(self, parent):
            pass

        def exec(self):
            seen.append("setup")
            settings().setValue("setup/completed", "1")
            return QDialog.DialogCode.Accepted

    monkeypatch.setattr(main, "SetupDialog", FakeSetup)
    monkeypatch.setattr(main.MainWindow, "open_updates", lambda self, result=None: seen.append("updates"))
    monkeypatch.setattr(main, "reopen_last", lambda parent: seen.append("reopen_last"))
    monkeypatch.setattr(main, "choose_workspace", lambda parent: seen.append("choose_workspace"))
    monkeypatch.setattr(main.MainWindow, "_background_check", lambda self: seen.append("background_check"))
    return seen


def window():
    from cytoflowgui.main import MainWindow
    return MainWindow(startup=False)


def add_plugin():
    scaffold.create_plugin(scaffold.PluginSpec("demo_tool", "Demo", "FCS", "t"), plugins_dir())


def guide(w):
    c = w.centralWidget()
    return c.text() if c.objectName() == "first_steps" else None


def ticks(w) -> int:
    return guide(w).count("&#10003;")


def test_first_start_shows_only_the_guide(app, calls):
    w = window()
    w._startup()
    assert calls == []                                      # no dialog, no workspace, no update check
    text = guide(w)
    assert "Check setup" in text and "Check for updates" in text and "New workspace" in text
    assert ticks(w) == 0


def test_setup_done_but_no_plugin(app, calls):
    settings().setValue("setup/completed", "1")
    w = window()
    w._startup()
    assert calls == [] and ticks(w) == 1 and "&#10003; <b>? &gt; Check setup" in guide(w)


def test_plugins_but_setup_not_done(app, calls):
    add_plugin()
    w = window()
    w._startup()
    assert calls == [] and ticks(w) == 1 and "&#10003; <b>? &gt; Check for updates" in guide(w)


def test_ready_reopens_the_workspace_and_checks_updates(app, calls):
    settings().setValue("setup/completed", "1")
    add_plugin()
    w = window()
    w._startup()
    assert calls == ["reopen_last", "choose_workspace", "background_check"]   # nothing to reopen: the chooser
    assert guide(w) is None


def test_the_guide_follows_the_steps_then_leaves_the_workspace_to_the_user(app, calls):
    w = window()
    w._startup()
    w.check_setup()
    assert calls == ["setup"] and ticks(w) == 1
    add_plugin()
    w.open_updates()                                        # mocked: the refresh is done by the real one
    w._refresh_guide()
    assert guide(w) is None
    assert w.centralWidget().text() == "Open or create a workspace (Workspace menu)."
    assert "choose_workspace" not in calls and "reopen_last" not in calls


def test_the_real_updates_dialog_refreshes_the_guide(app, monkeypatch):
    from cytoflowgui import main

    class FakeUpdates:
        def __init__(self, parent, result=None):
            self.installed_any, self.restart = True, None

        def exec(self):
            add_plugin()

    monkeypatch.setattr(main, "UpdateDialog", FakeUpdates)
    settings().setValue("setup/completed", "1")
    w = window()
    w.show_no_workspace()
    assert ticks(w) == 1
    w.open_updates()
    assert guide(w) is None and "Open or create a workspace" in w.centralWidget().text()


def test_closing_a_workspace_shows_the_guide_when_not_ready(app, calls, tmp_path):
    from cytoflowgui.services.workspace import Workspace
    w = window()
    w.set_workspace(Workspace.create(tmp_path / "ws"))
    assert guide(w) is None
    w.close_workspace()
    assert guide(w) is not None
