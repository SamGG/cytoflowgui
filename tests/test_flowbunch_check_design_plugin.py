"""The 'Check flowBunch design' plugin of the plugins repository: its form and its script must agree.
No R is needed."""
import importlib.util
import re
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[2] / "cytoflowplugins" / "plugins" / "flowbunch_check_design"

pytestmark = pytest.mark.skipif(not PLUGIN.is_dir(), reason="the plugins repository is not next to this one")


def _load():
    spec = importlib.util.spec_from_file_location("fbcheckdesign_gui", PLUGIN / "gui.py")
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
    return _load().FlowBunchCheckDesignTool(read_manifest(PLUGIN), ToolContext(lambda: None, None))


def _write_meta(path):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "pheno"
    ws.append(["file_name", "cells", "PAR", "batch", "condition", "note"])
    ws.append(["a.fcs", 1000, 12, "b1", "ctrl", "x"])
    ws.append(["b.fcs", 2000, 12, "b2", "treated", "y"])
    wb.save(path)


def test_manifest_is_valid():
    pytest.importorskip("PySide6")
    from cytoflowgui.manifest import read_manifest
    m = read_manifest(PLUGIN)
    assert m.error is None and not m.user
    assert [(i.param, i.folder, i.lineage) for i in m.inputs] == [("flowbunch_dir", True, True)]
    assert {"cytoElements", "ggplot2", "knitr", "jsonlite"} <= set(m.requires_r)


def test_no_draft_and_no_edited_metadata(tool):
    """What distinguishes it from 'Validate flowBunch design': the flowBunch is checked as it is."""
    assert not hasattr(tool, "meta_file") and not hasattr(tool, "draft_combo")
    assert not {"meta_file", "draft"} & set(tool.collect_parameters())
    rmd = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    assert "fb_write(" not in rmd and "meta_file" not in rmd


def test_form_checks_the_folder_and_the_count_column(tool, tmp_path):
    assert "Select the folder" in tool.validate()
    tool.flowbunch_dir.edit.setText(str(tmp_path))
    assert "No flowBunch (<name>-meta.json)" in tool.validate()
    (tmp_path / "one-flowBunch.rds").write_bytes(b"")
    assert tool.validate() is None
    tool.count_col.setText("  ")
    assert "number of cells" in tool.validate()
    tool.count_col.setText("TOT")
    for combo, what in ((tool.batch_col, "batch"), (tool.condition_col, "condition")):
        combo.setText("")
        assert what in tool.validate()
        combo.setText(what)
    (tmp_path / "two-flowBunch.rds").write_bytes(b"")
    assert "Several flowBunches" in tool.validate()


def test_the_count_column_is_listed_from_the_pheno_table(tool, tmp_path):
    assert tool.columns_note.text() == "" and tool.table is None            # no folder yet
    tool.flowbunch_dir.edit.setText(str(tmp_path))
    assert "one flowBunch" in tool.columns_note.text()                      # an empty folder
    (tmp_path / "one-flowBunch.rds").write_bytes(b"")
    tool.flowbunch_dir.edit.setText("")
    tool.flowbunch_dir.edit.setText(str(tmp_path))
    assert "not found" in tool.columns_note.text()                      # no xlsx: the name is typed
    _write_meta(tmp_path / "one-meta.xlsx")
    tool.flowbunch_dir.edit.setText("")
    tool.flowbunch_dir.edit.setText(str(tmp_path))
    assert "2 files" in tool.columns_note.text()
    assert tool.count_col.columns() == ["cells"]                         # numbers only, and not PAR
    assert tool.batch_col.columns() == tool.condition_col.columns() == [
        "file_name", "cells", "PAR", "batch", "condition", "note"]       # any column
    assert tool.batch_col.text() == "batch" and tool.condition_col.text() == "condition"
    assert tool.count_col.text() == "TOT"                                # the default is kept, even if absent
    tool.count_col.setCurrentIndex(tool.count_col.findText("cells"))
    tool.condition_col.setCurrentIndex(tool.condition_col.findText("note"))
    p = tool.collect_parameters()
    assert (p["count_col"], p["batch_col"], p["condition_col"]) == ("cells", "batch", "note")
    assert tool.count_col.include is None                                 # include_regex is left empty


def test_a_broken_xlsx_is_a_note_not_an_error(tool, tmp_path):
    (tmp_path / "one-flowBunch.rds").write_bytes(b"")
    (tmp_path / "one-meta.xlsx").write_text("not a workbook", encoding="utf-8")
    tool.flowbunch_dir.edit.setText(str(tmp_path))
    assert "cannot be listed" in tool.columns_note.text() and tool.validate() is None


def test_parameters_round_trip(tool, tmp_path):
    (tmp_path / "one-flowBunch.rds").write_bytes(b"")
    tool.flowbunch_dir.edit.setText(str(tmp_path))
    p = tool.collect_parameters()
    assert (p["count_col"], p["batch_col"], p["condition_col"]) == ("TOT", "batch", "condition")
    assert p["require_batch"] and p["require_condition"]
    assert not p["require_ref_file"] and p["min_files"] == 2 and p["count_ratio"] == 3.0
    p.update(count_col="cells", batch_col="run", condition_col="group", require_ref_file=True, require_batch=False, min_files=4, count_ratio=5.5)
    assert tool.apply_parameters(p) == []
    back = tool.collect_parameters()
    assert (back["count_col"], back["batch_col"], back["condition_col"]) == ("cells", "run", "group")
    assert back["require_ref_file"] and not back["require_batch"]
    assert back["min_files"] == 4 and back["count_ratio"] == 5.5
    assert tool.apply_parameters({"flowbunch_dir": str(tmp_path / "gone")}) == [
        f"flowBunch folder not found: {tmp_path / 'gone'}"]


