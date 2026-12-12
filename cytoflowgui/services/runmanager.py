"""Runs of R steps: several can run at the same time. Owns the processes, the console log of each
step and the registry updates (once at Run, once at the end, whatever happens in R)."""
from __future__ import annotations

import json
import re
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

from .. import API_VERSION
from ..manifest import Manifest
from .apikeys import SECRETS, Masker, find_key
from .lineage import resolve_inputs
from .runner import R_APP_EXPR, RScriptRunner, python_executable
from .steps import CANCELLED, FAILED, OK, StepError, StepRegistry, Step, iso_utc
from .workspace import REGISTRY_FILE, Workspace
from .wsoptions import write_step_copy

PARAMS_FILE, LOG_FILE = "run_parameters.json", "console.log"
HELPERS_DIR = Path(__file__).resolve().parents[1] / "rhelpers"      # helpers.R, footer.Rmd, shiny_session.R
RESULT_FILE = "interactive_result.json"      # the answer of the interactive stage (Shiny app or Python)
# the line printed by the app when it listens: only this computer is accepted
READY_RE = re.compile(r"CYTOFLOW_READY (http://127\.0\.0\.1:\d+/\S*)\r?\n")
PREPARE, INTERACTIVE, RENDER = "prepare", "interactive", "render"     # stages of an interactive step


def _posix(value):
    """A path (or a list of paths) with '/' as separator, whatever the system. The JSON read by R then
    holds the same paths everywhere, with no escaped backslash; R and Windows accept '/'."""
    if isinstance(value, str):
        return Path(value).as_posix() if value.strip() else value
    if isinstance(value, (list, tuple)):
        return [_posix(v) for v in value]
    return value


_FRONT_MATTER = re.compile(r"\A(---[ \t]*\r?\n)(.*?)(\r?\n(?:---|\.\.\.)[ \t]*(?:\r?\n|\Z))", re.S)
_PARAMS_FILE_LINE = re.compile(r"^([ \t]+)params_file[ \t]*:.*$", re.M)


def knit_ready_script(rmd_text: str, params_file: str) -> str | None:
    """The script with the `params_file` of its YAML header set to the given file, so that it can be
    knitted (or run chunk by chunk in RStudio) as it is. The line count is unchanged, so the line numbers
    of an error stay the ones of the plugin script. None when the header has no `params_file`."""
    m = _FRONT_MATTER.match(rmd_text)
    if not m:
        return None
    value = json.dumps(params_file, ensure_ascii=False)
    header, n = _PARAMS_FILE_LINE.subn(
        lambda p: f"{p.group(1)}params_file: {value}   # set by cytoflowgui: the parameters of this step",
        m.group(2), count=1)
    if not n:
        return None
    return m.group(1) + header + m.group(3) + rmd_text[m.end():]


class RunError(Exception):
    pass


class _ActiveRun:
    def __init__(self, step: Step, runner: RScriptRunner, log, manifest: Manifest, rscript: str,
                 step_dir: Path, params_file: Path):
        self.step, self.runner, self.log, self.cancelled = step, runner, log, False
        self.manifest, self.rscript, self.step_dir, self.params_file = manifest, rscript, step_dir, params_file
        self.stage = ""            # "prepare", "interactive", "render" for an interactive plugin, else ""
        self.url = ""              # where the app listens, once it said so
        self.pending = ""          # output read while the url is awaited (a line may come in pieces)
        self.timed_out = False
        self.ready_timer: QTimer | None = None
        self.masker = Masker(())   # hides the API keys given to R in what it prints


