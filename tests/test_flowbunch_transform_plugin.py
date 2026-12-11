"""The 'Adjust transformations' plugin of the plugins repository: its form, its script and its Shiny app
must agree. Most tests need no R; the ones that run the app logic and the script need R with shiny and the
current cytoElements, on synthetic data only."""
import importlib.util
import json
import re
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "cytoflowplugins" / "plugins" / "flowbunch_transform"
HELPERS = ROOT / "cytoflowgui" / "cytoflowgui" / "rhelpers"
RSCRIPT = shutil.which("Rscript")

pytestmark = pytest.mark.skipif(not PLUGIN.is_dir(), reason="the plugins repository is not next to this one")


def _load():
    spec = importlib.util.spec_from_file_location("fbtransform_gui", PLUGIN / "gui.py")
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
    t = _load().FlowBunchTransformTool(read_manifest(PLUGIN), ToolContext(lambda: None, None))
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
    assert {"cytoElements", "ggplot2", "knitr", "jsonlite", "DT", "shiny"} <= set(m.requires_r)
    assert Version(m.min_app) >= Version("0.12.0") and Version(m.min_app) <= Version(__version__)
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
    assert p["n_cells"] == 2000 and p["seed"] == 1 and Path(p["flowbunch_dir"]) == tmp_path.resolve()
    tool.n_cells.setValue(5000)
    tool.seed.setValue(0)                                   # a seed of 0 is a seed, not "empty"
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


def test_the_layout_of_the_editor():
    app = (PLUGIN / "app" / "app.R").read_text(encoding="utf-8")
    assert "log_cofactor" not in app and "sliderInput" not in app
    assert app.index('"Apply to all channels"') < app.index('"Suggest for all channels"')
    assert app.index('actionButton("cancel"') < app.index('actionButton("apply"') < app.index("sidebarLayout")
    # the table is updated in place, so that the order chosen by the user is kept
    assert "DT::replaceData(" in app and "resetPaging = FALSE" in app
    assert "isolate(state())" in app


def test_cofactors_have_no_decimals_and_the_report_plot_grows_with_the_channels():
    rmd = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    app = (PLUGIN / "app" / "app.R").read_text(encoding="utf-8")
    assert '"cofactor_before", "cofactor_after"), digits = 0)' in rmd
    assert '"cofactor", "suggested"), digits = 0)' in app
    assert "fig.height=plot_height" in rmd and "PLOT_HEIGHT_PER_CHANNEL * length(shown)" in rmd
    assert "head(shown" not in rmd and "head(compare" not in rmd      # every changed channel


def test_the_app_follows_the_contract():
    app = (PLUGIN / "app" / "app.R").read_text(encoding="utf-8")
    assert "cytoflow_protect_ui(" in app and "cytoflow_cfg()" in app
    assert 'cytoflow_finish(status = "cancelled")' in app and "cytoflow_finish(c(" in app
    assert "cytoflow_fail(" in app
    assert "fb_write" not in app and "write.FCS" not in app       # the app never writes data


# ---- R: the same synthetic flowBunch for the tests below
SYNTH = '''
suppressMessages(library(cytoElements))
make_fb <- function(root) {
  dir.create(file.path(root, "fcs"), recursive = TRUE)
  dir.create(file.path(root, "fb"))
  set.seed(3)
  for (k in 1:2) {
    m <- cbind(`FSC-A` = runif(3000, 0, 1e5),
               CD3 = c(rnorm(1500, 0, 80), rnorm(1500, 3000, 500)),
               CD4 = c(rnorm(1500, 0, 120), rnorm(1500, 5000, 800)))
    flowCore::write.FCS(flowCore::flowFrame(m), file.path(root, "fcs", sprintf("s%d.fcs", k)))
  }
  fb <- suppressMessages(fb_initiate("demo", file.path(root, "fb"), file.path(root, "fcs"), cytometer = "flow"))
  fb@panel$antigen <- fb@panel$fcs_colname
  fb <- suppressMessages(fb_tr_set_params(fb, "asinh", 500, overwrite = TRUE))
  fb@pheno$batch <- c("b1", "b2")
  fb@options$do_compensate <- FALSE
  invisible(fb_write(fb))
  file.path(root, "fb")
}
'''


