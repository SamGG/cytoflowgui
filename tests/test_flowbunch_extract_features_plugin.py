"""The 'Extract cluster features' plugin of the plugins repository: its form and its script must agree.
No R is needed."""
import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "cytoflowplugins" / "plugins" / "flowbunch_extract_features"
R_SOURCE = ROOT / "cytoElements" / "R" / "fb_features.R"

pytestmark = pytest.mark.skipif(not PLUGIN.is_dir(), reason="the plugins repository is not next to this one")


def _load():
    spec = importlib.util.spec_from_file_location("fbfeatures_gui", PLUGIN / "gui.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write_meta(path, dictionary=True, analysis=True, annotations=("cell type", "lineage")):
    """The sheets of <name>-meta.xlsx: a clustering with annotations, and a reduction."""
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
    ws.append(["R1-A", "CD4"])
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
        for annotation in annotations:
            for level, label in enumerate(["x", "y", "z"], 1):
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
        t = _load().FlowBunchExtractFeaturesTool(read_manifest(PLUGIN), ToolContext(lambda: None, None))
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
    assert [(i.param, i.folder, i.lineage, i.kind) for i in m.inputs] == [("flowbunch_dir", True, True, "flowbunch")]
    assert {"cytoElements", "knitr", "jsonlite", "DT", "writexl"} <= set(m.requires_r)
    assert m.r_min["cytoElements"] == "0.2.0" and m.min_app == "0.16.0"
    assert m.order == 250
    assert (PLUGIN / "help.html").is_file()


def test_the_form_lists_the_clustering_the_annotations_and_the_markers(tool):
    assert tool.cluster_ch.currentText() == "FlowSOM"                   # the only clustering is proposed
    assert [tool.annotation.itemText(i) for i in range(tool.annotation.count())] == ["cell type", "lineage"]
    assert tool.annotation.currentText() == "" and tool.annotation.isEnabled()
    assert "choose" in tool.cluster_note.text()
    assert tool.lineage.markers() == ["FSC-A", "CD3", "CD4"] == tool.functional.markers()
    assert tool.lineage.selected_pairs() == [] and tool.functional.selected_pairs() == []


def test_one_annotation_is_used_without_asking(make_tool):
    tool = make_tool(annotations=("cell type",))
    assert tool.annotation.currentText() == "cell type" and not tool.annotation.isEnabled()
    assert tool.cluster_note.text() == ""
    tool = make_tool(annotations=("",))                                   # one, without a name
    assert tool.annotation.currentText() == "(unnamed)" and tool.collect_parameters()["annotation"] is None


def test_validation(tool):
    assert "lineage" in tool.validate() or "annotations" in tool.validate()
    tool.annotation.setEditText("lineage")
    assert tool.validate() == "Select at least one lineage marker."
    tool.lineage.set_selected(["CD3"])
    assert tool.validate() is None                                       # no functional marker is fine
    tool.annotation.setEditText("")
    assert "several annotations" in tool.validate()


def test_the_folder_and_the_clustering_are_needed(make_tool, tmp_path):
    t = make_tool(meta=False)
    assert "No clustering" in t.validate()                              # no sheet: nothing is listed
    t = make_tool(analysis=False)
    assert "No clustering" in t.validate()
    t.cluster_ch.setEditText("FlowSOM")                                  # typed
    t.annotation.setEditText("x")
    t.lineage.set_selected([])
    assert t.validate() == "Select at least one lineage marker."
    t.flowbunch_dir.edit.setText(str(tmp_path / "nope"))
    assert "Select the folder" in t.validate()
    (tmp_path / "two-flowBunch.rds").write_bytes(b"")
    t.flowbunch_dir.edit.setText(str(tmp_path))
    assert "Several flowBunches" in t.validate()


def test_the_minimum_of_cells_needs_a_functional_marker(tool):
    assert not tool.min_cells.isEnabled()
    tool.functional.set_selected(["CD4"])
    tool.functional.changed.emit()
    assert tool.min_cells.isEnabled()


def test_default_and_round_trip_parameters(tool, tmp_path):
    tool.annotation.setEditText("lineage")
    tool.lineage.set_selected(["CD3"])
    p = tool.collect_parameters()
    assert p == {"flowbunch_dir": str(tmp_path.resolve()), "file_name_col": None, "cluster_channel": "FlowSOM",
                 "annotation": "lineage", "transform": False, "lineage": ["B1-A"], "functional": [], "min_cells": 10,
                 "include_unassigned": True, "long_format": "csv"}
    tool.functional.set_selected(["CD4"])
    tool.file_name.setText("sample_id")
    tool.min_cells.setValue(25)
    tool.include_unassigned.setChecked(False)
    tool.transform.setChecked(True)
    tool.long_format.setCurrentIndex(tool.long_format.findData("xlsx"))
    p = tool.collect_parameters()
    assert p["functional"] == ["R1-A"] and p["file_name_col"] == "sample_id" and p["min_cells"] == 25
    assert p["include_unassigned"] is False and p["long_format"] == "xlsx" and p["transform"] is True

    from cytoflowgui.api import ToolContext
    from cytoflowgui.manifest import read_manifest
    other = _load().FlowBunchExtractFeaturesTool(read_manifest(PLUGIN), ToolContext(lambda: None, None))
    assert other.apply_parameters(p) == []
    assert other.collect_parameters() == p
    warns = other.apply_parameters({**p, "lineage": ["CD3", "nope"], "functional": ["zzz"]})
    assert any("Lineage markers not found: nope" in w for w in warns)
    assert any("Functional markers not found: zzz" in w for w in warns)


def test_a_rerun_with_unknown_values_falls_back_to_the_defaults(tool):
    assert tool.apply_parameters({"flowbunch_dir": str(tool.flowbunch_dir.path()), "min_cells": "many",
                                  "long_format": "parquet"}) == []
    p = tool.collect_parameters()
    assert p["min_cells"] == 10 and p["long_format"] == "csv" and p["include_unassigned"] is True
    assert p["transform"] is False


def test_the_transformation_row_comes_just_before_the_lineage_markers(tool):
    form = tool.form
    row_transform = form.getWidgetPosition(tool.transform)[0]
    labels = [form.itemAt(r, form.ItemRole.LabelRole) for r in range(form.rowCount())]
    texts = [item.widget().text() if item and item.widget() and hasattr(item.widget(), "text") else ""
             for item in labels]
    assert texts[row_transform] == "Transformation:"
    assert texts[row_transform + 1].startswith("Lineage markers")


def test_the_script_transforms_the_markers_only_when_asked():
    rmd = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    assert "if (isTRUE(cfg$transform))" in rmd
    assert rmd.index("fb_marker_values(fb0, markers)") < rmd.index("fb_features(\n")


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
    """Each argument given to fb_features() exists, and each parameter of the form is passed."""
    rmd = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    call = re.search(r"fb_features\((.*?)\n  \),", rmd, re.S).group(1)
    given = dict(re.findall(r"(\w+) = ([\w$()\.]+(?:\(cfg\$\w+\))?)", call))
    signature = re.search(r"fb_features <- function\((.*?)\n\) \{", R_SOURCE.read_text(encoding="utf-8"), re.S)
    formals = set(re.findall(r"^\s+(\w+)(?:,| =)", signature.group(1), re.M)) | {"fb"}
    assert set(given) <= formals, set(given) - formals
    assert given["cluster_channel"] == "cfg$cluster_channel" and given["annotation"] == "cfg$annotation"
    assert given["file_name_col"] == "cfg$file_name_col"
    assert given["lineage"] == "lineage" and given["functional"] == "functional"
    assert given["min_cells"] == "as.integer(cfg$min_cells)"
    assert "isTRUE(cfg$include_unassigned)" in call
