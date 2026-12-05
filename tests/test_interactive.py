"""Interactive plugins: a Shiny app first, then the script of the plugin. The stages are driven with a fake
runner (no R); one end-to-end test runs a real app when R and shiny are there."""
import json
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QCoreApplication, QObject, Signal
from PySide6.QtWidgets import QApplication

from cytoflowgui import API_VERSION
from cytoflowgui.manifest import read_manifest
from cytoflowgui.services import runmanager
from cytoflowgui.services.runmanager import RunManager
from cytoflowgui.services.runner import R_APP_EXPR
from cytoflowgui.services.workspace import Workspace
from helpers import make_plugin


class FakeRunner(QObject):
    """Records what the run manager asks for, and lets the test say how the process ended."""
    output = Signal(str)
    finished = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.calls = []
        self.killed = False

    def start(self, rscript, rmd, params_file, out_dir, report_name="report.html"):
        self.calls.append(("render", rscript, rmd, params_file, out_dir, report_name))

    def start_args(self, rscript, args):
        self.calls.append(("app", rscript, args))

    def cancel(self):
        self.killed = True
        self.finished.emit(-1)

    def wait(self, msecs=5000):
        return True


@pytest.fixture(scope="module")
def qapp():
    yield QApplication.instance() or QApplication([])


def interactive_plugin(root: Path, plugin_id="editor") -> Path:
    d = make_plugin(root, plugin_id, inputs='\n[interactive]\napp = "app"\n')
    (d / "app").mkdir()
    (d / "app" / "app.R").write_text("# an app\n")
    return d


@pytest.fixture
def setup(qapp, tmp_path):
    manifest = read_manifest(interactive_plugin(tmp_path / "plugins"))
    Workspace.create(tmp_path / "ws")
    rm = RunManager()
    runners = []
    rm.runner_factory = lambda parent: runners.append(FakeRunner(parent)) or runners[-1]
    rm.set_workspace(Workspace.open(tmp_path / "ws"))
    finished, ready = [], []
    rm.run_finished.connect(finished.append)
    rm.interactive_ready.connect(lambda sid, url: ready.append((sid, url)))
    yield rm, manifest, runners, finished, ready
    rm.shutdown()


def wait_until(cond, timeout=30):
    end = time.time() + timeout
    while time.time() < end:
        QCoreApplication.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


def answer(rm, step, **content):
    (rm.registry.step_dir(step) / "interactive_result.json").write_text(json.dumps(content), encoding="utf-8")


# ---- the manifest
def test_manifest_with_an_interactive_app(tmp_path):
    m = read_manifest(interactive_plugin(tmp_path))
    assert m.error is None and m.interactive_app == "app"
    assert "shiny" in m.requires_r                     # the core needs it to start the app


def test_manifest_without_interactive_is_unchanged(tmp_path):
    m = read_manifest(make_plugin(tmp_path, "plain"))
    assert m.error is None and m.interactive_app == "" and "shiny" not in m.requires_r


def test_manifest_refuses_a_missing_or_outside_app(tmp_path):
    d = make_plugin(tmp_path, "a", inputs='\n[interactive]\napp = "nope"\n')
    assert "Shiny app not found" in read_manifest(d).error
    d = make_plugin(tmp_path, "b", inputs='\n[interactive]\n')
    assert "needs either app" in read_manifest(d).error
    d = make_plugin(tmp_path, "c", inputs='\n[interactive]\napp = ".."\n')
    (d.parent / "app.R").write_text("# next to the plugin, not in it\n")
    assert "Shiny app not found" in read_manifest(d).error


# ---- the interactive stage
def test_start_runs_the_app_first(setup):
    rm, m, runners, finished, _ = setup
    step = rm.start("Rscript", m, {"a": 1})
    kind, rscript, args = runners[0].calls[0]
    assert (kind, rscript) == ("app", "Rscript") and len(runners[0].calls) == 1
    assert args[:2] == ["-e", R_APP_EXPR]
    assert Path(args[2]).name == "shiny_session.R" and Path(args[2]).is_file()
    assert Path(args[3]) == (m.dir / "app").resolve()
    d = rm.registry.step_dir(step)
    assert Path(args[4]) == (d / "run_parameters.json").resolve()
    cfg = json.loads((d / "run_parameters.json").read_text(encoding="utf-8"))
    assert cfg["interactive_result"] == (d / "interactive_result.json").as_posix() and cfg["a"] == 1
    assert step.stage == "interactive"
    side = json.loads((d / "step.json").read_text(encoding="utf-8"))
    assert side["stage"] == "interactive" and side["status"] == "running"


def test_a_plain_plugin_goes_straight_to_the_script(setup, tmp_path):
    rm, _, runners, _, _ = setup
    plain = read_manifest(make_plugin(tmp_path / "other", "plain"))
    step = rm.start("Rscript", plain, {})
    assert runners[0].calls[0][0] == "render" and step.stage == ""
    assert "interactive_result" not in json.loads(
        (rm.registry.step_dir(step) / "run_parameters.json").read_text(encoding="utf-8"))


