"""Interactive plugins whose editor is a Python program, with an optional R preparation first:
prepare (R) -> interactive (Python) -> render (R). Driven with a fake runner; one test runs a real Python
editor (no R needed)."""
import json
import sys
from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from cytoflowgui.manifest import read_manifest
from cytoflowgui.services import runner as runner_module
from cytoflowgui.services.runmanager import RunManager
from cytoflowgui.services.runner import python_executable
from cytoflowgui.services.workspace import Workspace
from helpers import make_plugin
from test_interactive import FakeRunner, answer, qapp, wait_until  # noqa: F401 - fixtures and helpers

SECTION = '\n[interactive]\npython = "launch.py"\nprepare = "prepare.R"\n'


def python_plugin(root: Path, plugin_id="refine", section=SECTION, launch="# the editor\n") -> Path:
    d = make_plugin(root, plugin_id, inputs=section)
    (d / "launch.py").write_text(launch, encoding="utf-8")
    (d / "prepare.R").write_text("# writes the inputs of the editor\n", encoding="utf-8")
    return d


@pytest.fixture
def setup(qapp, tmp_path):  # noqa: F811
    manifest = read_manifest(python_plugin(tmp_path / "plugins"))
    Workspace.create(tmp_path / "ws")
    rm = RunManager()
    rm.python = "the-python"
    runners = []
    rm.runner_factory = lambda parent: runners.append(FakeRunner(parent)) or runners[-1]
    rm.set_workspace(Workspace.open(tmp_path / "ws"))
    finished, ready = [], []
    rm.run_finished.connect(finished.append)
    rm.interactive_ready.connect(lambda sid, url: ready.append(url))
    yield rm, manifest, runners, finished, ready
    rm.shutdown()


# ---- the manifest
def test_manifest_with_a_python_editor_and_a_preparation(tmp_path):
    m = read_manifest(python_plugin(tmp_path))
    assert m.error is None and m.interactive and m.interactive_app == ""
    assert (m.interactive_python, m.interactive_prepare) == ("launch.py", "prepare.R")
    assert "shiny" not in m.requires_r                 # no Shiny app: no shiny needed


@pytest.mark.parametrize("section, message", [
    ('\n[interactive]\npython = "nope.py"\n', "Python file not found"),
    ('\n[interactive]\npython = "launch.py"\nprepare = "nope.R"\n', "Preparation script not found"),
    ('\n[interactive]\npython = "launch.py"\napp = "app"\n', "either app"),
    ('\n[interactive]\nprepare = "prepare.R"\n', "either app"),
    ('\n[interactive]\npython = ""\n', "non-empty"),
    ('\n[interactive]\npython = "../launch.py"\n', "Python file not found"),
])
def test_manifest_refuses_bad_sections(tmp_path, section, message):
    d = python_plugin(tmp_path, section=section)
    (d.parent / "launch.py").write_text("# beside the plugin, not in it\n")
    assert message in read_manifest(d).error


def test_python_executable_prefers_the_console_python(monkeypatch, tmp_path):
    for name in ("pythonw.exe", "python.exe"):
        (tmp_path / name).write_text("")
    monkeypatch.setattr(runner_module.sys, "executable", str(tmp_path / "pythonw.exe"))
    assert python_executable() == str(tmp_path / "python.exe")
    (tmp_path / "python.exe").unlink()
    assert python_executable() == str(tmp_path / "pythonw.exe")
    monkeypatch.setattr(runner_module.sys, "executable", str(tmp_path / "other"))
    assert python_executable() == str(tmp_path / "other")