def _probe_r():
    """(is the R stack there, its library folders). Read before the isolation of the tests, which moves
    LOCALAPPDATA, where the user library of R lives."""
    if not RSCRIPT:
        return False, ""
    expr = ("cat(all(sapply(c('shiny','DT','ggplot2','later'),requireNamespace,quietly=TRUE)) && "
            "all(c('fb_tr_set_table','tr_apply') %in% getNamespaceExports('cytoElements')), "
            "paste(.libPaths(), collapse = .Platform$path.sep), sep = '\\n')")
    r = subprocess.run([RSCRIPT, "-e", expr], capture_output=True, text=True, timeout=120)
    ok, _, libs = r.stdout.partition("\n")
    return ok.strip() == "TRUE", libs.strip()


R_OK, R_LIBS = _probe_r()


@pytest.fixture(autouse=True)
def real_r_libraries(monkeypatch):
    if R_LIBS:
        monkeypatch.setenv("R_LIBS", R_LIBS)


needs_r = pytest.mark.skipif(not R_OK, reason="R with shiny and the current cytoElements is not installed")


def _run_r(code: str, tmp_path: Path, *args: str, timeout=300) -> subprocess.CompletedProcess:
    script = tmp_path / "check.R"
    script.write_text(code, encoding="utf-8")
    return subprocess.run([RSCRIPT, str(script), *args], capture_output=True, text=True, timeout=timeout,
                          encoding="utf-8", errors="replace")


@needs_r
def test_the_pure_functions_of_the_app(tmp_path):
    code = '''
args <- commandArgs(TRUE)
suppressMessages(library(cytoElements))
sys.source(file.path(args[1], "app", "R", "helpers_transform.R"), envir = globalenv())
check <- function(ok, what) if (!isTRUE(ok)) stop("FAILED: ", what, call. = FALSE)

tab <- data.frame(channel = c("CD3", "CD4"), antigen = c("CD3", "CD4"),
                  method = c("asinh", "none"), params = c(100, NA), stringsAsFactors = FALSE)
s <- tr_state_init(tab)
check(identical(s$cofactor, c(100, DEFAULT_COFACTOR)), "a channel without cofactor gets the default")
check(!any(tr_changed(s)), "nothing changed at the start")
s$cofactor[2] <- 7                                  # the cofactor of a none channel does not count
check(!any(tr_changed(s)), "cofactor of none is not a change")
s$method[2] <- "asinh"
s$cofactor[1] <- 101
check(all(tr_changed(s)), "method and cofactor changes are seen")
res <- tr_state_result(s)
check(identical(res$changed, c("CD3", "CD4")), "changed channels")
check(identical(names(res$transformations), c("channel", "method", "params")), "table columns")
js <- jsonlite::toJSON(res, auto_unbox = TRUE, digits = NA)
back <- jsonlite::fromJSON(as.character(js), simplifyVector = TRUE)
check(is.data.frame(back$transformations) && isTRUE(all.equal(back$transformations$params, c(101, 7))), "json round trip")

pheno <- data.frame(file_no = 1:6, sample_id = paste0("f", 1:6), file_name = "x",
                    batch = rep(c("b1", "b2"), 3), unique_id = paste0("u", 1:6),
                    constant = "same", stringsAsFactors = FALSE)
ch <- tr_group_choices(pheno)
check(identical(unname(ch), c("", "file_no", "batch")), "group choices: file and a few-valued column only")
cells <- data.frame(file_no = c(1L, 2L, 3L), CD3 = c(1, 2, 3))
check(identical(tr_group_values(cells, pheno, ""), rep("All cells", 3)), "all cells")
check(identical(tr_group_values(cells, pheno, "file_no"), c("f1", "f2", "f3")), "file names")
check(identical(tr_group_values(cells, pheno, "batch"), c("b1", "b2", "b1")), "pheno column")

x <- c(-100, 0, 50, 1e4, NA, Inf)
cells <- data.frame(CD3 = x)
df <- tr_plot_data(cells, rep("g", 6), "CD3", list(method = "none", cofactor = 1),
                   list(method = "asinh", cofactor = 100))
check(nrow(df) == 8 && setequal(df$version, c("Current", "New")), "not finite values are dropped")
check(all.equal(df$value[df$version == "New"], asinh(c(-100, 0, 50, 1e4) / 100)), "new values")
check(all.equal(df$value[df$version == "Current"], c(-100, 0, 50, 1e4)), "current values")
big <- data.frame(CD3 = seq_len(1000))
df <- tr_plot_data(big, rep("g", 1000), "CD3", list(method = "none", cofactor = 1),
                   list(method = "none", cofactor = 1), max_points = 100)
check(sum(df$version == "New") == 100 && min(df$value) == 1 && max(df$value) == 1000, "evenly thinned")
check(identical(tr_label(c("FL1-A", "FL2-A", "FL3-A"), c("CD3", "", NA)),
                c("CD3 (FL1-A)", "FL2-A", "FL3-A")), "labels of the channels")
shown <- tr_table_data(s, c(CD3 = 10, CD4 = NA))
check(identical(shown$channel, s$channel) && identical(shown$suggested, c(10, NA)), "rows of the table")
p <- tr_plot(df, "CD3 (FL1-A)")
check(inherits(p, "ggplot"), "a plot")
cat("ALL OK\\n")
'''
    r = _run_r(code, tmp_path, str(PLUGIN))
    assert r.returncode == 0 and "ALL OK" in r.stdout, r.stdout + r.stderr


