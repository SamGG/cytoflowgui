"""The 'Adjust transformations (advanced)' plugin of the plugins repository: its form, its script and its
Shiny app must agree. The form tests need no R. The script is run on synthetic data with an answer built by
the functions of the app, as the editor would give it."""
import importlib.util
import re
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "cytoflowplugins" / "plugins" / "flowbunch_transform_advanced"
HELPERS = ROOT / "cytoflowgui" / "cytoflowgui" / "rhelpers"
RSCRIPT = shutil.which("Rscript")

pytestmark = pytest.mark.skipif(not PLUGIN.is_dir(), reason="the plugins repository is not next to this one")


def _load():
    spec = importlib.util.spec_from_file_location("fbtransformadv_gui", PLUGIN / "gui.py")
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
    t = _load().FlowBunchTransformAdvancedTool(read_manifest(PLUGIN), ToolContext(lambda: None, None))
    (tmp_path / "one-flowBunch.rds").write_bytes(b"")
    t.flowbunch_dir.edit.setText(str(tmp_path))
    return t


# ---- no R needed
def test_manifest_is_valid_and_interactive():
    pytest.importorskip("PySide6")
    from cytoflowgui import __version__
    from cytoflowgui.manifest import read_manifest
    from packaging.version import Version
    m = read_manifest(PLUGIN)
    assert m.error is None and not m.user
    assert m.interactive_app == "app" and (PLUGIN / "app" / "app.R").is_file()
    assert [(i.param, i.folder, i.lineage) for i in m.inputs] == [("flowbunch_dir", True, True)]
    assert {"cytoElements", "ggplot2", "knitr", "jsonlite", "DT", "shiny", "patchwork", "scales"} <= set(m.requires_r)
    assert Version("0.12.0") <= Version(m.min_app) <= Version(__version__)
    assert (PLUGIN / "help.html").is_file()


def test_form_checks_the_answers(tool, tmp_path):
    assert tool.validate() is None
    (tmp_path / "two-flowBunch.rds").write_bytes(b"")
    assert "Several flowBunches" in tool.validate()
    tool.flowbunch_dir.edit.setText(str(tmp_path / "nope"))
    assert "Select the folder" in tool.validate()
    empty = tmp_path / "empty"
    empty.mkdir()
    tool.flowbunch_dir.edit.setText(str(empty))
    assert "No flowBunch (<name>-meta.json)" in tool.validate()
    assert tool.run_btn.text() == "Open the editor"


def test_parameters_round_trip(tool, tmp_path):
    p = tool.collect_parameters()
    assert p["n_cells"] == 5000 and p["seed"] == 1 and Path(p["flowbunch_dir"]) == tmp_path.resolve()
    tool.n_cells.setValue(8000)
    tool.seed.setValue(0)                                   # a seed of 0 is a seed
    p = tool.collect_parameters()
    tool.n_cells.setValue(500)
    tool.seed.setValue(9)
    assert tool.apply_parameters(p) == []
    assert tool.collect_parameters() == p and p["seed"] == 0
    assert tool.apply_parameters({"flowbunch_dir": "/nope"})[0].startswith("flowBunch folder not found")


def test_every_parameter_of_the_form_is_used(tool):
    rmd = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    app = (PLUGIN / "app" / "app.R").read_text(encoding="utf-8")
    used = set(re.findall(r"cfg\$(\w+)", rmd + app))
    assert set(tool.collect_parameters()) <= used
    assert {"data_dir", "reports_dir", "helpers_dir", "interactive_result"} <= set(re.findall(r"cfg\$(\w+)", rmd))
    assert 'source(file.path(cfg$helpers_dir, "helpers.R"), local = TRUE)' in rmd
    assert 'child = file.path(cfg$helpers_dir, "footer.Rmd")' in rmd
    assert re.search(r'params:\s*\n\s+params_file: ""', rmd)
    assert "report_only_from_here()" in rmd
    # every function of the package that the script and the app call is checked as exported by the script
    for fn in ("fb_bi_plot", "fb_bi_cells", "fb_filter_pheno", "fb_tr_set_table"):
        assert fn in rmd


def test_the_script_reads_what_the_app_gives():
    """Every member of the answer that the script reads is built by the app."""
    rmd = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    state = (PLUGIN / "app" / "R" / "tr_state.R").read_text(encoding="utf-8")
    module = (PLUGIN / "app" / "R" / "mod_transform.R").read_text(encoding="utf-8")
    for member in ("transformations", "changed", "grouping", "plot", "sample", "flowbunch"):
        assert re.search(rf"\b{member}\s*=", state), member
        assert f"res${member}" in rmd or member in ("sample", "flowbunch"), member
    for key in ("group1", "group2", "filter_col", "filter_values", "interaction"):
        assert key in module and f"grouping${key}" in rmd, key
    for key in ("chan_y", "margin_x", "margin_y", "neg_rand", "pal_density", "pal_intensity", "color_by_x"):
        assert re.search(rf"\b{key}\s*=", module) and f"plot${key}" in rmd, key


