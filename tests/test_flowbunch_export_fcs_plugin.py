"""The 'Sample cells and export FCS' plugin of the plugins repository: its form and its script must agree.
No R is needed."""
import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "cytoflowplugins" / "plugins" / "flowbunch_export_fcs"
R_SOURCE = ROOT / "cytoElements" / "R" / "fb_export_fcs.R"

pytestmark = pytest.mark.skipif(not PLUGIN.is_dir(), reason="the plugins repository is not next to this one")


def _load():
    spec = importlib.util.spec_from_file_location("fbexport_gui", PLUGIN / "gui.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _new_tool():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from cytoflowgui.api import ToolContext
    from cytoflowgui.manifest import read_manifest
    QApplication.instance() or QApplication([])
    return _load().FlowBunchExportFcsTool(read_manifest(PLUGIN), ToolContext(lambda: None, None))


@pytest.fixture
def new_form():
    return _new_tool()


@pytest.fixture
def tool(tmp_path):
    """A form that writes one FCS file with all the cells (most tests are about the FCS files)."""
    t = _new_tool()
    (tmp_path / "one-flowBunch.rds").write_bytes(b"")
    t.flowbunch_dir.edit.setText(str(tmp_path))
    t.counts_col.setText("sampling_counts_run1")
    t.by.setCurrentIndex(t.by.findData("all"))
    return t


def test_a_new_form_samples_only(new_form):
    assert new_form.by.currentIndex() == 0 and new_form.by.currentData() == "none"
    assert not new_form.fcs_section.isEnabled()
    assert new_form.collect_parameters()["by"] == "none"
    new_form.by.setCurrentIndex(new_form.by.findData("all"))
    assert new_form.fcs_section.isEnabled()


def test_manifest_is_valid():
    pytest.importorskip("PySide6")
    from cytoflowgui.manifest import read_manifest
    m = read_manifest(PLUGIN)
    assert m.error is None and not m.user
    assert [(i.param, i.folder, i.lineage) for i in m.inputs] == [("flowbunch_dir", True, True)]
    assert {"cytoElements", "ggplot2", "knitr", "jsonlite", "DT"} <= set(m.requires_r)
    assert (PLUGIN / "help.html").is_file()


def test_columns_are_parsed_from_the_text():
    parse = _load().parse_columns
    assert parse("") is None and parse(" , ;") is None
    assert parse("batch, condition") == ["batch", "condition"]
    assert parse("a;b\nc,a") == ["a", "b", "c"]
    assert parse("my column") == ["my column"]


def test_the_form_layout_and_the_fcs_section(tool):
    f = tool.form
    rows = [f.getWidgetPosition(w)[0] for w in (tool.flowbunch_dir, tool.counts_col, tool.seed,
                                                 tool.transform, tool.by, tool.fcs_section)]
    assert rows == sorted(rows) and min(rows) >= 0                   # top to bottom, in this order
    assert tool.by.itemData(0) == "none" and tool.by.itemText(0) == "Sample only, no FCS file"
    assert tool.fcs_section.title() == "FCS additional channels" and not tool.fcs_section.isCheckable()
    for w in (tool.cond_col, tool.batch_col, tool.exclude_empty, tool.annotate):
        assert tool.fcs_section.isAncestorOf(w)
    for w in (tool.seed, tool.transform, tool.by):
        assert not tool.fcs_section.isAncestorOf(w)


def test_sample_only_disables_the_fcs_section_and_keeps_its_values(tool):
    tool.batch_col.setText("")
    tool.annotate.setText("batch, file_no")                     # refused with FCS files, unused without
    tool.by.setCurrentIndex(tool.by.findData("none"))
    assert not tool.fcs_section.isEnabled()
    assert tool.by.isEnabled() and tool.seed.isEnabled() and tool.transform.isEnabled()
    assert tool.validate() is None
    p = tool.collect_parameters()
    assert p["by"] == "none" and p["batch_col"] is None and p["annotate"] == ["batch", "file_no"]
    tool.by.setCurrentIndex(tool.by.findData("batch"))
    assert tool.fcs_section.isEnabled()
    assert "needs the batch column" in tool.validate()
    assert tool.apply_parameters(p) == []
    assert tool.by.currentData() == "none" and tool.collect_parameters() == p
    assert not tool.fcs_section.isEnabled()
    tool.apply_parameters({"by": "all"})
    assert tool.fcs_section.isEnabled()
    tool.apply_parameters({})                                   # no grouping saved: as a new form
    assert tool.by.currentData() == "none" and not tool.fcs_section.isEnabled()


def test_form_checks_the_answers(tool, tmp_path):
    assert tool.validate() is None
    tool.counts_col.setText(" ")
    assert "number of cells" in tool.validate()
    tool.counts_col.setText("plan")
    tool.by.setCurrentIndex(tool.by.findData("batch"))
    tool.batch_col.setText("")
    assert "needs the batch column" in tool.validate()
    tool.batch_col.setText("batch")
    tool.by.setCurrentIndex(tool.by.findData("condition"))
    tool.cond_col.setText("")
    assert "needs the condition column" in tool.validate()
    tool.cond_col.setText("condition")
    tool.annotate.setText("batch, file_no")
    assert "file_no is always appended" in tool.validate()
    tool.annotate.setText("batch")
    tool.seed.setText("12x")
    assert "seed" in tool.validate()
    tool.seed.setText("42")
    assert tool.validate() is None
    (tmp_path / "two-flowBunch.rds").write_bytes(b"")
    assert "Several flowBunches" in tool.validate()
    tool.flowbunch_dir.edit.setText(str(tmp_path / "nope"))
    assert "Select the folder" in tool.validate()


def test_default_parameters(tool):
    p = tool.collect_parameters()
    assert p["counts_col"] == "sampling_counts_run1" and p["by"] == "all"
    assert p["batch_col"] == "batch" and p["cond_col"] == "condition"
    assert p["annotate"] == ["condition", "batch"] and p["seed"] is None and p["transform"] is False


def test_parameters_round_trip(tool):
    tool.by.setCurrentIndex(tool.by.findData("file"))
    tool.cond_col.setText("")                                               # a level turned off
    tool.annotate.setText("batch, site")
    tool.seed.setText("7")
    tool.transform.setChecked(True)
    p = tool.collect_parameters()
    assert p["by"] == "file" and p["cond_col"] is None and p["annotate"] == ["batch", "site"]
    assert p["seed"] == 7 and p["transform"] is True

    tool.cond_col.setText("condition")
    assert tool.apply_parameters(p) == []
    assert tool.collect_parameters() == p
    assert tool.apply_parameters({"flowbunch_dir": "/nope"})[0].startswith("flowBunch folder not found")
    tool.apply_parameters({"cond_col": None})
    assert tool.cond_col.text() == "" and tool.batch_col.text() == "batch"


def test_every_parameter_of_the_form_is_used_by_the_script(tool):
    rmd = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    used = set(re.findall(r"cfg\$(\w+)", rmd))
    assert set(tool.collect_parameters()) <= used
    assert {"data_dir", "reports_dir", "helpers_dir"} <= used
    assert 'source(file.path(cfg$helpers_dir, "helpers.R"), local = TRUE)' in rmd
    assert 'child = file.path(cfg$helpers_dir, "footer.Rmd")' in rmd
    assert re.search(r'params:\s*\n\s+params_file: ""', rmd)


@pytest.mark.skipif(not R_SOURCE.is_file(), reason="cytoElements is not next to this one")
def test_the_call_of_the_script_matches_the_r_function():
    """Each argument given to fb_export_fcs() exists, and each parameter of the form is passed."""
    rmd = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    call = re.search(r"fb_export_fcs\((.*?)\n  \),", rmd, re.S).group(1)
    given = dict(re.findall(r"(\w+) = ([\w$()]+)", call))
    signature = re.search(r"fb_export_fcs <- function\((.*?)\n\) \{", R_SOURCE.read_text(encoding="utf-8"), re.S)
    formals = set(re.findall(r"^\s+(\w+)(?:,| =)", signature.group(1), re.M)) | {"fb"}
    assert set(given) <= formals, set(given) - formals
    assert {"counts_col", "outdir", "by", "annotate", "seed", "transform", "astrolabe_dir"} <= set(given)
    assert given["counts_col"] == "cfg$counts_col" and given["by"] == "cfg$by"
    assert given["annotate"] == "cfg$annotate" and given["seed"] == "seed"


# ---- the columns of the pheno table are listed, and the batch and condition remembered
def _write_meta(path):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "pheno"
    ws.append(["file_name", "PAR", "sampling_counts_run1", "run", "group", "note"])
    ws.append(["a.fcs", 12, 100, "r1", "g1", "x"])
    wb.save(path)


def test_the_columns_are_listed_from_the_pheno_table(tool, tmp_path):
    assert "not found" in tool.columns_note.text() and tool.table is None        # no xlsx: names are typed
    _write_meta(tmp_path / "one-meta.xlsx")
    tool.flowbunch_dir.edit.setText("")
    tool.flowbunch_dir.edit.setText(str(tmp_path))
    assert "1 files" in tool.columns_note.text()
    assert tool.counts_col.columns() == ["sampling_counts_run1"]                # numbers only, and not PAR
    everything = ["file_name", "PAR", "sampling_counts_run1", "run", "group", "note"]
    assert tool.batch_col.columns() == tool.cond_col.columns() == everything
    assert tool.batch_col.itemText(0) == ""                                      # a level can be turned off
    assert tool.counts_col.text() == "sampling_counts_run1"                      # a typed name is kept
    assert tool.batch_col.text() == "batch" and tool.cond_col.text() == "condition"
    tool.batch_col.setCurrentIndex(tool.batch_col.findText("run"))
    tool.cond_col.setText("")
    p = tool.collect_parameters()
    assert p["batch_col"] == "run" and p["cond_col"] is None and tool.validate() is None


def test_the_batch_and_condition_of_the_workspace_are_proposed(tool, tmp_path):
    from cytoflowgui.services.workspace import Workspace
    from cytoflowgui.api import ToolContext
    ws = Workspace.create(tmp_path / "ws")
    ws.remember("columns/batch", "run")
    ws.remember("columns/condition", "group")
    tool.ctx = ToolContext(lambda: ws, None)
    _write_meta(tmp_path / "one-meta.xlsx")
    tool.flowbunch_dir.edit.setText("")
    tool.flowbunch_dir.edit.setText(str(tmp_path))
    assert (tool.batch_col.text(), tool.cond_col.text()) == ("run", "group")
    tool.batch_col.setText("note")
    tool.remember_choices()
    assert ws.remembered("columns/batch") == "note" and ws.remembered("columns/count") == ""   # not the sampling counts
    ws.close()


def test_the_columns_appended_are_chosen_among_the_columns(tool, tmp_path):
    _write_meta(tmp_path / "one-meta.xlsx")
    tool.flowbunch_dir.edit.setText("")
    tool.flowbunch_dir.edit.setText(str(tmp_path))
    assert "run" in tool.annotate.columns() and tool.annotate.button.isEnabled()
    assert tool.collect_parameters()["annotate"] == []             # the table has no "batch" or "condition"
    tool.annotate.setText("group run")                                           # no column holds a space
    assert tool.collect_parameters()["annotate"] == ["group", "run"] and tool.validate() is None
    tool.annotate.setText("run, file_no")
    assert "always appended" in tool.validate()
    assert tool.apply_parameters({"flowbunch_dir": str(tmp_path), "counts_col": "n", "annotate": ["note", "run"]}) == []
    assert tool.annotate.text() == "note, run"


def test_the_columns_appended_are_filled_with_the_condition_and_batch_columns(tool, tmp_path):
    assert tool.annotate.text() == "condition, batch"                       # condition first
    assert tool.collect_parameters()["annotate"] == ["condition", "batch"]
    _write_meta(tmp_path / "one-meta.xlsx")
    tool.flowbunch_dir.edit.setText("")
    tool.flowbunch_dir.edit.setText(str(tmp_path))
    assert tool.annotate.text() == ""                                       # the table has neither
    tool.batch_col.setText("run")
    assert tool.annotate.text() == "run"
    tool.cond_col.setText("group")
    assert tool.collect_parameters()["annotate"] == ["group", "run"]
    tool.batch_col.setText("")                                              # no batch column: not appended
    assert tool.collect_parameters()["annotate"] == ["group"]
    tool.batch_col.setText("run")
    tool.annotate.setText("run")                                            # condition removed: not appended
    tool.cond_col.setText("note")
    assert tool.collect_parameters()["annotate"] == ["run"]


def test_an_emptied_list_appends_nothing_and_stays_empty(tool, tmp_path):
    tool.annotate.setText("")
    assert tool.collect_parameters()["annotate"] == []
    tool.cond_col.setText("group")
    tool.batch_col.setText("run")
    assert tool.annotate.text() == "" and tool.collect_parameters()["annotate"] == []
    tool.annotate.setText("group, run")                                     # as it would be filled: follows again
    tool.batch_col.setText("")
    assert tool.annotate.text() == "group"


def test_a_rerun_keeps_the_saved_list_even_empty(tool, tmp_path):
    _write_meta(tmp_path / "one-meta.xlsx")
    base = {"flowbunch_dir": str(tmp_path), "counts_col": "n", "batch_col": "run", "cond_col": "group"}
    assert tool.apply_parameters({**base, "annotate": []}) == []
    assert tool.annotate.text() == "" and tool.collect_parameters()["annotate"] == []
    assert tool.apply_parameters({**base, "annotate": ["note"]}) == []
    assert tool.collect_parameters()["annotate"] == ["note"]
    assert tool.apply_parameters({**base, "annotate": None}) == []           # an older step: filled
    assert tool.collect_parameters()["annotate"] == ["group", "run"]


def test_the_script_reads_an_empty_list_as_no_column():
    rmd = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    assert "cfg$annotate <- character(0)" in rmd


def test_condition_by_batch_needs_both_columns_and_goes_to_the_script(tool):
    tool.by.setCurrentIndex(tool.by.findData("condition_batch"))
    assert tool.validate() is None and tool.collect_parameters()["by"] == "condition_batch"
    tool.batch_col.setText("")
    assert "needs the batch column" in tool.validate()
    tool.batch_col.setText("batch")
    tool.cond_col.setText("")
    assert "needs the condition column" in tool.validate()
    assert tool.apply_parameters({"by": "condition_batch"}) is not None
    assert tool.by.currentData() == "condition_batch"
    rmd = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    assert '"condition_batch"' in rmd and "manifest$excluded" in rmd


def test_a_note_counts_the_files_that_will_be_left_out(tool, tmp_path):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "pheno"
    ws.append(["file_name", "n", "batch", "condition"])
    for row in (["a.fcs", 10, "b1", "c1"], ["b.fcs", 10, None, "c1"], ["c.fcs", 10, "b1", None],
                ["d.fcs", 0, None, None]):                          # nothing to draw: not counted
        ws.append(row)
    wb.save(tmp_path / "one-meta.xlsx")
    tool.flowbunch_dir.edit.setText("")
    tool.flowbunch_dir.edit.setText(str(tmp_path))
    tool.counts_col.setText("n")
    assert tool.excluded_note.text() == ""                           # all cells together: nothing left out
    for by, n in (("batch", 1), ("condition", 1), ("condition_batch", 2)):
        tool.by.setCurrentIndex(tool.by.findData(by))
        assert tool.excluded_note.text().startswith(f"{n} file(s)")
    tool.by.setCurrentIndex(tool.by.findData("file"))
    assert tool.excluded_note.text() == ""


def test_the_exclusion_of_empty_values_is_offered_for_the_groupings_that_use_a_column(tool):
    tool.exclude_empty.setChecked(True)
    for by, used in (("all", False), ("batch", True), ("condition", True), ("condition_batch", True),
                     ("file", False)):
        tool.by.setCurrentIndex(tool.by.findData(by))
        assert tool.exclude_empty.isEnabled() is used
        assert tool.collect_parameters()["exclude_empty"] is used
    assert tool.apply_parameters({"by": "batch", "exclude_empty": True}) is not None
    assert tool.collect_parameters()["exclude_empty"]
    tool.apply_parameters({"by": "batch"})                              # an older step: unchecked
    assert tool.collect_parameters()["exclude_empty"] is False


def test_the_note_says_what_happens_to_the_empty_values(tool, tmp_path):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "pheno"
    ws.append(["file_name", "n", "batch", "condition"])
    ws.append(["a.fcs", 10, "NA", "c1"])
    ws.append(["b.fcs", 10, "b1", "c1"])
    wb.save(tmp_path / "one-meta.xlsx")
    tool.flowbunch_dir.edit.setText("")
    tool.flowbunch_dir.edit.setText(str(tmp_path))
    tool.counts_col.setText("n")
    tool.by.setCurrentIndex(tool.by.findData("batch"))
    assert "1 file(s)" in tool.excluded_note.text() and "NA group" in tool.excluded_note.text()
    tool.exclude_empty.setChecked(True)
    assert "left out" in tool.excluded_note.text()
