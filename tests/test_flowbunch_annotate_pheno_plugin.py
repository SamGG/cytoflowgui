"""The 'Annotate flowBunch pheno (files)' plugin of the plugins repository: its form and its script must agree.
No R is needed; the workbooks are small synthetic files."""
import importlib.util
import re
from pathlib import Path

import openpyxl
import pytest

PLUGIN = Path(__file__).resolve().parents[2] / "cytoflowplugins" / "plugins" / "flowbunch_annotate_pheno"

pytestmark = pytest.mark.skipif(not PLUGIN.is_dir(), reason="the plugins repository is not next to this one")

FILES = ["C:/x/run1_batch1_ctrl.fcs", "C:\\x\\run2_batch2_ctrl.fcs", "run3_other.fcs"]


def _load():
    spec = importlib.util.spec_from_file_location("fbannotate_gui", PLUGIN / "gui.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write_meta(path: Path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "pheno"
    ws.append(["file_name", "sample_id", "note"])
    for i, f in enumerate(FILES, start=1):
        ws.append([f, f"s{i}", None])
    wb.create_sheet("panel").append(["fcs_colname", "marker"])
    wb.save(path)


def test_manifest_is_valid():
    pytest.importorskip("PySide6")
    from cytoflowgui.manifest import read_manifest
    m = read_manifest(PLUGIN)
    assert m.error is None and not m.user
    assert [(i.param, i.folder, i.lineage) for i in m.inputs] == [
        ("flowbunch_dir", True, True), ("meta_file", False, False)]
    assert {"cytoElements", "knitr", "jsonlite"} <= set(m.requires_r)
    assert m.r_min["cytoElements"] == "0.2.0" and m.min_app == "0.13.0"


def test_the_script_reads_the_parameters_the_form_writes():
    pytest.importorskip("PySide6")
    script = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    assert re.search(r"params:\s+params_file:", script) and "footer.Rmd" in script
    for key in ("flowbunch_dir", "meta_file", "data_dir", "helpers_dir"):
        assert f"cfg${key}" in script
    for fn in ("fb_open", "fb_meta_restore", "fb_write", "fb_resolve_fcs"):
        assert fn in script
    assert "cfg$draft" in script
    # a green or red verdict opens the report, and a non-compliant draft writes nothing (the step does not fail)
    assert script.index("## Verdict") < script.index("## Summary")
    assert "#e6f4ea" in script and "#fdecea" in script and "NOT COMPLIANT" in script
    processing = script.split("```{r read}")[1].split("## Verdict")[0]          # from reading to the end of the writing
    assert "report_only_from_here()" in processing and "stop(" not in processing


def test_the_help_explains_regular_expressions():
    help_text = (PLUGIN / "help.html").read_text(encoding="utf-8")
    assert "Regular expressions: the basics" in help_text and "S01_batch2_ctrl_rep1.fcs" in help_text
    # the examples of the help give the results that Python gives
    name = "S01_batch2_ctrl_rep1.fcs"
    for pattern, group, want in ((r"batch\d+", 0, "batch2"), (r"batch(\d+)", 1, "2"), (r"^S\d+", 0, "S01"),
                                 (r"ctrl|treated", 0, "ctrl"), (r"rep(\d)\.fcs$", 1, "1"),
                                 (r"_([^_]+)_", 1, "batch2"), (r"(?i)CTRL", 0, "ctrl")):
        assert _load().extract_values([name], pattern, group) == [want]
        assert f"<i>{pattern}</i>" in help_text


# ---- the pattern: no widget
def test_extract_values_whole_match_and_group():
    g = _load()
    assert g.extract_values(FILES, r"batch\d+") == ["batch1", "batch2", None]
    assert g.extract_values(FILES, r"batch(\d+)", group=1) == ["1", "2", None]


def test_extract_values_ignores_folders_with_either_slash():
    g = _load()
    names = ["C:/batch9/run1_b1.fcs", "C:\\batch9\\run2_b2.fcs"]
    assert g.extract_values(names, r"batch\d") == [None, None]
    assert g.extract_values(names, r"batch\d", basename=False) == ["batch9", "batch9"]
    assert g.extract_values(names, r"b(\d)\.fcs", group=1) == ["1", "2"]


def test_a_group_that_does_not_take_part_gives_none():
    assert _load().extract_values(["a1", "b2"], r"a(\d)|b", group=1) == ["1", None]


def test_check_pattern_messages():
    g = _load()
    assert g.check_pattern("", 0) == "Enter a pattern."
    assert g.check_pattern("(", 0).startswith("Not a valid pattern")
    assert "group 2 does not exist" in g.check_pattern(r"(\d)", 2)
    assert g.check_pattern(r"(\d)", 1) is None


@pytest.mark.parametrize("name", ["file_name", "sample_id", "file_no", "PAR", "TOT", "DATE", "BTIM", "ETIM",
                                  "acq_datetime", "acq_date", "tot", "Acq_Date"])
def test_the_columns_of_the_fcs_files_cannot_be_replaced(name):
    g = _load()
    assert "cannot be replaced" in g.check_name(name, None, True)
    assert name.lower() in {p.lower() for p in g.PROTECTED}


def test_check_name_protects_the_needed_columns():
    g = _load()
    t = g.metatable.Table("pheno", ["file_name", "Batch"], [])
    assert g.check_name("", t, False) == "Enter the name of the new column."
    assert "cannot be replaced" in g.check_name("File_Name", t, True)
    assert "already has a column 'Batch'" in g.check_name("batch", t, False)
    assert g.check_name("batch", t, True) is None and g.check_name("new", t, False) is None
    assert g.check_name("batch", None, False) is None


# ---- the form, in a workspace holding a flowBunch
@pytest.fixture
def ws_tool(tmp_path, monkeypatch):
    pytest.importorskip("PySide6")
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
    step = make_step(rm.registry, "create", {"demo-flowBunch.rds": "snapshot"})
    _write_meta(rm.registry.step_dir(step) / "data" / "demo-meta.xlsx")
    answers = {"name": ("first", True), "yes": True}
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: answers["name"])
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: (
        QMessageBox.StandardButton.Yes if answers["yes"] else QMessageBox.StandardButton.No))
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: warnings.append(a[2]))
    tool = _load().FlowBunchAnnotatePhenoTool(read_manifest(PLUGIN), ToolContext(lambda: rm.registry.ws, rm))
    tool.flowbunch_dir.edit.setText(str(rm.registry.step_dir(step) / "data"))
    yield tool, ws, step, answers, warnings
    rm.set_workspace(None)
    rm.shutdown()
    ws.close()


