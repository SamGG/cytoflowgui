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
    assert "No flowBunch snapshot" in tool.validate()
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