def test_the_report_shows_every_changed_channel_and_whole_cofactors():
    rmd = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    assert re.search(r"^shown <- changed_channels$", rmd, re.M) and "head(changed_channels" not in rmd
    assert "fig.height=plot_height" in rmd
    assert 'formatRound(tab, c("cofactor_before", "cofactor_after"), digits = 0)' in rmd


# ---- R
def _probe_r():
    """(is the R stack there, its library folders). Read before the isolation of the tests, which moves
    LOCALAPPDATA, where the user library of R lives."""
    if not RSCRIPT:
        return False, ""
    expr = ("cat(all(sapply(c('shiny','DT','ggplot2','patchwork','withr','rmarkdown'),requireNamespace,quietly=TRUE)) && "
            "all(c('fb_tr_set_table','fb_bi_plot','fb_bi_cells','fb_filter_pheno') %in% "
            "getNamespaceExports('cytoElements')), paste(.libPaths(), collapse = .Platform$path.sep), sep = '\\n')")
    r = subprocess.run([RSCRIPT, "-e", expr], capture_output=True, text=True, timeout=120)
    ok, _, libs = r.stdout.partition("\n")
    return ok.strip() == "TRUE", libs.strip()


R_OK, R_LIBS = _probe_r()
needs_r = pytest.mark.skipif(not R_OK, reason="R with shiny and the current cytoElements is not installed")


@pytest.fixture(autouse=True)
def real_r_libraries(monkeypatch):
    if R_LIBS:
        monkeypatch.setenv("R_LIBS", R_LIBS)


PREAMBLE = r'''
args <- commandArgs(TRUE)
plugin <- args[1]; helpers <- args[2]; root <- args[3]
suppressPackageStartupMessages({library(shiny); library(cytoElements)})
check <- function(ok, what) if (!isTRUE(ok)) stop("FAILED: ", what, call. = FALSE)

make_fb <- function(root) {
  dir.create(file.path(root, "fcs"), recursive = TRUE)
  dir.create(file.path(root, "fb"))
  set.seed(3)
  for (k in 1:4) {
    m <- cbind(`FSC-A` = runif(1500, 0, 1e5),
               CD3 = c(rnorm(750, 0, 80), rnorm(750, 3000, 500)),
               CD4 = c(rnorm(750, 0, 120), rnorm(750, 5000, 800)),
               CD8 = c(rnorm(750, 0, 100), rnorm(750, 2000, 400)))
    flowCore::write.FCS(flowCore::flowFrame(m), file.path(root, "fcs", sprintf("s%d.fcs", k)))
  }
  fb <- suppressMessages(fb_initiate("demo", file.path(root, "fb"), file.path(root, "fcs"), cytometer = "flow"))
  fb@panel$antigen <- fb@panel$fcs_colname
  fb <- suppressMessages(fb_tr_set_params(fb, "asinh", 500, overwrite = TRUE))
  fb@pheno$batch <- c("b1", "b1", "b2", "b2")
  fb@pheno$condition <- c("ctrl", "trt", "ctrl", "trt")
  fb@options$do_compensate <- FALSE
  invisible(fb_write(fb))
  file.path(root, "fb")
}
'''


