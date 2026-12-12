"""The preferences dialog: General and AI. The colour scales of the graphs are options of the workspace
(test_wsoptions.py), and the Rscript executable is chosen in ? > Check setup…."""
import pytest

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication  # noqa: E402

from cytoflowgui.services.preferences import PREFERENCES  # noqa: E402
from cytoflowgui.services.settings import settings  # noqa: E402
from cytoflowgui.widgets import PreferencesDialog  # noqa: E402


def test_no_preference_is_defined():
    assert PREFERENCES == {}


def test_dialog_has_general_and_ai_only():
    QApplication.instance() or QApplication([])
    d = PreferencesDialog()
    assert [d.tabs.tabText(i) for i in range(d.tabs.count())] == ["General", "AI"]
    assert d.tabs.widget(0).isAncestorOf(d.theme) and not hasattr(d, "rscript")
    s = settings()
    s.setValue("R/rscript", "C:/R/bin/Rscript.exe")
    s.sync()
    d._save()                                                   # the R setting is no longer touched
    assert settings().value("R/rscript") == "C:/R/bin/Rscript.exe"