def test_every_parameter_of_the_form_is_used_by_the_script(tool, tmp_path):
    (tmp_path / "one-flowBunch.rds").write_bytes(b"")
    tool.flowbunch_dir.edit.setText(str(tmp_path))
    rmd = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    used = set(re.findall(r"cfg\$(\w+)", rmd))
    assert set(tool.collect_parameters()) <= used
    assert {"helpers_dir"} <= used
    assert 'source(file.path(cfg$helpers_dir, "helpers.R"), local = TRUE)' in rmd
    assert 'child = file.path(cfg$helpers_dir, "footer.Rmd")' in rmd
    assert re.search(r'params:\s*\n\s+params_file: ""', rmd)


def test_the_options_of_the_form_reach_the_design_check(tool, tmp_path):
    """Each option is passed on, under the name of the argument, from the form to fb_design_check()."""
    rmd = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    call = re.search(r"fb_design_check\((.*?)\n\)", rmd, re.S).group(1)
    passed = dict(re.findall(r"(\w+) = cfg\$(\w+)", call))
    assert {k: passed[k] for k in ("batch_col", "condition_col", "count_col")} == {
        k: k for k in ("batch_col", "condition_col", "count_col")}
    assert {k: passed[k] for k in ("require_batch", "require_condition", "require_ref_file",
                                   "require_ref_batch")} == {k: k for k in (
                                       "require_batch", "require_condition", "require_ref_file",
                                       "require_ref_batch")}
    assert passed["max_group_ratio"] == "group_ratio" and passed["min_group"] == "min_group"
    assert passed["min_files"] == "min_files" and passed["count_ratio"] == "count_ratio"


# ---- the columns chosen are remembered in the workspace and proposed again
@pytest.fixture
def ws_tool(tmp_path):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from cytoflowgui.api import ToolContext
    from cytoflowgui.manifest import read_manifest
    from cytoflowgui.services.workspace import Workspace
    QApplication.instance() or QApplication([])
    ws = Workspace.create(tmp_path / "ws")
    cls = _load().FlowBunchCheckDesignTool
    manifest = read_manifest(PLUGIN)
    started = []

    class Runs:                                                       # what the form needs of the run manager
        registry = None

        def start(self, *args, **kwargs):
            started.append(args)

    runs = Runs()
    made = lambda: cls(manifest, ToolContext(lambda: ws, runs))      # noqa: E731
    made.started = started
    yield made, ws, tmp_path
    ws.close()


def _folder_with_meta(tmp_path):
    (tmp_path / "fb").mkdir()
    (tmp_path / "fb" / "one-flowBunch.rds").write_bytes(b"")
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "pheno"
    ws.append(["file_name", "TOT", "cells", "run", "group"])
    ws.append(["a.fcs", 10, 20, "r1", "g1"])
    wb.save(tmp_path / "fb" / "one-meta.xlsx")
    return str(tmp_path / "fb")


def test_a_started_step_remembers_the_columns_and_another_form_proposes_them(ws_tool, monkeypatch):
    from cytoflowgui import api
    made, ws, tmp_path = ws_tool
    folder = _folder_with_meta(tmp_path)
    tool = made()
    tool.flowbunch_dir.edit.setText(folder)
    tool.batch_col.setText("run")
    tool.condition_col.setText("group")
    tool.count_col.setText("cells")
    monkeypatch.setattr(api, "find_rscript", lambda: "Rscript")
    tool._r_checked = True
    tool._run()
    assert made.started and ws.remembered("columns/batch") == "run" and ws.remembered("columns/count") == "cells"
    other = made()                                                    # a new form of the same workspace
    assert (other.batch_col.text(), other.condition_col.text(), other.count_col.text()) == (
        "run", "group", "cells")                                      # no table to check against: proposed
    other.flowbunch_dir.edit.setText(folder)                          # the table has these columns: kept
    assert (other.batch_col.text(), other.condition_col.text(), other.count_col.text()) == ("run", "group", "cells")


def test_the_memory_is_not_proposed_when_the_table_lacks_the_column_or_the_user_chose(ws_tool):
    made, ws, tmp_path = ws_tool
    folder = _folder_with_meta(tmp_path)
    ws.remember("columns/batch", "gone")
    ws.remember("columns/condition", "group")
    tool = made()
    tool.condition_col.setText("mine")                                # chosen by hand before the table is read
    tool.flowbunch_dir.edit.setText(folder)
    assert tool.batch_col.text() == "batch"                           # proposed first, then dropped: not in the table
    assert tool.condition_col.text() == "mine"


def test_an_empty_choice_or_no_workspace_remembers_nothing(ws_tool, tool):
    made, ws, _ = ws_tool
    t = made()
    t.batch_col.setText("")
    t.remember_choices()
    assert ws.remembered("columns/batch") == "" and ws.remembered("columns/count") == "TOT"
    tool.remember_choices()                                           # no workspace: no error
    assert tool.remembered_column("batch") == ""