@needs_r
def test_the_server_of_the_app(tmp_path):
    """The reactive logic, with shiny::testServer: cytoflow_finish is replaced to catch the answer."""
    code = SYNTH + '''
args <- commandArgs(TRUE)
plugin <- args[1]; helpers <- args[2]; root <- args[3]
suppressPackageStartupMessages(library(shiny))
check <- function(ok, what) if (!isTRUE(ok)) stop("FAILED: ", what, call. = FALSE)
fb_dir <- make_fb(root)

source(file.path(helpers, "shiny_session.R"))
# the helpers of the app, also here: the checks below run outside the app environment
sys.source(file.path(plugin, "app", "R", "helpers_transform.R"), envir = globalenv())
pf <- file.path(root, "run_parameters.json")
writeLines(jsonlite::toJSON(list(
  flowbunch_dir = fb_dir, n_cells = 500L, seed = 1L,
  interactive_result = file.path(root, "interactive_result.json")), auto_unbox = TRUE), pf)
.cfs$cfg <- jsonlite::read_json(pf, simplifyVector = TRUE)
.cfs$token <- "t"
answers <- list()
cytoflow_finish <- function(result = list(), status = c("applied", "cancelled")) {
  answers[[length(answers) + 1]] <<- list(result = result, status = match.arg(status))
}

# in the browser the channel list is empty when the page opens: the table must be drawn all the same
testServer(shinyAppDir(file.path(plugin, "app")), {
  session$setInputs(channel = "")
  drawn <- tryCatch(!is.null(output$table), error = function(e) FALSE)
  check(drawn, "the table is drawn before a channel is chosen")
})

testServer(shinyAppDir(file.path(plugin, "app")), {
  check(nrow(state()) == 2 && identical(state()$channel, c("CD3", "CD4")), "two marker channels")
  check(all(state()$method == "asinh" & state()$cofactor == 500), "the transformations of the flowBunch")
  session$setInputs(channel = "CD3", method = "asinh", cofactor = 500, group = "")
  # a cofactor typed for the channel
  session$setInputs(cofactor = 321)
  check(state()$cofactor[1] == 321 && state()$cofactor[2] == 500, "only CD3 changed")
  check(identical(tr_changed(state()), c(TRUE, FALSE)), "changed flags")
  # the plot data: before and after
  pd <- plot_data()
  check(setequal(pd$version, c("Current", "New")) && nrow(pd) == 2 * nrow(data$cells), "plot data")
  check(max(abs(pd$value[pd$version == "New"] - asinh(data$cells$CD3 / 321))) < 1e-9, "new values use 321")
  check(max(abs(pd$value[pd$version == "Current"] - asinh(data$cells$CD3 / 500))) < 1e-9, "current values use 500")
  # colouring by a pheno column and by file
  session$setInputs(group = "batch")
  check(setequal(groups(), c("b1", "b2")), "colour by batch")
  session$setInputs(group = "file_no")
  check(setequal(groups(), c("s1", "s2")), "colour by file")
  # another channel keeps its own values
  session$setInputs(channel = "CD4")
  check(state()$cofactor[row()] == 500, "CD4 is untouched")
  # a suggestion: the negative population of CD4 has a spread of about 120
  session$setInputs(suggest = 1)
  check(state()$cofactor[2] > 150 && state()$cofactor[2] < 400, "suggested cofactor of CD4")
  check(identical(unname(state()$cofactor[2]), unname(data$suggested[["CD4"]])), "the suggestion is the stored one")
  # none, then reset
  session$setInputs(method = "none")
  check(state()$method[2] == "none" && tr_changed(state())[2], "none is a change from asinh")
  session$setInputs(reset = 1)
  check(state()$method[2] == "asinh" && state()$cofactor[2] == 500, "reset one channel")
  session$setInputs(suggest_all = 1)
  check(all(tr_changed(state())), "suggest all changes the channels that have a suggestion")
  session$setInputs(reset_all = 1)
  check(!any(tr_changed(state())), "reset all")
  # the table and the plot render
  check(!is.null(output$table), "the table renders")
  check(is.character(output$info) && grepl("2 file", output$info), "info text")
  # the click on a row of the table selects the channel
  session$setInputs(table_rows_selected = 1L)
  # apply: the answer carries the table for fb_tr_set_table and the names that changed
  session$setInputs(cofactor = 250)
  session$setInputs(apply = 1)
})
check(length(answers) == 1 && answers[[1]]$status == "applied", "one answer, applied")
res <- answers[[1]]$result
check(identical(res$changed, "CD4") || identical(res$changed, "CD3"), "the changed channel is named")
check(is.data.frame(res$transformations) && nrow(res$transformations) == 2, "table of both channels")
check(res$flowbunch == "demo" && res$sample$n_cells == 500, "context of the answer")
fb <- fb_open(project_dir = fb_dir, from = "rdata", check_fcs = FALSE)
fb2 <- suppressMessages(fb_tr_set_table(fb, res$transformations))      # what the script does
check(250 %in% fb_tr_get_table(fb2)$params, "the answer can be applied")

testServer(shinyAppDir(file.path(plugin, "app")), {
  session$setInputs(cancel = 1)
})
check(length(answers) == 2 && answers[[2]]$status == "cancelled", "cancel")
cat("ALL OK\\n")
'''
    r = _run_r(code, tmp_path, str(PLUGIN), str(HELPERS), str(tmp_path / "work"))
    assert r.returncode == 0 and "ALL OK" in r.stdout, r.stdout + r.stderr


