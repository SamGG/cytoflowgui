"""The 'Edit flowBunch metadata' plugin of the plugins repository: its form and its script must agree.
The drafts are handled like in 'Validate flowBunch design'. No R is needed."""
import importlib.util
import re
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[2] / "cytoflowplugins" / "plugins" / "flowbunch_edit_metadata"

pytestmark = pytest.mark.skipif(not PLUGIN.is_dir(), reason="the plugins repository is not next to this one")


def _load():
    spec = importlib.util.spec_from_file_location("fbeditmeta_gui", PLUGIN / "gui.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def tool():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from cytoflowgui.api import ToolContext
    from cytoflowgui.manifest import read_manifest
    QApplication.instance() or QApplication([])
    return _load().FlowBunchEditMetadataTool(read_manifest(PLUGIN), ToolContext(lambda: None, None))


def test_manifest_is_valid():
    pytest.importorskip("PySide6")
    from cytoflowgui.manifest import read_manifest
    m = read_manifest(PLUGIN)
    assert m.error is None and not m.user
    assert [(i.param, i.folder, i.lineage) for i in m.inputs] == [
        ("flowbunch_dir", True, True), ("meta_file", False, False)]
    assert {"cytoElements", "knitr", "jsonlite"} <= set(m.requires_r)


@pytest.mark.parametrize("plugin", ["flowbunch_edit_metadata", "flowbunch_annotate_pheno"])
def test_the_integrity_rules_are_shared(plugin):
    """Both scripts apply the rules of cytoElements, and keep the cells of the input flowBunch."""
    rmd = (PLUGIN.parent / plugin / "script.Rmd").read_text(encoding="utf-8")
    assert "fb_meta_restore(fb0, meta_path)" in rmd and "fb_write(fb1, write_exprs = TRUE)" in rmd
    assert 'c("pheno", "panel", "transformation", "FCS files", "other")' in rmd


def test_parameters_round_trip(tool, tmp_path):
    (tmp_path / "one-flowBunch.rds").write_bytes(b"")
    tool.flowbunch_dir.edit.setText(str(tmp_path))
    assert tool.validate() is None                                   # the edited file is optional
    p = tool.collect_parameters()
    assert set(p) == {"flowbunch_dir", "meta_file", "draft"} and p["meta_file"] is None
    p["meta_file"] = str(tmp_path / "copy.xlsx")
    assert tool.apply_parameters(p) == [f"Edited metadata file not found: {tmp_path / 'copy.xlsx'}"]
    assert tool.collect_parameters()["meta_file"] == str((tmp_path / "copy.xlsx").resolve())


def test_every_parameter_of_the_form_is_used_by_the_script(tool, tmp_path):
    (tmp_path / "one-flowBunch.rds").write_bytes(b"")
    tool.flowbunch_dir.edit.setText(str(tmp_path))
    rmd = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    used = set(re.findall(r"cfg\$(\w+)", rmd))
    assert set(tool.collect_parameters()) <= used
    assert {"data_dir", "helpers_dir"} <= used
    assert 'source(file.path(cfg$helpers_dir, "helpers.R"), local = TRUE)' in rmd
    assert 'child = file.path(cfg$helpers_dir, "footer.Rmd")' in rmd
    assert re.search(r'params:\s*\n\s+params_file: ""', rmd)


def test_a_new_draft_is_kept_for_this_tool_and_used(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QApplication, QInputDialog
    from cytoflowgui.api import ToolContext
    from cytoflowgui.manifest import read_manifest
    from cytoflowgui.services.runmanager import RunManager
    from cytoflowgui.services.workspace import Workspace
    from helpers import make_step
    QApplication.instance() or QApplication([])
    Workspace.create(tmp_path / "ws")
    ws = Workspace.open(tmp_path / "ws")
    rm = RunManager()
    rm.set_workspace(ws)
    try:
        step = make_step(rm.registry, "create", {"demo-flowBunch.rds": "snapshot", "demo-meta.xlsx": "original"})
        monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("first", True))
        monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: True)
        tool = _load().FlowBunchEditMetadataTool(read_manifest(PLUGIN), ToolContext(lambda: rm.registry.ws, rm))
        tool.flowbunch_dir.edit.setText(str(rm.registry.step_dir(step) / "data"))
        tool.new_draft()
        copy = ws.root / ".cytoflow" / "drafts" / "flowbunch_edit_metadata" / step.id / "first" / "demo-meta.xlsx"
        assert copy.read_text(encoding="utf-8") == "original"
        assert Path(tool.meta_file.path()) == copy and tool.label_edit.text() == "edit_first"
        assert tool.collect_parameters()["draft"] == "first" and tool.validate() is None
    finally:
        rm.set_workspace(None)
        rm.shutdown()
        ws.close()
