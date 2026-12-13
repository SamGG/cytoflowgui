"""The options of a workspace (Workspace > Workspace options): storage, the dialog, and the copy given to a run.
No R is needed."""
import json
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QObject, Signal  # noqa: E402
from PySide6.QtGui import QGuiApplication  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from cytoflowgui.manifest import read_manifest  # noqa: E402
from cytoflowgui.services import wsoptions  # noqa: E402
from cytoflowgui.services.runmanager import RunManager  # noqa: E402
from cytoflowgui.services.settings import settings  # noqa: E402
from cytoflowgui.services.workspace import Workspace  # noqa: E402
from cytoflowgui.workspace_options_ui import WorkspaceOptionsDialog  # noqa: E402
from helpers import make_plugin  # noqa: E402


@pytest.fixture
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def ws(tmp_path):
    w = Workspace.create(tmp_path / "ws")
    yield w
    w.close()


# ---- storage
def test_defaults_and_invalid_values(ws):
    opts = wsoptions.load(ws)
    assert opts == wsoptions.defaults()
    assert opts["mfi_color_scale"] == "Viridis" and opts["freq_color_scaling"] == "1-99%"
    assert opts["density_contours"] is False and opts["markers_order"] == []
    wsoptions.options_file(ws).write_text(json.dumps({
        "mfi_color_scale": "rainbow", "freq_color_scaling": "c_values", "density_contours": "yes",
        "markers_order": ["CD3", " ", "cd3", "CD4"], "marker_color_scale": "RdBu",
        "mfi_color_scaling": "min-max"}), encoding="utf-8")
    opts = wsoptions.load(ws)
    assert opts["mfi_color_scale"] == "Viridis"                 # unknown palette
    assert opts["mfi_color_scaling"] == "min-max"
    assert opts["freq_color_scaling"] == "1-99%"                 # c_values is for the MFI only
    assert opts["density_contours"] is False and opts["marker_color_scale"] == "RdBu"
    assert opts["markers_order"] == ["CD3", "cd3", "CD4"]       # empty names dropped
    wsoptions.options_file(ws).write_text("{broken", encoding="utf-8")
    assert wsoptions.load(ws) == wsoptions.defaults()


def test_save_writes_atomically_and_reads_back(ws):
    saved = wsoptions.save(ws, {"freq_color_scale": "Mako", "freq_color_scaling": "0-max",
                                "density_contours": True, "markers_order": ["CD8", "CD4"]})
    assert saved["freq_color_scaling"] == "0-max" and saved["markers_order"] == ["CD8", "CD4"]
    data = json.loads(wsoptions.options_file(ws).read_text(encoding="utf-8"))
    assert data["schema"] == 1 and data["density_contours"] is True
    assert not list(ws.marker_dir.glob("*.tmp"))
    assert wsoptions.option(ws, "freq_color_scale") == "Mako"
    assert wsoptions.option(None, "freq_color_scale") == "Viridis"


def test_a_read_only_workspace_is_not_changed(tmp_path):
    Workspace.create(tmp_path / "ro").close()
    ro = Workspace.open(tmp_path / "ro", read_only=True)
    with pytest.raises(PermissionError):
        wsoptions.save(ro, {"mfi_color_scale": "Mako"})
    assert not wsoptions.options_file(ro).exists()


def test_a_new_workspace_starts_from_the_old_preferences(ws):
    s = settings()
    s.setValue("graphs/mfi_color_scale", "Blue-Red 3")
    s.setValue("graphs/mfi_color_scaling", "c_values")
    s.sync()
    opts = wsoptions.load(ws)
    assert (opts["mfi_color_scale"], opts["mfi_color_scaling"]) == ("Blue-Red 3", "c_values")
    wsoptions.save(ws, {"mfi_color_scale": "Mako"})             # once saved, the file wins
    assert wsoptions.load(ws)["mfi_color_scaling"] == "1-99%"


# ---- markers
def _panel(step_dir: Path, antigens, name="demo"):
    """A <name>-meta.json with a panel, in the data folder of a step."""
    data = step_dir / "data"
    data.mkdir(parents=True)
    vec = lambda values: {"type": "character", "values": values}       # noqa: E731
    doc = {"format": "cytoElements flowBunch", "version": 2, "name": name, "slots": {
        "panel": {"type": "data.frame", "nrow": len(antigens), "columns": [
            {"name": "fcs_colname", **vec([f"ch{i}" for i in range(len(antigens))])},
            {"name": "antigen", **vec(antigens)}]}}}
    (data / f"{name}-meta.json").write_text(json.dumps(doc), encoding="utf-8")


def test_scan_lists_the_markers_of_the_steps(ws):
    _panel(ws.root / "AAAAAAA_create", ["CD3", "CD4", None])
    _panel(ws.root / "AAAAAAB_umap", ["cd4", "CD8"])
    _panel(ws.root / "not_a_step", ["CD99"])
    (ws.root / "AAAAAAC_failed").mkdir()                       # no data folder
    assert wsoptions.scan_markers(ws) == ["CD3", "CD4", "ch2", "CD8"]


def test_merge_scan_keeps_the_order_and_tells_what_is_missing():
    merged, missing = wsoptions.merge_scan(["CD8", "CD45", "CD3"], ["CD3", "cd8", "CD4"])
    assert merged == ["CD8", "CD45", "CD3", "CD4"] and missing == {"CD45"}