def test_the_address_of_the_app_is_read_even_in_pieces(setup):
    rm, m, runners, _, ready = setup
    step = rm.start("Rscript", m, {})
    r = runners[0]
    r.output.emit("[INFO] loading\nCYTOFLOW_READY http://127.0.0.")
    assert not ready and rm.url_of(step.id) == ""
    r.output.emit("1:4242/?token=abc\n")
    assert ready == [(step.id, "http://127.0.0.1:4242/?token=abc")]
    assert rm.url_of(step.id) == "http://127.0.0.1:4242/?token=abc"
    r.output.emit("CYTOFLOW_READY http://127.0.0.1:1/?token=other\n")      # only the first one counts
    assert len(ready) == 1


def test_an_address_outside_this_computer_is_ignored(setup):
    rm, m, runners, _, ready = setup
    step = rm.start("Rscript", m, {})
    runners[0].output.emit("CYTOFLOW_READY http://evil.example/?token=abc\n")
    runners[0].output.emit("CYTOFLOW_READY http://127.0.0.1.evil.example:80/\n")
    assert not ready and rm.url_of(step.id) == ""


# ---- the end of the interactive stage
def test_applied_goes_on_to_the_render_stage_then_ok(setup):
    rm, m, runners, finished, _ = setup
    step = rm.start("Rscript", m, {})
    r = runners[0]
    r.output.emit("CYTOFLOW_READY http://127.0.0.1:4242/?token=abc\n")
    answer(rm, step, status="applied", result={"CD3": 150})
    r.finished.emit(0)
    assert not finished and [s.id for s in rm.running()] == [step.id]       # still running
    assert [c[0] for c in r.calls] == ["app", "render"]
    kind, rscript, rmd, pfile, out_dir, report = r.calls[1]
    assert Path(rmd) == (m.dir / "script.Rmd").resolve() and report == "editor_report.html"
    assert step.stage == "render" and rm.url_of(step.id) == ""
    r.finished.emit(0)
    assert finished[0].status == "ok" and finished[0].exit_code == 0 and finished[0].stage == ""
    log = (rm.registry.step_dir(step) / "console.log").read_text(encoding="utf-8")
    assert log.index("interactive stage") < log.index("render stage")


@pytest.mark.parametrize("content", [
    {"status": "cancelled", "result": {}},
    {"status": "other"},
    "not json at all",
    None,                                             # no answer file: the app stopped by itself
])
def test_not_applied_is_cancelled_and_nothing_is_rendered(setup, content):
    rm, m, runners, finished, _ = setup
    step = rm.start("Rscript", m, {})
    if isinstance(content, dict):
        answer(rm, step, **content)
    elif content:
        (rm.registry.step_dir(step) / "interactive_result.json").write_text(content, encoding="utf-8")
    runners[0].finished.emit(0)
    assert finished[0].status == "cancelled" and finished[0].stage == ""
    assert [c[0] for c in runners[0].calls] == ["app"] and not rm.running()


def test_an_app_that_crashes_fails_the_step(setup):
    rm, m, runners, finished, _ = setup
    step = rm.start("Rscript", m, {})
    answer(rm, step, status="applied")                      # even with an answer: the exit code wins
    runners[0].finished.emit(1)
    assert finished[0].status == "failed" and finished[0].exit_code == 1
    assert [c[0] for c in runners[0].calls] == ["app"]


def test_cancel_during_the_editor(setup):
    rm, m, runners, finished, _ = setup
    step = rm.start("Rscript", m, {})
    rm.cancel(step.id)
    assert runners[0].killed and finished[0].status == "cancelled"
    assert [c[0] for c in runners[0].calls] == ["app"]


def test_cancel_during_the_render_stage(setup):
    rm, m, runners, finished, _ = setup
    step = rm.start("Rscript", m, {})
    answer(rm, step, status="applied", result={})
    runners[0].finished.emit(0)
    rm.cancel(step.id)
    assert finished[0].status == "cancelled" and step.stage == ""


def test_the_script_failing_after_the_editor_fails_the_step(setup):
    rm, m, runners, finished, _ = setup
    step = rm.start("Rscript", m, {})
    answer(rm, step, status="applied", result={})
    runners[0].finished.emit(0)
    runners[0].finished.emit(1)
    assert finished[0].status == "failed" and finished[0].exit_code == 1


def test_an_app_that_never_says_it_listens_is_stopped(setup):
    rm, m, runners, finished, _ = setup
    rm.ready_timeout_ms = 50
    step = rm.start("Rscript", m, {})
    assert wait_until(lambda: finished, 5)
    assert runners[0].killed and finished[0].status == "failed"
    assert "did not start" in (rm.registry.step_dir(step) / "console.log").read_text(encoding="utf-8")