def test_without_a_draft_nothing_can_be_edited(ws_tool):
    tool, *_ = ws_tool
    assert "Select or create a draft" in tool.validate()
    assert not tool.add_btn.isEnabled() and not tool.remove_btn.isEnabled()
    assert tool.new_btn.isEnabled() and tool.table is None


def test_a_new_draft_shows_the_pheno_columns_and_a_preview(ws_tool):
    tool, ws, step, *_ = ws_tool
    tool.new_draft()
    assert tool.label_edit.text() == "annotate_first" and tool.collect_parameters()["draft"] == "first"
    assert tool.columns.columns() == ["note"]                  # the list to remove from: protected ones are absent
    assert [tool.source_combo.itemText(i) for i in range(tool.source_combo.count())] == [
        "file_name", "sample_id", "note"]                       # but any column can be the source of the pattern
    assert tool.source_combo.currentText() == "file_name"
    tool.pattern.setText(r"batch\d+")
    tool.new_name.setText("batch")
    assert tool.preview.rowCount() == 3 and tool.preview.item(0, 1).text() == "batch1"
    assert tool.preview.item(2, 1).text() == "" and "2 of 3 file(s) match" in tool.match_note.text()
    assert tool.add_btn.isEnabled() and tool.validate() is None


def test_the_button_follows_the_pattern_and_the_name(ws_tool):
    tool, *_ = ws_tool
    tool.new_draft()
    tool.pattern.setText("(")
    assert not tool.add_btn.isEnabled() and "Not a valid pattern" in tool.match_note.text()
    tool.pattern.setText("zzz")                                           # valid, but nothing matches
    assert not tool.add_btn.isEnabled() and "0 of 3 file(s) match" in tool.match_note.text()
    tool.pattern.setText(r"batch\d+")
    tool.new_name.setText("note")                                         # exists: needs Replace
    assert not tool.add_btn.isEnabled() and "tick Replace" in tool.match_note.text()
    tool.replace.setChecked(True)
    assert tool.add_btn.isEnabled()
    tool.new_name.setText("file_name")
    assert not tool.add_btn.isEnabled() and "cannot be replaced" in tool.match_note.text()


