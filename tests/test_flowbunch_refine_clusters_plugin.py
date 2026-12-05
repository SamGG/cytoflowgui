"""The 'Refine clusters' plugin of the plugins repository: form, copy of cluster_refine, launch.py, and (with R
and the current cytoElements) prepare.R and script.Rmd on a synthetic flowBunch. The window is driven by the
tests: no one has to click."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "cytoflowplugins" / "plugins" / "flowbunch_refine_clusters"
TOOLS = ROOT / "cytoflowplugins" / "tools"
HELPERS = ROOT / "cytoflowgui" / "cytoflowgui" / "rhelpers"
RSCRIPT = shutil.which("Rscript")

pytestmark = pytest.mark.skipif(not PLUGIN.is_dir(), reason="the plugins repository is not next to this one")


def _load():
    spec = importlib.util.spec_from_file_location("fbrefine_gui", PLUGIN / "gui.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _cluster_refine():
    """The copy of cluster_refine carried by the plugin (what launch.py imports)."""
    if str(PLUGIN) not in sys.path:
        sys.path.insert(0, str(PLUGIN))
    import cluster_refine
    import cluster_refine.model.session  # noqa: F401 - submodules used by the tests
    import cluster_refine.synthetic  # noqa: F401
    assert Path(cluster_refine.__file__).resolve().is_relative_to(PLUGIN)
    return cluster_refine


@pytest.fixture
def tool(tmp_path):
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from cytoflowgui.api import ToolContext
    from cytoflowgui.manifest import read_manifest
    QApplication.instance() or QApplication([])
    t = _load().FlowBunchRefineClustersTool(read_manifest(PLUGIN), ToolContext(lambda: None, None))
    (tmp_path / "one-flowBunch.rds").write_bytes(b"")
    t.flowbunch_dir.edit.setText(str(tmp_path))
    return t


# ---- no R needed
def test_manifest_is_valid_and_has_three_stages():
    pytest.importorskip("PySide6")
    from cytoflowgui import __version__
    from cytoflowgui.manifest import read_manifest
    from packaging.version import Version
    m = read_manifest(PLUGIN)
    assert m.error is None and not m.user
    assert (m.interactive_prepare, m.interactive_python, m.interactive_app) == ("prepare.R", "launch.py", "")
    assert [(i.param, i.folder, i.lineage) for i in m.inputs] == [("flowbunch_dir", True, True)]
    assert {"cytoElements", "knitr", "jsonlite", "DT"} <= set(m.requires_r) and "shiny" not in m.requires_r
    assert m.r_min["cytoElements"] == "0.1.6"
    assert Version(m.min_app) <= Version(__version__) and (PLUGIN / "help.html").is_file()


def test_the_copy_of_cluster_refine_is_the_pinned_one():
    r = subprocess.run([sys.executable, str(TOOLS / "vendor_python.py"), str(PLUGIN), "--check"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    pins = json.loads((PLUGIN / "python_packages.json").read_text(encoding="utf-8"))
    assert set(pins) == {"cluster_refine"} and (PLUGIN / "cluster_refine" / "__init__.py").is_file()


def test_form_checks_and_parameters(tool, tmp_path):
    assert tool.validate() is None and tool.run_btn.text() == "Open the browser"
    (tmp_path / "two-flowBunch.rds").write_bytes(b"")
    assert "Several flowBunches" in tool.validate()
    (tmp_path / "two-flowBunch.rds").unlink()
    tool.clustering_name.setText("  T cells v2 ")
    p = tool.collect_parameters()
    assert p == {"flowbunch_dir": str(tmp_path.resolve()), "clustering_name": "T cells v2"}
    tool.clustering_name.setText("")
    assert tool.apply_parameters(p) == [] and tool.collect_parameters() == p
    assert tool.apply_parameters({"flowbunch_dir": str(tmp_path / "gone")}) == [
        f"flowBunch folder not found: {tmp_path / 'gone'}"]


DRIVER = r'''
import runpy, sys
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
app = QApplication([])

def apply():
    from cluster_refine.views.window import RefineWindow
    for w in QApplication.topLevelWidgets():
        if isinstance(w, RefineWindow) and w.result is None:
            w.s.select_clusters([1, 2])
            w.finish("applied")
            return
    QTimer.singleShot(50, apply)

QTimer.singleShot(50, apply)
sys.argv = ["launch.py", sys.argv[2]]
runpy.run_path(sys.argv_launch if False else LAUNCH, run_name="__main__")
'''


def test_launch_opens_the_copy_on_the_prepared_folder(tmp_path):
    """launch.py as the core runs it (python -I), the window applied by a timer instead of a click."""
    cr = _cluster_refine()
    step = tmp_path / "step"
    cr.write_inputs(step / "refine", **cr.synthetic.make(n=2000, p=5, k=6))
    params = {"step_dir": step.as_posix(), "interactive_result": (step / "interactive_result.json").as_posix()}
    (step / "run_parameters.json").write_text(json.dumps(params), encoding="utf-8")
    driver = tmp_path / "driver.py"
    driver.write_text(DRIVER.replace("LAUNCH", repr(str(PLUGIN / "launch.py"))), encoding="utf-8")
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    r = subprocess.run([sys.executable, "-I", "-X", "utf8", str(driver), "x", str(step / "run_parameters.json")],
                       capture_output=True, text=True, timeout=120, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    doc = cr.read_result(step / "interactive_result.json")
    assert doc["status"] == "applied" and doc["source"] == "reference" and len(doc["codes"]) == 2000
    assert "cluster_refine: applied" in r.stderr


def test_launch_fails_on_a_missing_folder(tmp_path):
    params = {"step_dir": tmp_path.as_posix(), "interactive_result": (tmp_path / "r.json").as_posix()}
    (tmp_path / "p.json").write_text(json.dumps(params), encoding="utf-8")
    r = subprocess.run([sys.executable, "-I", "-X", "utf8", str(PLUGIN / "launch.py"), str(tmp_path / "p.json")],
                       capture_output=True, text=True, timeout=120,
                       env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert r.returncode == 1 and "No meta.json" in r.stderr and not (tmp_path / "r.json").exists()


# ---- with R and the current cytoElements
def _probe_r() -> tuple[bool, str]:
    """Is the current cytoElements installed? And the R libraries, found before the tests move the user data
    folder (the user library of R is in it)."""
    if not RSCRIPT:
        return False, ""
    r = subprocess.run([RSCRIPT, "-e", "cat(all(c('fb_refine_export','fb_add_clustering') %in% "
                                       "getNamespaceExports('cytoElements')), '\\n', "
                                       "paste(.libPaths(), collapse = .Platform$path.sep), sep = '')"],
                       capture_output=True, text=True, timeout=120)
    ok, _, libs = r.stdout.partition("\n")
    return ok.strip() == "TRUE", libs.strip()


R_OK, R_LIBS = _probe_r()
needs_r = pytest.mark.skipif(not R_OK, reason="R with the current cytoElements is not installed")


@pytest.fixture(autouse=True)
def real_r_libraries(monkeypatch):
    if R_LIBS:
        monkeypatch.setenv("R_LIBS", R_LIBS)

SYNTH = '''
suppressPackageStartupMessages(library(cytoElements))
args <- commandArgs(TRUE)
root <- args[1]
src <- file.path(root, "src")
dir.create(src, recursive = TRUE)
set.seed(1)
n <- 600
cl <- rep(1:3, length.out = n)
fb <- flowBunch()
fb@pheno <- data.frame(file_name = "a.fcs", sample_id = "a", file_no = 1L, stringsAsFactors = FALSE)
fb@panel <- data.frame(fcs_colname = c("Nd142", "Nd143", "Time"), antigen = c("CD3", "CD4", "Time"),
                       transf_method = c("asinh", "asinh", NA), transf_params = c(5, 5, NA),
                       stringsAsFactors = FALSE)
fb@exprs <- data.frame(Nd142 = cl * 100 + runif(n, 0, 20), Nd143 = runif(n, 0, 300), Time = seq_len(n),
                       file_no = 1L, cell_no = seq_len(n), FlowSOM = cl, U1 = rnorm(n) + cl, U2 = rnorm(n))
fb@options$transformed <- FALSE
fb@procs$analysis <- data.frame(fcs_colname = c("U1", "U2", "FlowSOM"), name = c("UMAP", "UMAP", "FlowSOM"),
                                type = c("dr", "dr", "cluster"), axis = c(1L, 2L, NA), stringsAsFactors = FALSE)
fb@label <- data.frame(pheno_col = NA_character_, fcs_colname = "FlowSOM", level = 1:3,
                       label = c("T", "B", "NK"), stringsAsFactors = FALSE)
fb@storage$basen <- "demo"
fb@storage$dirn <- src
invisible(fb_write(fb, write_exprs = TRUE))
cat("SYNTH OK\\n")
'''

CHECK = '''
suppressPackageStartupMessages(library(cytoElements))
args <- commandArgs(TRUE)
step <- args[1]
out <- fb_open(project_dir = file.path(step, "data"), from = "rdata", check_fcs = FALSE)
a <- out@procs$analysis
stopifnot(identical(tail(a$name, 1), "FlowSOM merged"))
codes <- out@exprs[[tail(a$fcs_colname, 1)]]
stopifnot(identical(sort(unique(codes)), c(1L, 3L)), sum(codes == 1L) == 400L)
lab <- out@label[out@label$fcs_colname == tail(a$fcs_colname, 1), ]
stopifnot(identical(lab$label, c("T", "NK")))
stopifnot(identical(out@exprs$FlowSOM, rep(1:3, length.out = 600)))   # the source clustering is kept
cat("CHECK OK\\n")
'''


def _r(code: str, tmp_path: Path, *args: str, name="check.R") -> subprocess.CompletedProcess:
    script = tmp_path / name
    script.write_text(code, encoding="utf-8")
    return subprocess.run([RSCRIPT, str(script), *args], capture_output=True, text=True, timeout=600,
                          encoding="utf-8", errors="replace")


@needs_r
def test_prepare_then_result_then_script(tmp_path):
    cr = _cluster_refine()
    r = _r(SYNTH, tmp_path, str(tmp_path), name="synth.R")
    assert "SYNTH OK" in r.stdout, r.stdout + r.stderr
    step = tmp_path / "step"
    step.mkdir()
    cfg = {"flowbunch_dir": (tmp_path / "src").as_posix(), "clustering_name": "FlowSOM merged",
           "step_dir": step.as_posix(), "data_dir": (step / "data").as_posix(),
           "reports_dir": (step / "reports").as_posix(), "helpers_dir": HELPERS.as_posix(),
           "interactive_result": (step / "interactive_result.json").as_posix(),
           "step_id": "AAAAAAA", "label": "t", "comment": "", "input_steps": {"flowbunch_dir": "BBBBBBB"}}
    params = step / "run_parameters.json"
    params.write_text(json.dumps(cfg), encoding="utf-8")

    # stage 1: the inputs of the browser
    r = subprocess.run([RSCRIPT, str(PLUGIN / "prepare.R"), str(params)], capture_output=True, text=True,
                       timeout=600, encoding="utf-8", errors="replace")
    assert r.returncode == 0, r.stdout + r.stderr
    inp = cr.read_inputs(step / "refine")
    assert inp.n == 600 and inp.names == ["CD3", "CD4"]
    assert [c.name for c in inp.clusterings] == ["FlowSOM"] and inp.clustering("FlowSOM").labels[2] == "B"
    assert inp.embeddings[0].axes == ("U1", "U2")
    s = cr.model.session.Session(inp)
    assert np.all(np.diff(s.median[1:4, 0]) > 0.3)            # CD3 grows with the cluster, transformed
    assert s.median[1:4, 0].max() < 6                         # asinh(x / 5), not the raw values

    # stage 2, as the browser answers: clusters 1 and 2 merged
    codes = s.codes.copy()
    codes[codes == 2] = 1
    cr.write_result(step / "interactive_result.json", "applied", codes=codes, source="FlowSOM",
                    labels={1: "T", 3: "NK"}, history=["merged 1+2"])

    # stage 3: the script
    render = ("rmarkdown::render(commandArgs(TRUE)[1],params=list(params_file=commandArgs(TRUE)[2]),"
              "output_dir=commandArgs(TRUE)[3],output_file='report.html',knit_root_dir=commandArgs(TRUE)[3],"
              "envir=new.env(),quiet=TRUE)")
    r = subprocess.run([RSCRIPT, "-e", render, str(PLUGIN / "script.Rmd"), str(params), str(step)],
                       capture_output=True, text=True, timeout=600, encoding="utf-8", errors="replace")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (step / "report.html").is_file() and not (step / "refine").exists()
    html = (step / "report.html").read_text(encoding="utf-8")
    assert "merged 1+2" in html and "FlowSOM merged" in html
    r = _r(CHECK, tmp_path, str(step))
    assert "CHECK OK" in r.stdout, r.stdout + r.stderr