def test_an_app_that_said_it_listens_is_not_stopped_by_the_timeout(setup):
    rm, m, runners, finished, _ = setup
    rm.ready_timeout_ms = 100
    step = rm.start("Rscript", m, {})
    runners[0].output.emit("CYTOFLOW_READY http://127.0.0.1:4242/?token=abc\n")
    wait_until(lambda: False, 0.4)                          # a long time for the timeout
    assert not runners[0].killed and not finished and rm.running()


# ---- a real app (needs R and shiny)
RSCRIPT = shutil.which("Rscript")


def _has_shiny() -> bool:
    if not RSCRIPT:
        return False
    r = subprocess.run([RSCRIPT, "-e", "cat(all(sapply(c('shiny','later','httpuv'),requireNamespace,quietly=TRUE)))"],
                       capture_output=True, text=True, timeout=120)
    return r.stdout.strip() == "TRUE"


APP = '''
shiny::shinyApp(
  ui = cytoflow_protect_ui(shiny::fluidPage("hello editor")),
  server = function(input, output, session) {},
  onStart = function() {
    # a visitor needs time to come: the app answers by itself a few seconds after it starts
    later::later(function() cytoflow_finish(list(cofactors = list(CD3 = 150),
      table = data.frame(a = c(NA, 1), b = c(NA_real_, NA_real_)))), 8)
  }
)
'''
SCRIPT = '''---
params:
  params_file: ""
---

```{r}
cfg <- jsonlite::read_json(params$params_file, simplifyVector = TRUE)
answer <- jsonlite::read_json(cfg$interactive_result, simplifyVector = TRUE)
dir.create(cfg$data_dir, recursive = TRUE)
writeLines(as.character(answer$result$cofactors$CD3), file.path(cfg$data_dir, "cofactor.txt"))
```
'''


@pytest.mark.skipif(not _has_shiny(), reason="R with shiny is not installed")
def test_a_real_app_end_to_end(qapp, tmp_path):
    d = interactive_plugin(tmp_path / "plugins", "real")
    (d / "app" / "app.R").write_text(APP, encoding="utf-8")
    (d / "script.Rmd").write_text(SCRIPT, encoding="utf-8")
    m = read_manifest(d)
    Workspace.create(tmp_path / "ws")
    rm = RunManager()
    rm.set_workspace(Workspace.open(tmp_path / "ws"))
    finished, ready = [], []
    rm.run_finished.connect(finished.append)
    rm.interactive_ready.connect(lambda sid, url: ready.append(url))
    try:
        step = rm.start(RSCRIPT, m, {})
        assert wait_until(lambda: ready, 90), "the app did not say where it listens"
        url = ready[0]
        assert url.startswith("http://127.0.0.1:") and "token=" in url
        with urllib.request.urlopen(url, timeout=20) as page:           # with the token: the page
            assert page.status == 200 and "hello editor" in page.read().decode("utf-8")
        with pytest.raises(urllib.error.HTTPError) as refused:           # without it: refused
            urllib.request.urlopen(url.split("?")[0], timeout=20)
        assert refused.value.code == 403
        assert wait_until(lambda: finished, 120)
        s = finished[0]
        d = rm.registry.step_dir(s)
        log = (d / "console.log").read_text(encoding="utf-8")
        assert s.status == "ok" and s.stage == "", log
        assert (d / "data" / "cofactor.txt").read_text(encoding="utf-8").strip() == "150"
        answer_file = json.loads((d / "interactive_result.json").read_text(encoding="utf-8"))
        assert answer_file["status"] == "applied" and answer_file["result"]["cofactors"]["CD3"] == 150
        # a missing value is written (null), also when a whole column is missing
        assert answer_file["result"]["table"] == [{"a": None, "b": None}, {"a": 1, "b": None}]
        assert log.index("interactive stage") < log.index("render stage")
    finally:
        rm.shutdown()


@pytest.mark.skipif(not _has_shiny(), reason="R with shiny is not installed")
def test_an_app_that_cannot_go_on_fails_the_step_with_its_message(qapp, tmp_path):
    d = interactive_plugin(tmp_path / "plugins", "failing")
    (d / "app" / "app.R").write_text(
        'shiny::shinyApp(ui = shiny::fluidPage("x"), server = function(input, output, session) {},\n'
        '  onStart = function() cytoflow_fail("the flowBunch cannot be opened"))\n', encoding="utf-8")
    m = read_manifest(d)
    Workspace.create(tmp_path / "ws")
    rm = RunManager()
    rm.set_workspace(Workspace.open(tmp_path / "ws"))
    finished = []
    rm.run_finished.connect(finished.append)
    try:
        step = rm.start(RSCRIPT, m, {})
        assert wait_until(lambda: finished, 120)
        log = (rm.registry.step_dir(step) / "console.log").read_text(encoding="utf-8")
        assert finished[0].status == "failed" and finished[0].exit_code == 1, log
        assert "the flowBunch cannot be opened" in log
    finally:
        rm.shutdown()