def _run_r(code: str, tmp_path: Path, timeout=900) -> subprocess.CompletedProcess:
    script = tmp_path / "check.R"
    script.write_text(PREAMBLE + code, encoding="utf-8")
    return subprocess.run([RSCRIPT, str(script), str(PLUGIN), str(HELPERS), str(tmp_path / "work")],
                          capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")


def _assert_ok(r):
    assert r.returncode == 0 and "ALL OK" in r.stdout, r.stdout[-3000:] + r.stderr[-3000:]


@needs_r
def test_the_script_writes_the_flowbunch_the_report_and_the_views(tmp_path):
    """Stage 2 alone, with an answer made by the functions of the app."""
    code = r'''
sys.source(file.path(plugin, "app", "R", "tr_state.R"), envir = globalenv())
fb_dir <- make_fb(root)
open_fb <- function() fb_open(project_dir = fb_dir, from = "rdata", check_fcs = FALSE)
rmd <- file.path(plugin, "script.Rmd")

render_step <- function(name, status = "applied", result) {
  step <- file.path(root, name)
  dir.create(step)
  rf <- file.path(step, "interactive_result.json")
  jsonlite::write_json(list(status = status, result = result), rf, auto_unbox = TRUE, null = "null",
                       na = "null", pretty = TRUE, digits = NA)
  cfg <- list(flowbunch_dir = fb_dir, n_cells = 500L, seed = 1L, interactive_result = rf,
              data_dir = file.path(step, "data"), reports_dir = file.path(step, "reports"),
              step_dir = step, helpers_dir = helpers, step_id = "AAAAAAA", label = name, comment = "",
              input_steps = list(flowbunch_dir = "BBBBBBB"))
  pf <- file.path(step, "run_parameters.json")
  jsonlite::write_json(cfg, pf, auto_unbox = TRUE)
  err <- tryCatch({
    rmarkdown::render(rmd, params = list(params_file = pf), output_dir = step, output_file = "report.html",
                      knit_root_dir = step, envir = new.env(), quiet = TRUE)
    NULL
  }, error = function(e) conditionMessage(e))
  list(step = step, error = err)
}
answer <- function(edit, grouping = list(group1 = "", group2 = "", filter_col = "", filter_values = character(0),
                                          interaction = FALSE)) {
  s <- tr_state_init(open_fb())
  edit(s) -> s
  tr_state_result(s, grouping, list(chan_y = "CD4", margin_x = "nop", margin_y = "clip", neg_rand = NA_real_,
                                    pal_density = "viridis", pal_intensity = "magma", color_by_x = FALSE),
                  list(n_cells = 500L, seed = 1L), "demo")
}

# ---- CD3 changed: cofactor, offset and limits; grouped by batch, filtered on the condition
res <- answer(function(s) { s$cofactor[1] <- 300; s$offset[1] <- 40; s$x_max[1] <- 5; s },
              list(group1 = "batch", group2 = "", filter_col = "condition", filter_values = "ctrl",
                   interaction = FALSE))
out <- render_step("changed", result = res)
check(is.null(out$error), paste("render:", out$error))
step <- out$step
check(file.exists(file.path(step, "report.html")), "report")
check(file.exists(file.path(step, "reports", "transformations.csv")), "csv")
check(file.exists(file.path(step, "reports", "figures", "CD3.png")), "the view of the changed channel")
check(!file.exists(file.path(step, "reports", "figures", "CD4.png")), "no view for a channel that did not change")
new <- fb_open(project_dir = file.path(step, "data"), from = "rdata", check_fcs = FALSE)
tab <- fb_tr_get_table(new, limits = TRUE)
check(identical(tab$channel, c("CD3", "CD4", "CD8")), "channels")
check(tab$params[1] == 300 && tab$offset[1] == 40 && tab$x_max[1] == 5, "the new transformation of CD3")
check(all(tab$params[2:3] == 500) && all(tab$offset[2:3] == 0), "the others unchanged")
check(all(tab$x_min == -1) && all(tab$c_max == 5), "default limits written for every channel")
check(new@options$transforms[["CD3"]](340) == asinh(1), "the function uses the offset")
src <- fb_tr_get_table(open_fb())
check(all(src$params == 500), "the source flowBunch is untouched")
check(!"x_min" %in% colnames(open_fb()@panel), "the source has no limit columns")
check(all(file.exists(new@pheno$file_name)), "the FCS files are found from the new folder")
csv <- read.csv(file.path(step, "reports", "transformations.csv"))
check(identical(csv$changed, c(TRUE, FALSE, FALSE)), "changed flags in the csv")
html <- paste(readLines(file.path(step, "report.html"), warn = FALSE), collapse = "\n")
check(grepl("1 of 3 channel", html), "verdict in the report")
check(grepl("no display limits", html), "the note about the limits")
check(grepl("batch", html) && grepl("condition in ctrl", html), "grouping and filter in the summary")
check(grepl("data:image/png", html), "the view is in the report")

# ---- more channels changed than the six that were once the limit: all of them are drawn
many <- file.path(root, "many")
dir.create(file.path(many, "fcs"), recursive = TRUE)
dir.create(file.path(many, "fb"))
markers <- paste0("MK", 1:8)
for (k in 1:2) {
  m <- sapply(c("FSC-A", markers), function(ch) c(rnorm(300, 0, 100), rnorm(300, 3000, 500)))
  flowCore::write.FCS(flowCore::flowFrame(m), file.path(many, "fcs", sprintf("s%d.fcs", k)))
}
fb <- suppressMessages(fb_initiate("demo", file.path(many, "fb"), file.path(many, "fcs"), cytometer = "flow"))
fb@panel$antigen <- fb@panel$fcs_colname
fb <- suppressMessages(fb_tr_set_params(fb, "asinh", 500, overwrite = TRUE))
fb@options$do_compensate <- FALSE
invisible(fb_write(fb))
first_fb_dir <- fb_dir
fb_dir <- file.path(many, "fb")
res <- answer(function(s) { s$cofactor[] <- 300; s })
out <- render_step("all", result = res)
check(is.null(out$error), paste("render all:", out$error))
drawn <- sub("[.]png$", "", list.files(file.path(out$step, "reports", "figures")))
check(length(res$changed) == 8 && setequal(drawn, res$changed), "a view for each of the changed channels")
fb_dir <- first_fb_dir

# ---- nothing changed
out <- render_step("same", result = answer(function(s) s))
check(is.null(out$error), paste("render same:", out$error))
html <- paste(readLines(file.path(out$step, "report.html"), warn = FALSE), collapse = "\n")
check(grepl("No transformation changed", html), "verdict when nothing changed")
check(!dir.exists(file.path(out$step, "reports", "figures")), "no views")

# ---- a channel switched to none, limits cleared (NA all the way through the file)
res <- answer(function(s) { s$method[2] <- "none"; s$c_min <- NA; s$c_max <- NA; s })
out <- render_step("none", result = res)
check(is.null(out$error), paste("render none:", out$error))
tab <- fb_tr_get_table(fb_open(project_dir = file.path(out$step, "data"), from = "rdata", check_fcs = FALSE),
                       limits = TRUE)
check(tab$method[2] == "none" && is.na(tab$offset[2]) && all(is.na(tab$c_min)) && all(tab$x_max == 6),
      "none, and the limits that were cleared")

# ---- what is refused
out <- render_step("cancelled", status = "cancelled", result = list())
check(!is.null(out$error) && grepl("did not apply", out$error), "a cancelled answer stops the script")
res <- answer(function(s) s)
res$transformations$channel[1] <- "CD99"
out <- render_step("unknown", result = res)
check(!is.null(out$error) && grepl("CD99", out$error), "an unknown channel stops the script")
res <- answer(function(s) { s$cofactor[1] <- -5; s })
out <- render_step("negative", result = res)
check(!is.null(out$error) && grepl("CD3", out$error), "a wrong cofactor stops the script")
check(!file.exists(file.path(out$step, "data")) || length(list.files(file.path(out$step, "data"))) == 0,
      "nothing is written when the answer is wrong")
cat("ALL OK\n")
'''
    _assert_ok(_run_r(code, tmp_path))


@needs_r
def test_the_real_app_starts_under_the_run_manager(tmp_path):
    """The app starts as the core starts it: it says where it listens, answers with the token only, and
    stops with the step. A browser session is covered by the module tests."""
    pytest.importorskip("PySide6")
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtWidgets import QApplication
    from cytoflowgui.manifest import read_manifest
    from cytoflowgui.services.runmanager import RunManager
    from cytoflowgui.services.workspace import Workspace

    QApplication.instance() or QApplication([])
    make = tmp_path / "make.R"
    make.write_text(PREAMBLE + '\ncat(make_fb(root), "\\n")\n', encoding="utf-8")
    done = subprocess.run([RSCRIPT, str(make), str(PLUGIN), str(HELPERS), str(tmp_path / "data")],
                          capture_output=True, text=True, timeout=600, encoding="utf-8", errors="replace")
    assert done.returncode == 0, done.stderr
    fb_dir = done.stdout.strip().splitlines()[-1]

    m = read_manifest(PLUGIN)
    assert m.error is None, m.error
    Workspace.create(tmp_path / "ws")
    rm = RunManager()
    rm.set_workspace(Workspace.open(tmp_path / "ws"))
    ready, finished = [], []
    rm.interactive_ready.connect(lambda sid, url: ready.append(url))
    rm.run_finished.connect(finished.append)
    try:
        step = rm.start(RSCRIPT, m, {"flowbunch_dir": fb_dir, "n_cells": 500, "seed": 1})
        end = time.time() + 120
        while not ready and not finished and time.time() < end:
            QCoreApplication.processEvents()
            time.sleep(0.05)
        log = (rm.registry.step_dir(step) / "console.log").read_text(encoding="utf-8")
        assert ready, log
        with urllib.request.urlopen(ready[0], timeout=30) as page:
            html = page.read().decode("utf-8")
            assert page.status == 200 and "Transformation of the channels" in html
            assert "tr-channel" in html and "tr-cofactor" in html and "tr-offset" in html
        with pytest.raises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(ready[0].split("?")[0], timeout=30)
        assert refused.value.code == 403
        rm.cancel(step.id)
        end = time.time() + 60
        while not finished and time.time() < end:
            QCoreApplication.processEvents()
            time.sleep(0.05)
        assert finished and finished[0].status == "cancelled"
    finally:
        rm.shutdown()
