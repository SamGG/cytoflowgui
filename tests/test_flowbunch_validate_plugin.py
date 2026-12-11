"""The 'Validate flowBunch design' plugin of the plugins repository: its form and its script must agree.
No R is needed."""
import importlib.util
import re
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[2] / "cytoflowplugins" / "plugins" / "flowbunch_validate"

pytestmark = pytest.mark.skipif(not PLUGIN.is_dir(), reason="the plugins repository is not next to this one")


def _load():
    spec = importlib.util.spec_from_file_location("fbvalidate_gui", PLUGIN / "gui.py")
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
    return _load().FlowBunchValidateTool(read_manifest(PLUGIN), ToolContext(lambda: None, None))


def test_manifest_is_valid():
    pytest.importorskip("PySide6")
    from cytoflowgui.manifest import read_manifest
    m = read_manifest(PLUGIN)
    assert m.error is None and not m.user
    assert [(i.param, i.folder, i.lineage) for i in m.inputs] == [
        ("flowbunch_dir", True, True), ("meta_file", False, False)]
    assert {"cytoElements", "ggplot2", "knitr", "jsonlite"} <= set(m.requires_r)


def test_flowbunch_names_ignore_temporary_and_lock_files(tmp_path):
    names = _load().flowbunch_names
    for f in ("a-flowBunch.rds", "a-meta.xlsx", "old-fcsBunch.RData", "~$b-flowBunch.rds", ".fb-rds-1.rds"):
        (tmp_path / f).write_bytes(b"")
    (tmp_path / "sub-flowBunch.rds").mkdir()                       # a folder is not a snapshot
    assert names(tmp_path) == ["a", "old"]


def test_form_checks_the_folder_and_the_file(tool, tmp_path):
    assert "Select the folder" in tool.validate()
    tool.flowbunch_dir.edit.setText(str(tmp_path))
    assert "No flowBunch (<name>-meta.json)" in tool.validate()
    (tmp_path / "one-flowBunch.rds").write_bytes(b"")
    assert tool.validate() is None                                   # the edited file is optional
    (tmp_path / "two-flowBunch.rds").write_bytes(b"")
    assert "Several flowBunches" in tool.validate()
    (tmp_path / "two-flowBunch.rds").unlink()
    tool.meta_file.edit.setText(str(tmp_path / "nope.xlsx"))
    assert "does not exist" in tool.validate()
    (tmp_path / "copy.csv").write_text("a", encoding="utf-8")
    tool.meta_file.edit.setText(str(tmp_path / "copy.csv"))
    assert ".xlsx" in tool.validate()
    (tmp_path / "copy.xlsx").write_bytes(b"")
    tool.meta_file.edit.setText(str(tmp_path / "copy.xlsx"))
    assert tool.validate() is None


def test_parameters_round_trip(tool, tmp_path):
    (tmp_path / "one-flowBunch.rds").write_bytes(b"")
    tool.flowbunch_dir.edit.setText(str(tmp_path))
    p = tool.collect_parameters()
    assert p["meta_file"] is None and p["require_batch"] and p["require_condition"]
    assert not p["require_ref_file"] and not p["require_ref_batch"]
    assert p["min_files"] == 2 and p["count_ratio"] == 3.0
    p.update(meta_file=str(tmp_path / "copy.xlsx"), require_ref_file=True, require_batch=False,
             min_files=4, count_ratio=5.5)
    assert tool.apply_parameters(p) == [f"Edited metadata file not found: {tmp_path / 'copy.xlsx'}"]
    back = tool.collect_parameters()
    assert back["require_ref_file"] and not back["require_batch"]
    assert back["min_files"] == 4 and back["count_ratio"] == 5.5
    assert back["meta_file"] == str((tmp_path / "copy.xlsx").resolve())


def test_every_parameter_of_the_form_is_used_by_the_script(tool, tmp_path):
    (tmp_path / "one-flowBunch.rds").write_bytes(b"")
    tool.flowbunch_dir.edit.setText(str(tmp_path))
    rmd = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    used = set(re.findall(r"cfg\$(\w+)", rmd))
    assert set(tool.collect_parameters()) <= used
    # the script uses the context given by the core, and the shared helpers and footer
    assert {"data_dir", "helpers_dir"} <= used
    assert 'source(file.path(cfg$helpers_dir, "helpers.R"), local = TRUE)' in rmd
    assert 'child = file.path(cfg$helpers_dir, "footer.Rmd")' in rmd
    assert re.search(r'params:\s*\n\s+params_file: ""', rmd)


# ---- drafts: a copy of the metadata to edit, kept in the workspace -------------------------------
@pytest.fixture
def ws_tool(tmp_path, monkeypatch):
    """The tool in a workspace holding a step that created a flowBunch."""
    pytest.importorskip("PySide6")
    from PySide6.QtGui import QDesktopServices
    from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox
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
    step = make_step(rm.registry, "create", {"demo-flowBunch.rds": "snapshot", "demo-meta.xlsx": "original"})
    answers = {"name": ("first", True), "yes": True}
    opened = []
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: answers["name"])
    monkeypatch.setattr(QDesktopServices, "openUrl", lambda url: opened.append(url.toLocalFile()) or True)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: (
        QMessageBox.StandardButton.Yes if answers["yes"] else QMessageBox.StandardButton.No))
    tool = _load().FlowBunchValidateTool(read_manifest(PLUGIN), ToolContext(lambda: rm.registry.ws, rm))
    tool.flowbunch_dir.edit.setText(str(rm.registry.step_dir(step) / "data"))
    yield tool, ws, step, answers, opened
    rm.set_workspace(None)
    rm.shutdown()
    ws.close()


