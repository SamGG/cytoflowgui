"""The JSON read by the R scripts: paths are written with '/', whatever the system. No R is needed:
the process runner is replaced by a stand-in."""
import json
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from cytoflowgui.manifest import read_manifest
from cytoflowgui.services import runmanager
from cytoflowgui.services.runmanager import RunManager, _posix
from cytoflowgui.services.workspace import Workspace

from helpers import make_plugin


class FakeRunner(QObject):
    output = Signal(str)
    finished = Signal(int)
    started_with = []

    def start(self, *args):
        FakeRunner.started_with.append(args)

    def cancel(self):
        pass

    def wait(self, ms=0):
        return True


@pytest.fixture
def started(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    monkeypatch.setattr(runmanager, "RScriptRunner", FakeRunner)
    ws = Workspace.create(tmp_path / "ws")
    rm = RunManager()
    rm.set_workspace(Workspace.open(ws.root))
    manifest = read_manifest(make_plugin(
        tmp_path / "plugins", "demo",
        inputs='\n[[inputs]]\nparam = "fcs_dir"\nkind = "fcs"\nfolder = true\n'
               '\n[[inputs]]\nparam = "maps"\nkind = "table"\n'))
    yield rm, manifest
    rm.set_workspace(None)
    rm.shutdown()


def _cfg(rm, step):
    return json.loads((rm.registry.step_dir(step) / "run_parameters.json").read_text(encoding="utf-8"))


def test_posix_turns_separators_into_slashes():
    assert _posix("C:\\data\\x/a.fcs") == ("C:/data/x/a.fcs" if _is_windows() else "C:\\data\\x/a.fcs")
    assert _posix("") == "" and _posix("  ") == "  "
    assert _posix(["a/b", ""]) == ["a/b", ""]
    assert _posix(3) == 3 and _posix(None) is None and _posix(True) is True


def _is_windows():
    return Path("C:\\x").as_posix() == "C:/x"


@pytest.mark.skipif(not _is_windows(), reason="backslashes are separators on Windows only")
def test_windows_paths_are_written_with_slashes(started, tmp_path):
    rm, manifest = started
    step = rm.start("Rscript", manifest, {"fcs_dir": "C:\\data\\fcs", "maps": ["C:\\a\\m1.xlsx", "D:/b/m2.xlsx"],
                                          "note": "a\\b", "n": 2})
    cfg = _cfg(rm, step)
    assert cfg["fcs_dir"] == "C:/data/fcs" and cfg["maps"] == ["C:/a/m1.xlsx", "D:/b/m2.xlsx"]
    assert cfg["note"] == "a\\b" and cfg["n"] == 2                  # only the declared inputs are paths
    d = rm.registry.step_dir(step)
    for key, expected in (("step_dir", d), ("data_dir", d / "data"), ("reports_dir", d / "reports"),
                          ("workspace_dir", rm.registry.ws.root), ("helpers_dir", runmanager.HELPERS_DIR)):
        assert cfg[key] == expected.as_posix() and "\\" not in cfg[key]
    # what the plugin gave is what the step keeps, for Re-run
    assert rm.registry.steps[step.id].params["fcs_dir"] == "C:\\data\\fcs"


def test_context_folders_have_no_backslash_and_exist_for_the_script(started):
    rm, manifest = started
    step = rm.start("Rscript", manifest, {"fcs_dir": "", "maps": None})
    cfg = _cfg(rm, step)
    assert all("\\" not in cfg[k] for k in ("step_dir", "data_dir", "reports_dir", "workspace_dir", "helpers_dir"))
    assert cfg["fcs_dir"] == "" and cfg["maps"] is None             # empty values stay as they are
    assert (Path(cfg["helpers_dir"]) / "helpers.R").is_file()
    assert Path(cfg["step_dir"]).is_dir()