def test_paste_orders_as_the_clipboard():
    order = ["A", "B", "C", "D"]
    pasted = wsoptions.split_markers("d\tB\nX;  c ,y\nB")
    assert pasted == ["d", "B", "X", "c", "y"]
    once = wsoptions.paste_order(order, pasted)
    assert once == ["D", "B", "C", "A", "X", "y"]               # listed first, others, then the new ones
    twice = wsoptions.paste_order(once, pasted)
    assert twice == ["D", "B", "X", "C", "y", "A"]              # the clipboard order, then the others


# ---- the dialog
def test_the_dialog_has_its_tabs_and_saves(qapp, ws):
    d = WorkspaceOptionsDialog(ws)
    assert [d.tabs.tabText(i) for i in range(d.tabs.count())] == ["Heatmaps", "Density plot", "Markers"]
    heat, dens, mark = (d.tabs.widget(i) for i in range(3))
    for name in ("mfi_color_scale", "mfi_color_scaling", "freq_color_scale", "freq_color_scaling"):
        assert heat.isAncestorOf(d.combos[name])
    assert [d.combos["freq_color_scaling"].itemData(i) for i in range(2)] == ["1-99%", "0-max"]
    assert dens.isAncestorOf(d.combos["density_color_scale"]) and dens.isAncestorOf(d.contours)
    assert d.contours.text() == "Draw contour lines with density of dimension reduced map"
    assert mark.isAncestorOf(d.combos["marker_color_scale"]) and mark.isAncestorOf(d.markers)
    assert d.markers.markers() == []                            # filled by Scan only
    d.combos["freq_color_scale"].setCurrentIndex(d.combos["freq_color_scale"].findData("Mako"))
    d.contours.setChecked(True)
    d.markers.set_markers(["CD8", "CD3"])
    d._save()
    opts = wsoptions.load(ws)
    assert opts["freq_color_scale"] == "Mako" and opts["density_contours"] is True
    assert opts["markers_order"] == ["CD8", "CD3"]
    again = WorkspaceOptionsDialog(ws)
    assert again.contours.isChecked() and again.markers.markers() == ["CD8", "CD3"]


def test_the_marker_list_scan_copy_paste_and_move(qapp, ws):
    _panel(ws.root / "AAAAAAA_create", ["CD3", "CD4"])
    wsoptions.save(ws, {"markers_order": ["CD45", "CD3"]})
    d = WorkspaceOptionsDialog(ws)                              # kept: the list belongs to the dialog
    m = d.markers
    assert m.markers() == ["CD45", "CD3"]
    m.scan()
    assert m.markers() == ["CD45", "CD3", "CD4"] and m.missing == {"CD45"}
    assert m.list.item(0).toolTip().startswith("Not found")
    m.copy()
    assert QGuiApplication.clipboard().text() == "CD45\tCD3\tCD4"
    QGuiApplication.clipboard().setText("cd4, CD8")
    m.paste()
    assert m.markers() == ["CD4", "CD45", "CD3", "CD8"]
    m.paste()
    assert m.markers() == ["CD4", "CD8", "CD45", "CD3"]
    m.list.setCurrentRow(3)
    m._move("top")
    assert m.markers()[0] == "CD3" and m.list.currentRow() == 0
    m._move("down")
    assert m.markers()[:2] == ["CD4", "CD3"]
    m._move("up")
    assert m.markers()[0] == "CD3"


def test_the_dialog_of_a_read_only_workspace_cannot_save(qapp, tmp_path):
    Workspace.create(tmp_path / "ro").close()
    ro = Workspace.open(tmp_path / "ro", read_only=True)
    d = WorkspaceOptionsDialog(ro)
    assert not d.ok_btn.isEnabled() and not d.tabs.widget(0).isEnabled()


def test_the_menu_item_needs_a_workspace(qapp, ws):
    from cytoflowgui.main import MainWindow
    w = MainWindow(startup=False)
    assert w.options_act.text() == "Workspace options…" and not w.options_act.isEnabled()
    w.workspace = ws
    w._refresh_workspace_ui()
    assert w.options_act.isEnabled()
    w.workspace = None
    w.close()


# ---- the copy given to a run
class _Runner(QObject):
    output = Signal(str)
    finished = Signal(int)

    def start(self, *args, **kwargs):
        pass

    def cancel(self):
        self.finished.emit(-1)

    def wait(self, msecs=5000):
        return True


def test_a_run_gets_a_copy_of_the_options(qapp, tmp_path):
    manifest = read_manifest(make_plugin(tmp_path / "plugins", "demo"))
    Workspace.create(tmp_path / "w2").close()
    ws = Workspace.open(tmp_path / "w2")
    wsoptions.save(ws, {"density_contours": True, "markers_order": ["CD3"]})
    rm = RunManager()
    rm.runner_factory = lambda parent: _Runner(parent)
    rm.set_workspace(ws)
    step = rm.start("Rscript", manifest, {})
    d = rm.registry.step_dir(step)
    cfg = json.loads((d / "run_parameters.json").read_text(encoding="utf-8"))
    assert cfg["workspace_options"] == (d / "workspace_options.json").as_posix()
    copy = json.loads((d / "workspace_options.json").read_text(encoding="utf-8"))
    assert copy["density_contours"] is True and copy["markers_order"] == ["CD3"]
    wsoptions.save(ws, {"density_contours": False})             # the step keeps what it used
    assert json.loads((d / "workspace_options.json").read_text(encoding="utf-8"))["density_contours"] is True
    rm.shutdown()
    ws.close()