def test_adding_a_column_edits_the_draft_and_not_the_step(ws_tool):
    tool, ws, step, *_ = ws_tool
    original = ws.root / step.folder / "data" / "demo-meta.xlsx"
    before = original.read_bytes()
    tool.new_draft()
    tool.pattern.setText(r"batch(\d+)")
    tool.group.setValue(1)
    tool.new_name.setText("batch")
    tool.add_column()
    from cytoflowgui.services import metatable
    t = metatable.read_table(tool.meta_file.path(), "pheno")
    assert t.columns == ["file_name", "sample_id", "note", "batch"] and t.values("batch") == ["1", "2", None]
    assert original.read_bytes() == before
    assert "batch" in tool.columns.columns() and "added to the draft 'first'" in tool.match_note.text()
    assert tool.source_combo.findText("batch") >= 0                      # the new column can be used at once


def test_a_declined_confirmation_changes_nothing(ws_tool):
    tool, ws, step, answers, _ = ws_tool
    tool.new_draft()
    tool.pattern.setText(r"batch\d+")                                    # 1 file does not match: asks first
    answers["yes"] = False
    tool.add_column()
    assert "batch" not in tool.columns.columns()


def test_removing_columns_keeps_the_needed_ones(ws_tool):
    from cytoflowgui.services import metatable
    tool, *_ = ws_tool
    tool.new_draft()
    assert tool.columns.columns() == ["note"]                                      # the protected ones are not listed
    assert tool.columns.set_selected(["file_name", "note"]) == ["file_name"]
    assert tool.remove_btn.isEnabled()
    tool.remove_columns()
    assert tool.columns.columns() == []
    assert metatable.read_table(tool.meta_file.path(), "pheno").columns == ["file_name", "sample_id"]
    from cytoflowgui.services import metatable
    with pytest.raises(metatable.MetaError, match="needed"):
        metatable.drop_column(tool.meta_file.path(), "pheno", "sample_id", protected=("file_name", "sample_id"))


def test_some_columns_of_the_fcs_files_can_be_removed_but_not_those_of_the_events():
    g = _load()
    assert set(g.PROTECTED) - set(g.KEPT) == {"PAR", "DATE", "BTIM", "ETIM"}
    assert {"file_name", "sample_id", "file_no", "TOT", "acq_datetime", "acq_date"} == set(g.KEPT)


def test_restart_gives_the_original_back(ws_tool):
    tool, ws, step, answers, _ = ws_tool
    tool.new_draft()
    tool.pattern.setText(r"batch\d+")
    tool.add_column()
    assert "batch" in tool.columns.columns()
    tool.restart_draft()
    assert tool.columns.columns() == ["note"]


def test_the_draft_and_its_table_come_back_on_rerun(ws_tool):
    tool, *_ = ws_tool
    tool.new_draft()
    params = tool.collect_parameters()
    tool.meta_file.edit.clear()
    assert tool.table is None
    assert tool.apply_parameters(params) == []
    assert tool.draft_combo.currentText() == "first" and tool.table is not None


def test_a_file_that_is_not_a_workbook_is_reported_not_raised(ws_tool, tmp_path):
    tool, *_ = ws_tool
    bad = tmp_path / "bad.xlsx"
    bad.write_text("nope", encoding="utf-8")
    tool.meta_file.edit.setText(str(bad))
    assert tool.table is None and "cannot be read" in tool.match_note.text()
    assert not tool.add_btn.isEnabled()


