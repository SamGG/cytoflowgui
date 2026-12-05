"""The preferences dialog and the preferences that plugins pass to their scripts."""
import pytest

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication, QComboBox  # noqa: E402

from cytoflowgui.services.preferences import PREFERENCES, preference, set_preference  # noqa: E402
from cytoflowgui.services.settings import settings  # noqa: E402
from cytoflowgui.widgets import PreferencesDialog  # noqa: E402


def test_defaults_and_unknown_values():
    assert (preference("mfi_color_scale"), preference("mfi_color_scaling")) == ("Viridis", "1-99%")
    s = settings()
    s.setValue(PREFERENCES["mfi_color_scaling"].key, "other")
    s.sync()
    assert preference("mfi_color_scaling") == "1-99%"
    with pytest.raises(ValueError):
        set_preference("mfi_color_scale", "rainbow")


def test_dialog_has_tabs_and_saves_the_graph_preferences():
    QApplication.instance() or QApplication([])
    d = PreferencesDialog()
    assert [d.tabs.tabText(i) for i in range(d.tabs.count())] == ["General", "Engines", "Graphs", "AI"]
    assert d.tabs.widget(0).isAncestorOf(d.theme) and d.tabs.widget(1).isAncestorOf(d.rscript)
    scale, scaling = d.choices["mfi_color_scale"], d.choices["mfi_color_scaling"]
    assert isinstance(scale, QComboBox) and d.tabs.widget(2).isAncestorOf(scale)
    scale.setCurrentIndex(scale.findData("Blue-Red 3"))
    scaling.setCurrentIndex(scaling.findData("c_values"))
    d._save()
    assert (preference("mfi_color_scale"), preference("mfi_color_scaling")) == ("Blue-Red 3", "c_values")
    again = PreferencesDialog()
    assert again.choices["mfi_color_scale"].currentText() == "Blue-Red"
    assert again.choices["mfi_color_scaling"].currentText() == "c_values"