# ---- the stages
def test_prepare_then_python_then_render(setup):
    rm, m, runners, finished, ready = setup
    step = rm.start("Rscript", m, {"a": 1})
    r = runners[0]
    d = rm.registry.step_dir(step)
    params = str((d / "run_parameters.json").resolve())
    assert r.calls[0] == ("app", "Rscript", [str((m.dir / "prepare.R").resolve()), params])
    assert step.stage == "prepare" and not rm.has_web_editor(step.id)
    cfg = json.loads((d / "run_parameters.json").read_text(encoding="utf-8"))
    assert cfg["interactive_result"] == (d / "interactive_result.json").as_posix()

    r.finished.emit(0)
    assert r.calls[1] == ("app", "the-python", ["-I", "-X", "utf8", str((m.dir / "launch.py").resolve()), params])
    assert step.stage == "interactive" and not rm.has_web_editor(step.id)
    r.output.emit("CYTOFLOW_READY http://127.0.0.1:4242/?token=abc\n")    # only a Shiny app is listened to
    assert not ready and rm.url_of(step.id) == ""

    answer(rm, step, status="applied", codes_file="interactive_result.i16")
    r.finished.emit(0)
    assert r.calls[2][0] == "render" and step.stage == "render"
    r.finished.emit(0)
    assert finished[0].status == "ok" and finished[0].stage == ""
    log = (d / "console.log").read_text(encoding="utf-8")
    assert log.index("prepare stage") < log.index("its own window") < log.index("render stage")


def test_a_failed_preparation_stops_the_step(setup):
    rm, m, runners, finished, _ = setup
    step = rm.start("Rscript", m, {})
    runners[0].finished.emit(1)
    assert finished[0].status == "failed" and finished[0].exit_code == 1 and finished[0].stage == ""
    assert len(runners[0].calls) == 1
    assert "preparation failed" in (rm.registry.step_dir(step) / "console.log").read_text(encoding="utf-8")


def test_cancel_during_the_preparation(setup):
    rm, m, runners, finished, _ = setup
    step = rm.start("Rscript", m, {})
    rm.cancel(step.id)
    assert runners[0].killed and finished[0].status == "cancelled" and len(runners[0].calls) == 1


@pytest.mark.parametrize("code, content, status", [
    (0, {"status": "cancelled"}, "cancelled"),
    (0, None, "cancelled"),
    (1, {"status": "applied"}, "failed"),
])
def test_the_end_of_the_python_editor(setup, code, content, status):
    rm, m, runners, finished, _ = setup
    step = rm.start("Rscript", m, {})
    runners[0].finished.emit(0)
    if content:
        answer(rm, step, **content)
    runners[0].finished.emit(code)
    assert finished[0].status == status and [c[0] for c in runners[0].calls] == ["app", "app"]


def test_no_timeout_for_a_python_editor(setup):
    rm, m, runners, finished, _ = setup
    rm.ready_timeout_ms = 50
    rm.start("Rscript", m, {})
    runners[0].finished.emit(0)
    wait_until(lambda: False, 0.3)
    assert not runners[0].killed and not finished


def test_without_preparation_the_editor_comes_first(qapp, tmp_path):  # noqa: F811
    m = read_manifest(python_plugin(tmp_path / "p", section='\n[interactive]\npython = "launch.py"\n'))
    Workspace.create(tmp_path / "ws")
    rm = RunManager()
    runners = []
    rm.runner_factory = lambda parent: runners.append(FakeRunner(parent)) or runners[-1]
    rm.set_workspace(Workspace.open(tmp_path / "ws"))
    step = rm.start("Rscript", m, {})
    assert step.stage == "interactive" and runners[0].calls[0][1] == python_executable()
    rm.shutdown()


# ---- a real Python editor (the Python of the tests), without R
LAUNCH = '''import json, sys
cfg = json.load(open(sys.argv[1], encoding="utf-8"))
print("editor of", cfg["plugin_id"], "é", flush=True)
with open(cfg["interactive_result"], "w", encoding="utf-8") as f:
    json.dump({"format": 1, "status": "cancelled"}, f)
'''


def test_a_real_python_editor(qapp, tmp_path):  # noqa: F811
    d = python_plugin(tmp_path / "plugins", "real", section='\n[interactive]\npython = "launch.py"\n',
                      launch=LAUNCH)
    m = read_manifest(d)
    Workspace.create(tmp_path / "ws")
    rm = RunManager()
    rm.python = sys.executable
    rm.set_workspace(Workspace.open(tmp_path / "ws"))
    finished = []
    rm.run_finished.connect(finished.append)
    try:
        step = rm.start("Rscript-not-needed", m, {})
        assert wait_until(lambda: finished, 60)
        log = (rm.registry.step_dir(step) / "console.log").read_text(encoding="utf-8")
        assert finished[0].status == "cancelled", log
        assert "editor of real é" in log
    finally:
        rm.shutdown()
