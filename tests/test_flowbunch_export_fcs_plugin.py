"""The 'Export cells to FCS' plugin of the plugins repository: its form and its script must agree.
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


@pytest.fixture
def tool(tmp_path):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from cytoflowgui.api import ToolContext
    from cytoflowgui.manifest import read_manifest
    QApplication.instance() or QApplication([])
    t = _load().FlowBunchExportFcsTool(read_manifest(PLUGIN), ToolContext(lambda: None, None))
    (tmp_path / "one-flowBunch.rds").write_bytes(b"")
    t.flowbunch_dir.edit.setText(str(tmp_path))
    t.counts_col.setText("sampling_counts_run1")
    return t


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


def test_the_advanced_section_is_folded_until_opened(tool):
    assert tool.advanced.body.isHidden()
    tool.advanced.toggle.setChecked(True)
    assert not tool.advanced.body.isHidden()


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
    assert p["annotate"] is None and p["seed"] is None and p["transform"] is False


def test_parameters_round_trip_and_open_the_advanced_section(tool):
    tool.by.setCurrentIndex(tool.by.findData("file"))
    tool.cond_col.setText("")                                               # a level turned off
    tool.annotate.setText("batch, site")
    tool.seed.setText("7")
    tool.transform.setChecked(True)
    p = tool.collect_parameters()
    assert p["by"] == "file" and p["cond_col"] is None and p["annotate"] == ["batch", "site"]
    assert p["seed"] == 7 and p["transform"] is True

    tool.advanced.set_open(False)
    tool.cond_col.setText("condition")
    assert tool.apply_parameters(p) == []
    assert tool.collect_parameters() == p
    assert not tool.advanced.body.isHidden()                                # the saved options are visible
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
