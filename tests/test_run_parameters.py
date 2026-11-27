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


# ---- the knit-ready copy of the script ---------------------------------------------------------
from cytoflowgui.services.runmanager import knit_ready_script

HEADER = '---\ntitle: "T"\nparams:\n  params_file: ""\n---\n\n```{r}\ncfg <- jsonlite::read_json(params$params_file)\n```\n'


def test_params_file_is_set_in_the_header_only():
    out = knit_ready_script(HEADER, "C:/ws/step/run_parameters.json")
    lines, original = out.split("\n"), HEADER.split("\n")
    assert len(lines) == len(original)                               # same line numbers as the plugin script
    assert lines[3].startswith('  params_file: "C:/ws/step/run_parameters.json"')
    assert [l for i, l in enumerate(lines) if i != 3] == [l for i, l in enumerate(original) if i != 3]
    assert "params$params_file" in out                               # the code is untouched


def test_header_without_params_file_gives_none():
    assert knit_ready_script('---\ntitle: "T"\n---\n\ntext\n', "x.json") is None
    assert knit_ready_script("no header\n", "x.json") is None
    assert knit_ready_script('---\nparams_file: ""\n---\n', "x.json") is None    # not under params:


def test_crlf_and_quotes():
    out = knit_ready_script(HEADER.replace("\n", "\r\n"), 'a "b"/run.json')
    assert '  params_file: "a \\"b\\"/run.json"' in out and out.count("\r\n") == HEADER.count("\n")


def test_no_copy_by_default(started):
    rm, manifest = started
    step = rm.start("Rscript", manifest, {"fcs_dir": "", "maps": None})
    assert not (rm.registry.step_dir(step) / "demo.Rmd").exists()


def test_copy_is_ready_to_knit(started):
    rm, manifest = started
    (manifest.dir / manifest.rmd).write_text(HEADER, encoding="utf-8")
    rm.keep_script = True
    step = rm.start("Rscript", manifest, {"fcs_dir": "", "maps": None})
    d = rm.registry.step_dir(step)
    copy = (d / "demo.Rmd").read_text(encoding="utf-8")
    assert f'params_file: "{(d / "run_parameters.json").resolve().as_posix()}"' in copy
    assert Path(copy.split('params_file: "')[1].split('"')[0]).is_file()      # it leads to the JSON of the step
    assert (manifest.dir / manifest.rmd).read_text(encoding="utf-8") == HEADER   # the plugin's script is untouched


def test_copy_never_stops_the_run(started):
    rm, manifest = started
    (manifest.dir / manifest.rmd).write_text("no header\n", encoding="utf-8")       # nothing to set
    rm.keep_script = True
    step = rm.start("Rscript", manifest, {"fcs_dir": "", "maps": None})
    d = rm.registry.step_dir(step)
    assert not (d / "demo.Rmd").exists() and FakeRunner.started_with       # the run did start
    assert "no knit-ready script kept" in (d / "console.log").read_text(encoding="utf-8")
