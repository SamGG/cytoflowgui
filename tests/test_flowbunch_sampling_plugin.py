"""The 'Design sampling counts' plugin of the plugins repository: its form and its script must agree.
No R is needed."""
import importlib.util
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "cytoflowplugins" / "plugins" / "flowbunch_sampling"
R_SOURCE = ROOT / "cytoElements" / "R" / "fb_sampling.R"

pytestmark = pytest.mark.skipif(not PLUGIN.is_dir(), reason="the plugins repository is not next to this one")


def _load():
    spec = importlib.util.spec_from_file_location("fbsampling_gui", PLUGIN / "gui.py")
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
    t = _load().FlowBunchSamplingTool(read_manifest(PLUGIN), ToolContext(lambda: None, None))
    (tmp_path / "one-flowBunch.rds").write_bytes(b"")
    t.flowbunch_dir.edit.setText(str(tmp_path))
    t.suffix.setText("run1")
    return t


def test_manifest_is_valid():
    pytest.importorskip("PySide6")
    from cytoflowgui.manifest import read_manifest
    m = read_manifest(PLUGIN)
    assert m.error is None and not m.user
    assert [(i.param, i.folder, i.lineage) for i in m.inputs] == [("flowbunch_dir", True, True)]
    assert {"cytoElements", "ggplot2", "knitr", "jsonlite", "DT"} <= set(m.requires_r)


def test_weights_are_parsed_from_the_text():
    parse = _load().parse_weights
    assert parse("", "Batch") is None and parse("  ", "Batch") is None
    assert parse("ctrl=1, treated=2.5", "Condition") == {"ctrl": 1.0, "treated": 2.5}
    assert parse("a = 1;b=0.5\nc=3", "Batch") == {"a": 1.0, "b": 0.5, "c": 3.0}
    assert parse("my label=2", "Batch") == {"my label": 2.0}
    assert parse("a=b=2", "Batch") == {"a=b": 2.0}                          # the last '=' separates the number
    for bad in ("a", "=2", "a=", "a=x", "a=-1", "a=nan", "a=inf", "a=1,a=2"):
        with pytest.raises(ValueError):
            parse(bad, "Batch")
    assert _load().format_weights({"a": 1.0, "b": 2.5}) == "a=1, b=2.5"


def test_the_advanced_section_is_folded_until_opened(tool):
    assert tool.advanced.body.isHidden()
    tool.advanced.toggle.setChecked(True)
    assert not tool.advanced.body.isHidden()
    tool.advanced.toggle.setChecked(False)
    assert tool.advanced.body.isHidden()


def test_form_checks_the_answers(tool, tmp_path):
    assert tool.validate() is None
    tool.suffix.setText("")
    assert "name for the design" in tool.validate()
    tool.suffix.setText("a b")
    assert "letters, digits" in tool.validate()
    tool.suffix.setText("run1")
    tool.count_col.setText(" ")
    assert "number of cells" in tool.validate()
    tool.count_col.setText("TOT")
    tool.cond_weights.setText("ctrl")
    assert "label=number" in tool.validate()
    tool.cond_weights.setText("ctrl=1")
    tool.cond_col.setText("")
    assert "need a condition column" in tool.validate()
    tool.cond_col.setText("condition")
    tool.batch_weights.setText("b1=1")
    tool.batch_col.setText("")
    assert "need a batch column" in tool.validate()
    tool.batch_col.setText("batch")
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
    assert p["total_cells"] == 100000 and p["suffix"] == "run1" and p["count_col"] == "TOT"
    assert p["cond_col"] == "condition" and p["batch_col"] == "batch"
    assert p["file_weight_col"] is None and p["cond_weights"] is None and p["batch_weights"] is None
    assert p["incomplete"] == "warn" and p["seed"] is None


def test_parameters_round_trip_and_open_the_advanced_section(tool):
    tool.total_cells.setValue(250000)
    tool.batch_col.setText("")                                              # a level turned off
    tool.file_weight_col.setText("w")
    tool.cond_weights.setText("ctrl=1, treated=2")
    tool.incomplete.setCurrentIndex(tool.incomplete.findData("common"))
    tool.seed.setText("7")
    p = tool.collect_parameters()
    assert p["batch_col"] is None and p["cond_weights"] == {"ctrl": 1.0, "treated": 2.0}
    assert p["incomplete"] == "common" and p["seed"] == 7 and p["total_cells"] == 250000

    tool.advanced.set_open(False)
    tool.batch_col.setText("batch")
    assert tool.apply_parameters(p) == []
    assert tool.collect_parameters() == p
    assert not tool.advanced.body.isHidden()                                # the saved options are visible
    assert tool.apply_parameters({"flowbunch_dir": "/nope"})[0].startswith("flowBunch folder not found")
    # a step saved with the condition level off keeps it off; a missing key keeps the default
    tool.apply_parameters({"cond_col": None})
    assert tool.cond_col.text() == "" and tool.batch_col.text() == "batch"


def test_every_parameter_of_the_form_is_used_by_the_script(tool):
    rmd = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    used = set(re.findall(r"cfg\$(\w+)", rmd))
    assert set(tool.collect_parameters()) <= used
    assert {"data_dir", "helpers_dir"} <= used
    assert 'source(file.path(cfg$helpers_dir, "helpers.R"), local = TRUE)' in rmd
    assert 'child = file.path(cfg$helpers_dir, "footer.Rmd")' in rmd
    assert re.search(r'params:\s*\n\s+params_file: ""', rmd)


@pytest.mark.skipif(not R_SOURCE.is_file(), reason="cytoElements is not next to this one")
def test_the_call_of_the_script_matches_the_r_function():
    """Each argument given to fb_alloc_files() exists, and each column parameter has its own."""
    rmd = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    call = re.search(r"fb_alloc_files\((.*?)\n  \),", rmd, re.S).group(1)
    given = dict(re.findall(r"(\w+) = ([\w$()]+)", call))
    signature = re.search(r"fb_alloc_files <- function\((.*?)\n\) \{", R_SOURCE.read_text(encoding="utf-8"), re.S)
    formals = set(re.findall(r"^\s+(\w+)(?:,| =)", signature.group(1), re.M)) | {"obj"}
    assert set(given) <= formals, set(given) - formals
    assert {"N", "n_col", "batch_col", "cond_col", "w_col", "batch_w", "cond_w", "incomplete", "seed",
            "suffix"} <= set(given)
    assert given["N"] == "cfg$total_cells" and given["suffix"] == "cfg$suffix"
    assert given["incomplete"] == "cfg$incomplete" and given["w_col"] == "cfg$file_weight_col"
    # the weights come from the JSON as named lists: they are turned into named vectors
    assert "unlist(cfg$batch_weights)" in call and "unlist(cfg$cond_weights)" in call