@needs_r
def test_the_script_writes_the_flowbunch_and_the_report(tmp_path):
    """Stage 2 on its own: an answer written by hand, as the editor would give it."""
    code = SYNTH + '''
args <- commandArgs(TRUE)
rmd <- args[1]; helpers <- args[2]; root <- args[3]
check <- function(ok, what) if (!isTRUE(ok)) stop("FAILED: ", what, call. = FALSE)
fb_dir <- make_fb(root)
step <- file.path(root, "step")
dir.create(step)
answer <- list(status = "applied", result = list(
  transformations = data.frame(channel = c("CD3", "CD4"), method = c("asinh", "none"),
                               params = c(160, 500)),
  changed = c("CD3", "CD4"), flowbunch = "demo", sample = list(n_cells = 500L, seed = 1L)))
jsonlite::write_json(answer, file.path(step, "interactive_result.json"), auto_unbox = TRUE, digits = NA)
cfg <- list(
  flowbunch_dir = fb_dir, n_cells = 500L, seed = 1L,
  interactive_result = file.path(step, "interactive_result.json"),
  data_dir = file.path(step, "data"), reports_dir = file.path(step, "reports"),
  step_dir = step, helpers_dir = helpers, step_id = "AAAAAAA", label = "t", comment = "",
  input_steps = list(flowbunch_dir = "BBBBBBB"))
pf <- file.path(step, "run_parameters.json")
jsonlite::write_json(cfg, pf, auto_unbox = TRUE)
rmarkdown::render(rmd, params = list(params_file = pf), output_dir = step, output_file = "report.html",
                  knit_root_dir = step, envir = new.env(), quiet = TRUE)
check(file.exists(file.path(step, "report.html")), "report")
check(file.exists(file.path(step, "reports", "transformations.csv")), "csv")
out <- fb_open(project_dir = file.path(step, "data"), from = "rdata", check_fcs = FALSE)
tab <- fb_tr_get_table(out)
check(identical(tab$method, c("asinh", "none")) && tab$params[1] == 160, "the new transformations are saved")
src <- fb_open(project_dir = fb_dir, from = "rdata", check_fcs = FALSE)
check(all(fb_tr_get_table(src)$params == 500), "the source flowBunch is untouched")
check(all(file.exists(out@pheno$file_name)), "the FCS files are found from the new folder")
csv <- read.csv(file.path(step, "reports", "transformations.csv"))
check(all(csv$changed), "both channels changed")
html <- paste(readLines(file.path(step, "report.html"), warn = FALSE), collapse = "\\n")
check(grepl("2 of 2 channel", html), "verdict in the report")

# an answer that is not applied stops the script
answer$status <- "cancelled"
jsonlite::write_json(answer, file.path(step, "interactive_result.json"), auto_unbox = TRUE, digits = NA)
failed <- inherits(try(rmarkdown::render(rmd, params = list(params_file = pf), output_dir = step,
  output_file = "report2.html", knit_root_dir = step, envir = new.env(), quiet = TRUE), silent = TRUE), "try-error")
check(failed, "a cancelled answer fails the script")
cat("ALL OK\\n")
'''
    r = _run_r(code, tmp_path, str(PLUGIN / "script.Rmd"), str(HELPERS), str(tmp_path / "work"))
    assert r.returncode == 0 and "ALL OK" in r.stdout, r.stdout + r.stderr


@needs_r
def test_the_real_app_starts_under_the_run_manager(tmp_path):
    """The app starts as the core starts it: it says where it listens, answers with the token only, and
    stops with the step. (What happens in a browser session is checked by the server test above.)"""
    pytest.importorskip("PySide6")
    from PySide6.QtCore import QCoreApplication
    from PySide6.QtWidgets import QApplication
    import urllib.error
    from cytoflowgui.manifest import read_manifest
    from cytoflowgui.services.runmanager import RunManager
    from cytoflowgui.services.workspace import Workspace

    QApplication.instance() or QApplication([])
    make = tmp_path / "make.R"
    make.write_text(SYNTH + '\ncat(make_fb(commandArgs(TRUE)[1]), "\\n")\n', encoding="utf-8")
    done = subprocess.run([RSCRIPT, str(make), str(tmp_path / "data")], capture_output=True, text=True,
                          timeout=300, encoding="utf-8", errors="replace")
    assert done.returncode == 0, done.stderr
    fb_dir = done.stdout.strip().splitlines()[-1]

    m = read_manifest(PLUGIN)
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
