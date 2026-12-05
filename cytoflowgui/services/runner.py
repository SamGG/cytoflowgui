"""Run an RMarkdown script through Rscript, with parameters passed as one JSON file."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QProcessEnvironment, Signal

CREATE_NO_WINDOW = 0x08000000

# No spaces/quotes in the expression so it survives any OS quoting.
R_RENDER_EXPR = (
    "rmarkdown::render(commandArgs(TRUE)[1],"
    "params=list(params_file=commandArgs(TRUE)[2]),"
    "output_dir=commandArgs(TRUE)[3],output_file=commandArgs(TRUE)[4],knit_root_dir=commandArgs(TRUE)[3],"
    "envir=new.env())"
)
# Interactive plugins: the helper file, the app folder and the parameters file are the arguments.
R_APP_EXPR = "source(commandArgs(TRUE)[1]);cytoflow_run_app(commandArgs(TRUE)[2],commandArgs(TRUE)[3])"
# Arguments are 'pkg' or 'pkg>=1.2.3'; prints the names of the packages that are missing or too old.
R_MISSING_EXPR = (
    "inst<-rownames(installed.packages());a<-commandArgs(TRUE);"
    "ok<-vapply(a,function(s){p<-strsplit(s,'>=',fixed=TRUE)[[1]];r<-p[1]%in%inst;"
    "if(r&&length(p)>1)r<-packageVersion(p[1])>=p[2];r},NA);"
    "cat(sub('>=.*','',a[!ok]),sep=',')"
)


def python_executable() -> str:
    """The Python of the application, to run the Python stage of a plugin. pythonw.exe has no standard
    output to read: its python.exe neighbour is used instead (no console opens: CREATE_NO_WINDOW)."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").is_file():
        return str(exe.with_name("python.exe"))
    return str(exe)


def missing_r_packages(rscript: str, packages: list[str]) -> list[str]:
    """Return the names of the R packages from `packages` ('pkg' or 'pkg>=1.2.3') that are not
    installed, or older than the minimum version."""
    if not packages:
        return []
    flags = CREATE_NO_WINDOW if sys.platform == "win32" else 0
    r = subprocess.run([rscript, "-e", R_MISSING_EXPR, *packages],
                       capture_output=True, text=True, timeout=120, creationflags=flags)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip() or "Rscript failed")
    return [p for p in r.stdout.strip().split(",") if p]


class RScriptRunner(QObject):
    output = Signal(str)
    finished = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._proc: QProcess | None = None
        self.environment: dict[str, str] = {}     # variables added to those of the application

    def is_running(self) -> bool:
        return self._proc is not None and self._proc.state() != QProcess.ProcessState.NotRunning

    def cancel(self) -> None:
        """Stop the running process (and its children on Windows)."""
        p = self._proc
        if p is None or p.state() == QProcess.ProcessState.NotRunning:
            return
        if sys.platform == "win32":
            try:
                subprocess.run(["taskkill", "/PID", str(p.processId()), "/T", "/F"],
                               capture_output=True, timeout=10, creationflags=CREATE_NO_WINDOW)
            except Exception:  # noqa: BLE001
                pass
        p.kill()

    def wait(self, msecs: int = 5000) -> bool:
        return self._proc is None or self._proc.waitForFinished(msecs)

    def start(self, rscript: str, rmd: str, params_file: str, out_dir: str,
              report_name: str = "report.html") -> None:
        self.start_args(rscript, ["-e", R_RENDER_EXPR, rmd, params_file, out_dir, report_name])

    def start_args(self, rscript: str, args: list[str]) -> None:
        p = QProcess(self)
        if self.environment:
            env = QProcessEnvironment.systemEnvironment()
            for name, value in self.environment.items():
                env.insert(name, value)
            p.setProcessEnvironment(env)
        p.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        if sys.platform == "win32":  # no console flash
            try:
                p.setCreateProcessArgumentsModifier(
                    lambda a: setattr(a, "flags", a.flags | CREATE_NO_WINDOW))
            except Exception:  # noqa: BLE001
                pass
        p.readyReadStandardOutput.connect(
            lambda: self.output.emit(bytes(p.readAllStandardOutput()).decode("utf-8", "replace")))
        p.finished.connect(
            lambda code, status: self.finished.emit(
                -1 if status == QProcess.ExitStatus.CrashExit else code))

        def on_error(err):
            self.output.emit(f"Process error: {err}")
            if err == QProcess.ProcessError.FailedToStart:
                self.finished.emit(-1)

        p.errorOccurred.connect(on_error)
        self._proc = p
        p.start(rscript, args)