# ---- the layout of the form
def test_the_texts_are_listed_without_a_pattern_and_without_folders(ws_tool):
    tool, *_ = ws_tool
    tool.new_draft()
    tool.new_name.setText("run")
    assert tool.pattern.text() == "" and "Enter a pattern" in tool.match_note.text()
    assert tool.preview.rowCount() == 3
    assert [tool.preview.item(i, 0).text() for i in range(3)] == [
        "run1_batch1_ctrl.fcs", "run2_batch2_ctrl.fcs", "run3_other.fcs"]       # listed, folders already removed
    assert all(tool.preview.item(i, 1).text() == "" for i in range(3))
    assert not tool.add_btn.isEnabled()


def test_ignoring_the_folders_removes_them_from_the_listed_text(ws_tool):
    tool, ws, step, *_ = ws_tool
    from cytoflowgui.services import metatable
    tool.new_draft()
    path = tool.meta_file.path()
    wb = openpyxl.load_workbook(path)
    for i, f in enumerate(FILES, start=2):
        wb["pheno"].cell(row=i, column=1, value=f)
    wb.save(path)
    tool._reload_table()
    assert [tool.preview.item(i, 0).text() for i in range(3)] == [
        "run1_batch1_ctrl.fcs", "run2_batch2_ctrl.fcs", "run3_other.fcs"]
    tool.basename.setChecked(False)
    assert tool.preview.item(0, 0).text() == "C:/x/run1_batch1_ctrl.fcs"
    assert metatable.read_table(path, "pheno").texts("file_name")[0] == "C:/x/run1_batch1_ctrl.fcs"   # the draft is as it was


def test_group_is_on_the_pattern_row_and_the_buttons_have_the_same_width(ws_tool):
    from PySide6.QtWidgets import QGroupBox, QHBoxLayout
    tool, *_ = ws_tool
    assert tool.group.parentWidget() is tool.pattern.parentWidget()
    row = next(lay for lay in tool.findChildren(QHBoxLayout) if lay.indexOf(tool.pattern) >= 0)
    assert row.indexOf(tool.group) > row.indexOf(tool.pattern)                  # Group: after the pattern
    assert tool.remove_btn.width() == tool.add_btn.sizeHint().width() == tool.remove_btn.maximumWidth()
    assert tool.remove_btn.text() == "Remove"
    assert "Add a column" in [b.title() for b in tool.findChildren(QGroupBox)]


def test_the_preview_columns_have_the_same_width_and_remove_is_on_the_status_line(ws_tool):
    tool, *_ = ws_tool
    tool.resize(900, 700)
    tool.show()
    tool.new_draft()
    header = tool.preview.horizontalHeader()
    assert abs(header.sectionSize(0) - header.sectionSize(1)) <= 1
    status = tool.columns.status_row
    assert status.indexOf(tool.columns.info) >= 0 and status.indexOf(tool.remove_btn) > status.indexOf(tool.columns.info)
    tool.hide()


def test_prefix_and_suffix_surround_what_is_found():
    g = _load()
    assert g.extract_values(FILES, r"batch(\d+)", 1, prefix="B", suffix="_run") == ["B1_run", "B2_run", None]
    assert g.extract_values(FILES, r"batch\d+", prefix="x-") == ["x-batch1", "x-batch2", None]    # not on a miss
    assert g.extract_values(["ab"], r"a(c)?b", 1, prefix="P") == [None]                           # nor on an absent group


def test_prefix_and_suffix_fields_change_the_preview_and_the_column(ws_tool):
    tool, *_ = ws_tool
    from cytoflowgui.services import metatable
    tool.new_draft()
    tool.pattern.setText(r"batch(\d+)")
    tool.group.setValue(1)
    tool.new_name.setText("batch")
    tool.prefix.setText("B")
    tool.suffix.setText("!")
    assert [tool.preview.item(i, 1).text() for i in range(3)] == ["B1!", "B2!", ""]
    tool.add_column()
    assert metatable.read_table(tool.meta_file.path(), "pheno").values("batch") == ["B1!", "B2!", None]
    from PySide6.QtWidgets import QHBoxLayout
    row = next(lay for lay in tool.findChildren(QHBoxLayout) if lay.indexOf(tool.prefix) >= 0)
    assert row.indexOf(tool.suffix) > row.indexOf(tool.prefix)
