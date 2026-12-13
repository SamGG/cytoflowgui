"""The 'Split cells into FCS files' plugin of the plugins repository: its form and its script must agree.
No R is needed."""
import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "cytoflowplugins" / "plugins" / "flowbunch_split"
R_SOURCE = ROOT / "cytoElements" / "R" / "fb_split.R"

pytestmark = pytest.mark.skipif(not PLUGIN.is_dir(), reason="the plugins repository is not next to this one")


def _load():
    spec = importlib.util.spec_from_file_location("fbsplit_gui", PLUGIN / "gui.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write_meta(path, dictionary=True, analysis=True):
    """The sheets of <name>-meta.xlsx: a clustering with two annotations, and a reduction."""
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "pheno"
    ws.append(["file_no", "file_name", "sample_id"])
    ws.append([1, "a.fcs", "sA"])
    ws = wb.create_sheet("panel")
    ws.append(["fcs_colname", "antigen"])
    ws.append(["FSC-A", "FSC-A"])
    ws.append(["B1-A", "CD3"])
    if analysis:
        ws = wb.create_sheet("analysis")
        ws.append(["fcs_colname", "name", "type", "axis"])
        ws.append(["UMAP_1", "UMAP", "dr", 1])
        ws.append(["UMAP_2", "UMAP", "dr", 2])
        ws.append(["FlowSOM", "FlowSOM", "cluster", None])
    if dictionary:
        ws = wb.create_sheet("dictionary")
        ws.append(["pheno_col", "fcs_colname", "level", "label"])
        ws.append(["batch", "batch_no", 1, "b1"])                       # the codes of a pheno column
        for annotation, labels in (("cell type", ["T cells", "B cells", "Monocytes"]),
                                   ("lineage", ["lymphoid", "lymphoid", "myeloid"])):
            for level, label in enumerate(labels, 1):
                ws.append([annotation, "FlowSOM", level, label])
    wb.save(path)


@pytest.fixture
def make_tool(tmp_path):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from cytoflowgui.api import ToolContext
    from cytoflowgui.manifest import read_manifest
    QApplication.instance() or QApplication([])

    def make(meta=True, **kw):
        t = _load().FlowBunchSplitTool(read_manifest(PLUGIN), ToolContext(lambda: None, None))
        (tmp_path / "one-flowBunch.rds").write_bytes(b"")
        if meta:
            _write_meta(tmp_path / "one-meta.xlsx", **kw)
        t.flowbunch_dir.edit.setText(str(tmp_path))
        return t
    return make


@pytest.fixture
def tool(make_tool):
    return make_tool()


def test_manifest_is_valid():
    pytest.importorskip("PySide6")
    from cytoflowgui.manifest import read_manifest
    m = read_manifest(PLUGIN)
    assert m.error is None and not m.user
    assert [(i.param, i.folder, i.lineage, i.kind) for i in m.inputs] == [
        ("flowbunch_dir", True, True, "flowbunch"), ("fcs_file", False, True, "fcs")]
    assert {"cytoElements", "knitr", "jsonlite", "DT", "writexl"} <= set(m.requires_r)
    assert m.r_min["cytoElements"] == "0.2.0" and m.min_app == "0.16.0"
    assert (PLUGIN / "help.html").is_file()


def test_the_clusterings_and_the_dictionary_are_read_from_the_sheets(tmp_path):
    from cytoflowgui.services import metatable as gui
    _write_meta(tmp_path / "m.xlsx")
    assert gui.read_clusterings(tmp_path / "m.xlsx") == [("FlowSOM", "FlowSOM")]
    d = gui.read_dictionary(tmp_path / "m.xlsx")
    assert d["FlowSOM"]["cell type"] == [(1, "T cells"), (2, "B cells"), (3, "Monocytes")]
    assert d["FlowSOM"]["lineage"][1] == (2, "lymphoid")
    assert d["batch_no"] == {"batch": [(1, "b1")]}
    _write_meta(tmp_path / "old.xlsx", dictionary=False, analysis=False)
    assert gui.read_clusterings(tmp_path / "old.xlsx") is None and gui.read_dictionary(tmp_path / "old.xlsx") is None
    assert gui.read_clusterings(tmp_path / "nope.xlsx") is None


def test_the_form_lists_the_clustering_and_the_annotations(tool):
    assert tool.cluster_ch.currentText() == "FlowSOM"                   # the only clustering is proposed
    assert [tool.annotation.itemText(i) for i in range(tool.annotation.count())] == ["cell type", "lineage"]
    assert tool.annotation.currentText() == ""
    tool.mode.setCurrentIndex(tool.mode.findData("cluster"))
    assert "choose" in tool.cluster_note.text()
    assert tool.markers.markers() == ["FSC-A", "CD3"]                   # the panel, by antigen
    assert tool.markers.selected_pairs() == []


def test_the_annotation_popup_is_only_needed_with_several_annotations(make_tool, tmp_path):
    import openpyxl
    tool = make_tool()
    assert tool.annotation.isEnabled() is False                         # split by file: no cluster needed
    tool.mode.setCurrentIndex(tool.mode.findData("cluster"))
    assert tool.annotation.isEnabled()
    wb = openpyxl.load_workbook(tmp_path / "one-meta.xlsx")
    ws = wb["dictionary"]
    for row in [r for r in ws.iter_rows(min_row=2) if r[0].value == "lineage"][::-1]:
        ws.delete_rows(row[0].row)
    wb.save(tmp_path / "one-meta.xlsx")
    tool.flowbunch_dir.edit.setText("")
    tool.flowbunch_dir.edit.setText(str(tmp_path))
    assert tool.annotation.currentText() == "cell type" and not tool.annotation.isEnabled()
    assert tool.collect_parameters()["annotation"] == "cell type"


def test_split_by_file_needs_little(tool):
    assert tool.validate() is None
    p = tool.collect_parameters()
    assert p["by"] == "file" and p["groups"] == [] and p["fcs_file"] is None and p["file_channel"] == "file_no"
    assert p["fcs_colnames"] == [] and p["keep_analysis"] is True and p["file_name_col"] is None
    tool.file_ch.setEditText(" ")
    assert "number of the file" in tool.validate()


def test_form_checks_the_cluster_answers(tool, tmp_path):
    tool.mode.setCurrentIndex(tool.mode.findData("cluster"))
    assert "several annotations" in tool.validate()
    tool.annotation.setEditText("cell type")
    assert tool.validate() is None
    tool.cluster_ch.setEditText("")
    assert "clustering channel" in tool.validate()
    tool.cluster_ch.setEditText("file_no")
    assert "must differ" in tool.validate()
    tool.cluster_ch.setEditText("FlowSOM")
    tool.annotation.setEditText("lineage")                              # two clusters called 'lymphoid'
    assert "same name" in tool.validate()
    tool.name_by.setCurrentIndex(tool.name_by.findData("id_name"))
    assert tool.validate() is None
    (tmp_path / "two-flowBunch.rds").write_bytes(b"")
    assert "Several flowBunches" in tool.validate()
    tool.flowbunch_dir.edit.setText(str(tmp_path / "nope"))
    assert "Select the folder" in tool.validate()


def test_groups_are_checked(tool):
    tool.mode.setCurrentIndex(tool.mode.findData("file_cluster"))
    tool.annotation.setEditText("cell type")
    tool.set_groups([{"suffix": "T", "clusters": [1]}, {"suffix": "BM", "clusters": [2, 3]}])
    assert tool.validate() is None
    assert not tool.name_by.isEnabled() and tool.rest_row.isEnabled()
    assert tool.group_table.item(1, 1).text() == "2 B cells, 3 Monocytes"
    tool.set_groups([{"suffix": "", "clusters": [1]}])
    assert "needs a suffix" in tool.validate()
    tool.set_groups([{"suffix": "a", "clusters": []}])
    assert "no cluster" in tool.validate()
    tool.set_groups([{"suffix": "a", "clusters": [1]}, {"suffix": "A", "clusters": [2]}])
    assert "same file name" in tool.validate()
    tool.set_groups([{"suffix": "a", "clusters": [1, 2]}, {"suffix": "b", "clusters": [2]}])
    assert "several groups" in tool.validate()
    tool.set_groups([{"suffix": "other", "clusters": [1]}])
    tool.rest_suffix.setText("Other")
    assert "already has the suffix" in tool.validate()
    tool.write_rest.setChecked(False)
    assert tool.validate() is None
    tool.write_rest.setChecked(True)
    tool.rest_suffix.setText(" ")
    assert "suffix of the other clusters" in tool.validate()


def test_a_suffix_is_edited_in_the_table_and_a_group_removed(tool):
    tool.mode.setCurrentIndex(tool.mode.findData("cluster"))
    tool.set_groups([{"suffix": "a", "clusters": [1]}, {"suffix": "b", "clusters": [2]}])
    tool.group_table.item(0, 0).setText(" T cells ")
    assert tool.collect_parameters()["groups"][0]["suffix"] == "T cells"
    tool.group_table.selectRow(1)
    tool._remove_clicked()
    assert [g["suffix"] for g in tool._groups] == ["T cells"]


def test_the_dialog_blocks_the_clusters_of_the_other_groups(tool):
    from PySide6.QtCore import Qt
    dlg = _load().ClusterPickDialog([(1, "T cells"), (2, "B cells"), (3, "3")], [1], {2})
    flags = [dlg.list.item(i).flags() for i in range(3)]
    assert flags[1] == Qt.ItemFlag.NoItemFlags and flags[0] & Qt.ItemFlag.ItemIsUserCheckable
    assert dlg.chosen() == [1]
    dlg.list.item(2).setCheckState(Qt.CheckState.Checked)
    assert dlg.chosen() == [1, 3]
    assert dlg.list.item(2).text() == "3"                                # no name: the number only


def test_changing_the_clustering_forgets_the_groups(tool):
    tool.mode.setCurrentIndex(tool.mode.findData("cluster"))
    tool.set_groups([{"suffix": "a", "clusters": [1]}])
    tool.cluster_ch.setEditText("Other")
    assert tool._groups == [] and tool.group_table.rowCount() == 0


def test_without_sheets_the_channel_is_typed(make_tool):
    tool = make_tool(dictionary=False, analysis=False)
    assert "no sheet 'analysis'" in tool.folder_note.text()
    tool.mode.setCurrentIndex(tool.mode.findData("cluster"))
    assert "clustering channel" in tool.validate()
    tool.cluster_ch.setEditText("FlowSOM")
    assert tool.validate() is None                                       # R checks the annotation
    assert tool.collect_parameters()["annotation"] is None and tool._levels() == []
    tool.set_groups([{"suffix": "a", "clusters": [4]}])
    assert tool.validate() is None


def test_default_and_round_trip_parameters(tool, tmp_path):
    tool.file_name.setText("sample_id")
    tool.mode.setCurrentIndex(tool.mode.findData("file_cluster"))
    tool.annotation.setEditText("cell type")
    tool.set_groups([{"suffix": "T", "clusters": [1]}, {"suffix": "BM", "clusters": [2, 3]}])
    tool.rest_suffix.setText("rest")
    tool.markers.set_selected(["CD3"])
    tool.keep_analysis.setChecked(False)
    p = tool.collect_parameters()
    assert p["by"] == "file_cluster" and p["cluster_channel"] == "FlowSOM" and p["annotation"] == "cell type"
    assert p["groups"] == [{"suffix": "T", "clusters": [1]}, {"suffix": "BM", "clusters": [2, 3]}]
    assert p["remaining"] == "rest" and p["fcs_colnames"] == ["B1-A"] and p["keep_analysis"] is False
    assert p["file_name_col"] == "sample_id"

    tool.set_groups([])
    tool.mode.setCurrentIndex(0)
    tool.keep_analysis.setChecked(True)
    assert tool.apply_parameters(p) == []
    assert tool.collect_parameters() == p
    p["remaining"] = None
    tool.apply_parameters(p)
    assert tool.collect_parameters()["remaining"] is None and not tool.rest_suffix.isEnabled()
    warns = tool.apply_parameters({**p, "groups": [{"suffix": "x", "clusters": [9]}], "fcs_colnames": ["nope"]})
    assert any("9" in w for w in warns) and any("nope" in w for w in warns)
    assert tool.apply_parameters({"flowbunch_dir": "/nope"})[0].startswith("flowBunch folder not found")
    assert tool.collect_parameters()["name_by"] == "name"


def test_split_by_file_sends_no_group(tool):
    tool.set_groups([{"suffix": "a", "clusters": [1]}])
    assert tool.collect_parameters()["groups"] == []                    # R refuses groups without a cluster split


def test_cells_in_an_fcs_file_give_the_channels(tool, tmp_path):
    from cytoflowgui.services import fcs
    fake = [fcs.Channel("FSC-A", ""), fcs.Channel("B1-A", "CD3"), fcs.Channel("file_no", ""),
            fcs.Channel("cell_no", ""), fcs.Channel("Leiden", "")]
    path = tmp_path / "cells.fcs"
    path.write_bytes(b"")
    import cytoflowgui.services.fcs as fcs_module
    original = fcs_module.read_channels
    fcs_module.read_channels = lambda p: fake
    try:
        tool.fcs.edit.setText(str(path))
    finally:
        fcs_module.read_channels = original
    assert [tool.cluster_ch.itemText(i) for i in range(tool.cluster_ch.count())][:1] == ["FlowSOM"]
    assert "Leiden" in [tool.cluster_ch.itemText(i) for i in range(tool.cluster_ch.count())]
    assert tool.markers.markers() == ["CD3"]                            # the marker names of the file
    assert tool.collect_parameters()["fcs_file"] == str(path.resolve())
    path.unlink()
    assert "does not exist" in tool.validate()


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
    """Each argument given to fb_split_fcs() exists, and each parameter of the form is passed."""
    rmd = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    call = re.search(r"fb_split_fcs\((.*?)\n  \),", rmd, re.S).group(1)
    given = dict(re.findall(r"(\w+) = ([\w$()]+)", call))
    signature = re.search(r"fb_split_fcs <- function\((.*?)\n\) \{", R_SOURCE.read_text(encoding="utf-8"), re.S)
    formals = set(re.findall(r"^\s+(\w+)(?:,| =)", signature.group(1), re.M)) | {"fb"}
    assert set(given) <= formals, set(given) - formals
    for arg, param in {"by": "by", "fcs_file": "fcs_file", "file_channel": "file_channel",
                       "cluster_channel": "cluster_channel", "annotation": "annotation", "name_by": "name_by",
                       "groups": "groups", "remaining": "remaining", "file_name_col": "file_name_col"}.items():
        assert given[arg] == f"cfg${param}", arg
    assert given["outdir"] == "fcs_dir" and given["fcs_colnames"] == "fcs_colnames"