class RunManager(QObject):
    run_started = Signal(object)            # Step
    run_output = Signal(str, str)           # step id, text
    run_finished = Signal(object)           # Step, final state
    changed = Signal()                      # set of running steps or registry changed
    registry_state = Signal(bool, str)      # steps.tsv up to date?, message
    reconciled = Signal(object)             # report of the check made when a workspace is opened
    interactive_ready = Signal(str, str)    # step id, url of the Shiny app (to open in the browser)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.registry: StepRegistry | None = None
        self.keep_script = False         # put a knit-ready copy of the script in each step folder
        self.runner_factory = RScriptRunner      # replaced by tests: no R needed
        self.ready_timeout_ms = 60_000   # an interactive app must say it listens within this time
        self.python = ""                 # Python of the Python stage; "" = the application's own
        self._runs: dict[str, _ActiveRun] = {}
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._flush)

    # ---- workspace
    def set_workspace(self, ws: Workspace | None) -> None:
        self.flush_now()
        self.registry = StepRegistry(ws) if ws else None
        if self.registry and not ws.read_only:
            report = self.registry.reconcile(set())
            if report["interrupted"] or report["missing"]:
                self._schedule_flush()
                self.reconciled.emit(report)
        self.changed.emit()

    def repair(self) -> dict:
        if not self.registry or self.registry.ws.read_only:
            raise RunError("Open a writable workspace first")
        if self._runs:
            raise RunError("Wait for the running steps to finish")
        report = self.registry.repair(set())
        self.flush_now()
        self.changed.emit()
        return report

    def delete_step(self, step_id: str) -> None:
        if not self.registry or self.registry.ws.read_only:
            raise RunError("Open a writable workspace first")
        if step_id in self._runs:
            raise RunError("A running step cannot be deleted")
        try:
            self.registry.delete(step_id)
        except (StepError, OSError) as e:
            raise RunError(str(e)) from e
        self._schedule_flush()
        self.changed.emit()

    def running(self) -> list[Step]:
        return [r.step for r in self._runs.values()]

    # ---- starting
    def start(self, rscript: str, manifest: Manifest, params: dict, label: str = "",
              comment: str = "", rerun_of: str = "") -> Step:
        reg = self.registry
        if reg is None:
            raise RunError("Open or create a workspace first")
        if reg.ws.read_only:
            raise RunError("This workspace is open read-only")
        keys = {name: find_key(name)[0] for name in manifest.requires_secrets}
        absent = [SECRETS[name] for name, value in keys.items() if not value]
        if absent:
            raise RunError(f"{manifest.name} needs a {', '.join(absent)}: set it in ? > Preferences > AI.")
        refs = resolve_inputs(reg.ws.root, reg, manifest, params)
        parents = list(dict.fromkeys(r.step for r in refs if r.step))      # steps used as input
        try:
            step = reg.create(manifest.id, manifest.version, label, comment, dict(params),
                              rerun_of=rerun_of, inputs=parents, input_files=[r.to_json() for r in refs])
        except StepError as e:
            raise RunError(str(e)) from e
        d = reg.step_dir(step)
        try:
            cfg = dict(params)
            for spec in manifest.inputs:     # the paths the plugin declared are written with '/'
                if spec.param in cfg:
                    cfg[spec.param] = _posix(cfg[spec.param])
            cfg.update(                      # what the plugin's parameters are completed with
                api_version=API_VERSION, plugin_id=manifest.id, plugin_version=manifest.version,
                step_id=step.id, label=step.label, comment=step.comment,
                workspace_dir=_posix(str(reg.ws.root)), step_dir=_posix(str(d)),
                data_dir=_posix(str(d / "data")), reports_dir=_posix(str(d / "reports")),
                helpers_dir=_posix(str(HELPERS_DIR)),
                input_step_ids=parents,
                input_steps={r.param: r.step for r in refs})
            # the options of the workspace as they are now: the step keeps what it used
            cfg["workspace_options"] = _posix(str(write_step_copy(reg.ws, d)))
            if manifest.interactive:         # where the editor writes its answer, read by the script
                cfg["interactive_result"] = _posix(str(d / RESULT_FILE))
            pfile = d / PARAMS_FILE
            pfile.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
            log = open(d / LOG_FILE, "a", encoding="utf-8", buffering=1)
        except OSError as e:
            reg.finish(step, -1, FAILED)
            self._schedule_flush()
            raise RunError(f"Cannot prepare the step: {e}") from e

        if self.keep_script:
            self._write_script_copy(manifest, d, pfile, log)

        runner = self.runner_factory(self)
        runner.environment = keys           # only for this process: never written in the step
        run = _ActiveRun(step, runner, log, manifest, rscript, d, pfile)
        run.masker = Masker(keys.values())
        runner.output.connect(lambda text, sid=step.id: self._on_output(sid, text))
        runner.finished.connect(lambda code, sid=step.id: self._on_finished(sid, code))
        self._runs[step.id] = run
        self._schedule_flush()
        self.run_started.emit(step)
        self.changed.emit()
        if manifest.interactive_prepare:
            self._start_prepare(run)
        elif manifest.interactive:
            self._start_interactive(run)
        else:
            self._start_render(run)
        return step

    # ---- the stages of an interactive step: an optional R preparation, the editor (a Shiny app or a Python
    # program), then the script that makes the outputs
    def _set_stage(self, run: _ActiveRun, stage: str) -> None:
        run.stage = run.step.stage = stage
        if self.registry:
            self.registry.save(run.step)
        self.changed.emit()

    def _start_prepare(self, run: _ActiveRun) -> None:
        """Rscript <prepare.R> <parameters file>: writes what the editor reads, in the step folder."""
        self._set_stage(run, PREPARE)
        run.log.write("[cytoflowgui] prepare stage: data for the editor\n")
        m = run.manifest
        run.runner.start_args(run.rscript, [str((m.dir / m.interactive_prepare).resolve()),
                                            str(run.params_file.resolve())])

    def _start_interactive(self, run: _ActiveRun) -> None:
        self._set_stage(run, INTERACTIVE)
        if run.manifest.interactive_python:
            # python -I <file> <parameters file>: isolated from the user's Python settings; the program
            # writes interactive_result like a Shiny app, and its own window is the editor
            run.log.write("\n[cytoflowgui] interactive stage: the editor opens in its own window\n")
            script = (run.manifest.dir / run.manifest.interactive_python).resolve()
            run.runner.start_args(self.python or python_executable(),
                                  ["-I", "-X", "utf8", str(script), str(run.params_file.resolve())])
            return
        run.log.write("[cytoflowgui] interactive stage: the editor opens in the web browser\n")
        run.ready_timer = QTimer(self)
        run.ready_timer.setSingleShot(True)
        run.ready_timer.timeout.connect(lambda sid=run.step.id: self._ready_timeout(sid))
        run.ready_timer.start(self.ready_timeout_ms)
        app_dir = (run.manifest.dir / run.manifest.interactive_app).resolve()
        run.runner.start_args(run.rscript, ["-e", R_APP_EXPR, str(HELPERS_DIR / "shiny_session.R"),
                                            str(app_dir), str(run.params_file.resolve())])

    def _start_render(self, run: _ActiveRun) -> None:
        if run.manifest.interactive:
            self._set_stage(run, RENDER)
            run.log.write("\n[cytoflowgui] render stage: data and report\n")
        m = run.manifest
        run.runner.start(run.rscript, str((m.dir / m.rmd).resolve()), str(run.params_file.resolve()),
                         str(run.step_dir.resolve()), f"{m.id}_report.html")

    def _ready_timeout(self, sid: str) -> None:
        run = self._runs.get(sid)
        if run and run.stage == INTERACTIVE and not run.url:
            run.timed_out = True
            run.log.write(f"[cytoflowgui] the editor did not start within {self.ready_timeout_ms // 1000} s\n")
            run.runner.cancel()

    def has_web_editor(self, step_id: str) -> bool:
        """The step is running its Shiny editor (that the browser can show again)."""
        run = self._runs.get(step_id)
        return bool(run and run.stage == INTERACTIVE and run.manifest.interactive_app)

    def url_of(self, step_id: str) -> str:
        """Where the Shiny app of a running step listens ('' when none, or when the editor is closed)."""
        run = self._runs.get(step_id)
        return run.url if run else ""

    def _interactive_outcome(self, run: _ActiveRun, code: int) -> str:
        """After the app stops: RENDER when the user applied, else the final status of the step."""
        if run.cancelled:
            return CANCELLED
        if run.timed_out or code != 0:
            return FAILED
        try:
            answer = json.loads((run.step_dir / RESULT_FILE).read_text(encoding="utf-8"))
            applied = isinstance(answer, dict) and answer.get("status") == "applied"
        except (OSError, ValueError):
            applied = False
        if not applied:
            run.log.write("[cytoflowgui] the editor was closed without applying: nothing is produced\n")
            return CANCELLED
        return RENDER

    @staticmethod
    def _write_script_copy(manifest: Manifest, step_dir: Path, pfile: Path, log) -> None:
        """<step>/<plugin id>.Rmd: the script of the plugin, ready to knit. Never stops the run."""
        try:
            text = (manifest.dir / manifest.rmd).read_text(encoding="utf-8")
            ready = knit_ready_script(text, _posix(str(pfile.resolve())))
            if ready is None:
                log.write(f"[cytoflowgui] no params_file in the header of {manifest.rmd}: "
                          "no knit-ready script kept\n")
                return
            (step_dir / f"{manifest.id}.Rmd").write_text(ready, encoding="utf-8", newline="")
        except (OSError, UnicodeDecodeError) as e:
            log.write(f"[cytoflowgui] cannot keep a knit-ready script: {e}\n")

    # ---- during and after
    def _on_output(self, sid: str, text: str) -> None:
        run = self._runs.get(sid)
        if run:
            text = run.masker.feed(text)
            if not text:
                return
            run.log.write(text)
            self.run_output.emit(sid, text)
            if run.stage == INTERACTIVE and run.manifest.interactive_app and not run.url:
                run.pending = (run.pending + text)[-4096:]
                found = READY_RE.search(run.pending)
                if found:
                    run.url, run.pending = found.group(1), ""
                    if run.ready_timer:
                        run.ready_timer.stop()
                    self.interactive_ready.emit(sid, run.url)
                    self.changed.emit()

    def _on_finished(self, sid: str, code: int) -> None:
        run = self._runs.get(sid)
        if run is None:
            return
        if run.ready_timer:
            run.ready_timer.stop()
        rest = run.masker.flush()
        if rest:
            run.log.write(rest)
            self.run_output.emit(sid, rest)
        if run.stage == PREPARE:
            if run.cancelled:
                status = CANCELLED
            elif code != 0:
                run.log.write("[cytoflowgui] the preparation failed: the editor is not opened\n")
                status = FAILED
            else:
                self._start_interactive(run)
                return
        elif run.stage == INTERACTIVE:
            outcome = self._interactive_outcome(run, code)
            if outcome == RENDER:
                run.url = ""                       # the app is gone
                self._start_render(run)
                return
            status = outcome
        else:
            status = CANCELLED if run.cancelled else FAILED if run.timed_out else OK if code == 0 else FAILED
        self._runs.pop(sid)
        run.step.stage = ""
        run.log.write(f"\n--- {status}: exit code {code}, {iso_utc()} ---\n")
        run.log.close()
        step = self.registry.finish(run.step, code, status) if self.registry else run.step
        self._schedule_flush()
        self.run_finished.emit(step)
        self.changed.emit()

    def set_comment(self, step_id: str, text: str) -> None:
        """Edit the comment of a step (the label is part of the folder name and stays fixed)."""
        if self.registry and step_id in self.registry.steps and not self.registry.ws.read_only:
            self.registry.set_comment(step_id, text)
            self._schedule_flush()
            self.changed.emit()

    def set_tag(self, step_id: str, level: int) -> None:
        """Set the tag level of a step, 0 (none) to 5."""
        if self.registry and step_id in self.registry.steps and not self.registry.ws.read_only:
            self.registry.set_tag(step_id, level)
            self._schedule_flush()
            self.changed.emit()

    def cancel(self, step_id: str) -> None:
        run = self._runs.get(step_id)
        if run:
            run.cancelled = True
            run.runner.cancel()

    def shutdown(self) -> None:
        """Cancel everything still running and close the books (application exit)."""
        for sid in list(self._runs):
            self.cancel(sid)
        for run in list(self._runs.values()):
            run.runner.wait(5000)
        self.flush_now()

    # ---- steps.tsv (a failure, e.g. file open in Excel, never loses anything: sidecars are saved)
    def _schedule_flush(self, delay: int = 300) -> None:
        if not self._timer.isActive():
            self._timer.start(delay)

    def _flush(self) -> None:
        reg = self.registry
        if reg is None or not reg.dirty:
            return
        try:
            reg.write_tsv()
        except OSError as e:
            self.registry_state.emit(
                False, f"{REGISTRY_FILE} cannot be updated ({e}). Is it open in another program? "
                       "New attempt in 5 seconds.")
            self._timer.start(5000)
        else:
            self.registry_state.emit(True, "")

    def flush_now(self) -> None:
        self._timer.stop()
        if self.registry and self.registry.dirty:
            try:
                self.registry.write_tsv()
                self.registry_state.emit(True, "")
            except OSError as e:
                self.registry_state.emit(False, f"{REGISTRY_FILE} could not be updated: {e}")