def test_new_draft_copies_the_metadata_outside_the_steps_and_opens_it(ws_tool):
    tool, ws, step, _, opened = ws_tool
    assert tool.new_btn.isEnabled() and not tool.open_btn.isEnabled()
    tool.new_draft()
    folder = ws.root / ".cytoflow" / "drafts" / "flowbunch_validate" / step.id / "first"
    copy = folder / "demo-meta.xlsx"
    assert copy.read_text(encoding="utf-8") == "original"
    assert Path(tool.meta_file.path()) == copy and [Path(o) for o in opened] == [copy]   # Qt gives '/'
    assert tool.draft_combo.currentText() == "first" and tool.open_btn.isEnabled()
    assert tool.label_edit.text() == "validate_first"
    assert tool.collect_parameters()["draft"] == "first"
    original = ws.root / step.folder / "data" / "demo-meta.xlsx"
    assert original.read_text(encoding="utf-8") == "original"           # the step is untouched
    assert tool.validate() is None


def test_two_drafts_of_one_flowbunch_and_switching_between_them(ws_tool):
    tool, ws, step, answers, _ = ws_tool
    tool.new_draft()
    answers["name"] = ("second", True)
    tool.new_draft()
    assert [tool.draft_combo.itemText(i) for i in range(tool.draft_combo.count())] == [
        "(none: use the flowBunch metadata)", "first", "second"]
    assert tool.draft_combo.currentText() == "second" and Path(tool.meta_file.path()).parent.name == "second"
    tool.draft_combo.setCurrentIndex(1)
    tool._draft_chosen()
    assert Path(tool.meta_file.path()).parent.name == "first" and tool.collect_parameters()["draft"] == "first"
    tool.meta_file.edit.setText(str(ws.root / "elsewhere.xlsx"))          # a file typed by hand: no draft
    assert tool.draft_combo.currentIndex() == 0 and tool.collect_parameters()["draft"] is None


def test_the_draft_is_selected_again_on_rerun(ws_tool):
    tool, ws, step, answers, _ = ws_tool
    tool.new_draft()
    params = tool.collect_parameters()
    tool.meta_file.edit.clear()
    assert tool.apply_parameters(params) == []
    assert tool.draft_combo.currentText() == "first" and tool.collect_parameters()["draft"] == "first"


def test_restart_and_delete(ws_tool):
    tool, ws, step, answers, opened = ws_tool
    tool.new_draft()
    copy = Path(tool.meta_file.path())
    copy.write_text("my edits", encoding="utf-8")
    (ws.root / step.folder / "data" / "demo-meta.xlsx").write_text("changed", encoding="utf-8")
    tool._update_draft_buttons(tool._source())
    assert "changed since" in tool.draft_note.text()
    tool.restart_draft()
    assert copy.read_text(encoding="utf-8") == "changed" and tool.draft_note.text() == ""
    assert [f.read_text(encoding="utf-8") for f in (copy.parent / "backup").iterdir()] == ["my edits"]
    answers["yes"] = False
    tool.delete_draft()
    assert copy.exists()                                                  # declined
    answers["yes"] = True
    tool.delete_draft()
    assert not copy.parent.exists() and tool.meta_file.path() == "" and tool.draft_combo.count() == 1


def test_an_open_excel_file_asks_before_running(ws_tool):
    tool, ws, step, answers, _ = ws_tool
    tool.new_draft()
    lock = Path(tool.meta_file.path()).with_name("~$demo-meta.xlsx")
    lock.write_bytes(b"")
    assert tool.validate() is None                                        # the user says "run anyway"
    answers["yes"] = False
    assert "Save and close" in tool.validate()
    lock.unlink()
    assert tool.validate() is None


def test_a_read_only_workspace_cannot_make_drafts(ws_tool, tmp_path):
    from cytoflowgui.api import ToolContext
    from cytoflowgui.services.workspace import Workspace
    tool, ws, step, _, _ = ws_tool
    ro = Workspace.open(ws.root, read_only=True)
    tool.ctx = ToolContext(lambda: ro, tool.ctx.runs)
    tool._refresh_drafts()
    assert not tool.new_btn.isEnabled() and "read-only" in tool.new_btn.toolTip()


def test_the_required_checks_of_the_form_reach_the_design_check(tool, tmp_path):
    """Each ticked box is passed on, under its own name, from the form to fb_design_check()."""
    rmd = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    call = re.search(r"fb_design_check\((.*?)\n  \)", rmd, re.S).group(1)
    passed = dict(re.findall(r"(\w+) = cfg\$(\w+)", call))
    required = [k for k in tool.collect_parameters() if k.startswith("require_")]
    assert required and all(passed.get(k) == k for k in required)
    # the form gives booleans that follow the boxes
    (tmp_path / "one-flowBunch.rds").write_bytes(b"")
    tool.flowbunch_dir.edit.setText(str(tmp_path))
    p = tool.collect_parameters()
    assert {k: p[k] for k in required} == {
        "require_batch": True, "require_condition": True, "require_ref_file": False, "require_ref_batch": False}


def test_the_script_protects_file_no():
    """The numbers of the files may not change, and the column is checked like the loaders do."""
    rmd = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    assert 'ch$column == "file_no"' in rmd and "fb_freeze_file_no(fb1" in rmd
    assert 'c(design_cols, "file_no")' in rmd            # not reported again as an outside change


def test_the_script_keeps_the_order_of_the_rows_given_by_the_user():
    rmd = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    assert "match(fb0@pheno$file_name, fb1@pheno$file_name)" not in rmd
