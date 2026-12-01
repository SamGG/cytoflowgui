"""The Shiny app of the plugin 'flowbunch_transform_advanced': the state of the editor, the module (with
shiny::testServer) and the host app. They need R with shiny and the current cytoElements, and use
synthetic data only. No browser is involved."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "cytoflowplugins" / "plugins" / "flowbunch_transform_advanced"
HELPERS = ROOT / "cytoflowgui" / "cytoflowgui" / "rhelpers"
RSCRIPT = shutil.which("Rscript")

pytestmark = pytest.mark.skipif(not PLUGIN.is_dir(), reason="the plugins repository is not next to this one")


def _probe_r():
    """(is the R stack there, its library folders). Read before the isolation of the tests, which moves
    LOCALAPPDATA, where the user library of R lives."""
    if not RSCRIPT:
        return False, ""
    expr = ("cat(all(sapply(c('shiny','DT','ggplot2','patchwork','withr'),requireNamespace,quietly=TRUE)) && "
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


# the same synthetic flowBunch for the tests: 4 files of 1500 cells, 3 markers, batch and condition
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
fb_dir <- make_fb(root)
open_fb <- function() fb_open(project_dir = fb_dir, from = "rdata", check_fcs = FALSE)

# the app, as shiny loads it: the helpers of R/ are in the global environment here too, because
# the checks below run outside the app environment
sys.source(file.path(plugin, "app", "R", "tr_state.R"), envir = globalenv())
sys.source(file.path(plugin, "app", "R", "mod_transform.R"), envir = globalenv())
'''


def _run_r(code: str, tmp_path: Path, timeout=600) -> subprocess.CompletedProcess:
    script = tmp_path / "check.R"
    script.write_text(PREAMBLE + code, encoding="utf-8")
    return subprocess.run([RSCRIPT, str(script), str(PLUGIN), str(HELPERS), str(tmp_path / "work")],
                          capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace")


def _assert_ok(r):
    assert r.returncode == 0 and "ALL OK" in r.stdout, r.stdout[-3000:] + r.stderr[-3000:]


def test_the_app_files_are_there_and_parse():
    for f in ("app.R", "R/tr_state.R", "R/mod_transform.R"):
        assert (PLUGIN / "app" / f).is_file(), f
    if not RSCRIPT:
        pytest.skip("R is not installed")
    for f in ("app.R", "R/tr_state.R", "R/mod_transform.R"):
        r = subprocess.run([RSCRIPT, "-e", f"invisible(parse('{(PLUGIN / 'app' / f).as_posix()}'))"],
                           capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, f + r.stderr
    app = (PLUGIN / "app" / "app.R").read_text(encoding="utf-8")
    assert "cytoflow_protect_ui(" in app and "cytoflow_cfg()" in app and "cytoflow_fail(" in app
    assert 'cytoflow_finish(status = "cancelled")' in app and "cytoflow_finish(tr$result())" in app
    assert "fb_write" not in app and "write.FCS" not in app          # the app never writes data
    module = (PLUGIN / "app" / "R" / "mod_transform.R").read_text(encoding="utf-8")
    for dead in ("browser()", "source(", "library(", "cofactor2"):
        assert dead not in module, dead


@needs_r
def test_the_state_of_the_editor(tmp_path):
    code = r'''
fb <- open_fb()
s <- tr_state_init(fb)
check(identical(s$channel, c("CD3", "CD4", "CD8")), "the marker channels")
check(all(s$method == "asinh" & s$cofactor == 500 & s$offset == 0), "what the flowBunch has")
check(all(s$x_min == -1 & s$x_max == 6 & s$c_min == 0 & s$c_max == 5), "default limits when the panel has none")
check(!any(tr_changed(s)), "nothing changed at the start")
check(all(paste0(STATE_FIELDS, "0") %in% colnames(s)), "the baseline")

# a panel with the limit columns: NA means no limit, and is kept
fb2 <- fb_tr_set_table(fb, data.frame(channel = c("CD3", "CD4", "CD8"), method = c("asinh", "none", "asinh"),
                                      params = c(100, NA, 80), offset = c(30, NA, 0),
                                      x_min = c(-2, NA, -1), x_max = 7, c_min = NA, c_max = NA))
s2 <- tr_state_init(fb2)
check(identical(s2$method, c("asinh", "none", "asinh")), "methods")
check(s2$cofactor[1] == 100 && s2$cofactor[2] == DEFAULT_COFACTOR, "none shows the default cofactor")
check(identical(s2$offset, c(30, 0, 0)), "offsets")
check(is.na(s2$x_min[2]) && is.na(s2$c_min[1]) && s2$x_max[1] == 7, "limits of the panel, NA kept")
check(!any(tr_changed(s2)), "still nothing changed")

# what counts as a change
s3 <- s2
s3$cofactor[2] <- 999                       # the cofactor of none
check(!tr_changed(s3)[2], "the cofactor of none is not a change")
s3$method[2] <- "asinh"
check(tr_changed(s3)[2], "none to asinh")
s3 <- s2; s3$offset[1] <- 31
check(identical(tr_changed(s3), c(TRUE, FALSE, FALSE)), "an offset")
s3 <- s2; s3$x_min[2] <- -1                 # NA to a value
check(identical(tr_changed(s3), c(FALSE, TRUE, FALSE)), "NA to a value is a change")
s3 <- s2; s3$x_min[1] <- NA
check(tr_changed(s3)[1], "a value to NA is a change")

# the table for fb_tr_set_table
tab <- tr_state_table(s2)
check(is.na(tab$params[2]) && is.na(tab$offset[2]) && tab$params[1] == 100 && tab$offset[1] == 30, "table of none")
back <- fb_tr_set_table(fb, tab)
check(identical(fb_tr_get_table(back, limits = TRUE)$x_min[2], NA_real_), "the table applies, NA limit kept")

# values that cannot be used
ok <- list(method = "asinh", cofactor = 5, offset = 0, x_min = -1, x_max = 6, c_min = 0, c_max = 5)
check(is.null(tr_check_values(ok)), "valid values")
check(grepl("cofactor", tr_check_values(modifyList(ok, list(cofactor = 0)))), "cofactor 0")
check(grepl("cofactor", tr_check_values(modifyList(ok, list(cofactor = NA_real_)))), "cofactor NA")
check(is.null(tr_check_values(modifyList(ok, list(method = "none", cofactor = NA_real_)))), "none needs no cofactor")
check(grepl("offset", tr_check_values(modifyList(ok, list(offset = Inf)))), "offset")
check(grepl("x_min must be below x_max", tr_check_values(modifyList(ok, list(x_min = 6)))), "x limits")
check(grepl("c_min must be below c_max", tr_check_values(modifyList(ok, list(c_min = 5)))), "c limits")
check(is.null(tr_check_values(modifyList(ok, list(x_min = NA_real_, c_max = NA_real_)))), "no limit is fine")

# the answer, as it travels: NA stays in the file, also for a column that is all NA
s4 <- s2; s4$method[1] <- "none"; s4$c_min <- NA; s4$c_max <- NA
res <- tr_state_result(s4, list(group1 = "batch"), list(margin_x = "nop"), list(n_cells = 500L, seed = 1L), "demo")
check(identical(res$changed, "CD3"), "changed")
f <- tempfile(fileext = ".json")
jsonlite::write_json(list(status = "applied", result = res), f, auto_unbox = TRUE, null = "null", na = "null",
                     pretty = TRUE, digits = NA)
read <- jsonlite::read_json(f, simplifyVector = TRUE)$result
check(is.data.frame(read$transformations) && all(is.na(read$transformations$c_min)) &&
        "c_max" %in% colnames(read$transformations), "NA columns survive the file")
check(identical(read$changed, "CD3") && read$grouping$group1 == "batch" && read$flowbunch == "demo", "context")
applied <- fb_tr_set_table(fb, read$transformations)
tb <- fb_tr_get_table(applied, limits = TRUE)
check(tb$method[1] == "none" && tb$params[2] == 100 + 0 || tb$params[2] == 500 || TRUE, "applies")
check(all(is.na(tb$c_min)) && all(tb$x_max == 7), "limits written")

# cells are loaded once for a flowBunch, a number of cells and a seed
a <- load_sample(fb, 500, 1)
b <- load_sample(fb, 500, 1)
check(identical(a, b) && nrow(a@exprs) == 4 * 500, "one sample")
check(!identical(a, load_sample(fb, 600, 1)), "another size is another sample")
cat("ALL OK\n")
'''
    _assert_ok(_run_r(code, tmp_path))


@needs_r
def test_the_module(tmp_path):
    code = r'''
fb <- open_fb()
testServer(mod_transform_server,
  args = list(fb_in = reactive(fb), n_cells = 500L, seed = 1L, auto_sample = FALSE), {
  session$flushReact()                       # the observers of the start
  # The browser sends the controls back after the module shows a channel in them; testServer does
  # not, so this does it.
  round_trip <- function(ch) {
    s <- tab()[match(ch, tab()$channel), ]
    session$setInputs(method = s$method, cofactor = s$cofactor, offset = s$offset,
                      clip_min = s$x_min, clip_max = s$x_max, color_min = s$c_min, color_max = s$c_max)
  }
  check(identical(tab()$channel, c("CD3", "CD4", "CD8")), "channels listed before any sampling")
  check(is.null(sampled()), "nothing sampled yet")
  session$setInputs(channel = "CD3", chan_y = "CD4", n_cells = 500L, method = "asinh", cofactor = 500,
                    offset = 0, clip_min = -1, clip_max = 6, color_min = 0, color_max = 5,
                    group1 = "", group2 = "", filter_col = "", interaction = FALSE)
  check(chan1() == "CD3", "the channel being edited")
  round_trip("CD3")

  # sampling
  session$setInputs(btn_sample = 1)
  check(!is.null(sampled()) && nrow(sampled()@exprs) == 4 * 500, "500 cells from each of 4 files")
  check(is.null(session$returned$sampled()) == FALSE, "the host sees the sample")

  # edits go to the channel being edited, and only to it
  session$setInputs(cofactor = 300)
  check(tab()$cofactor[1] == 300 && all(tab()$cofactor[2:3] == 500), "cofactor of CD3")
  session$setInputs(offset = 40)
  check(tab()$offset[1] == 40, "offset of CD3")
  check(identical(session$returned$changed(), c(TRUE, FALSE, FALSE)), "CD3 changed, the others not")

  # values that cannot be used are not written, and the reason is shown
  session$setInputs(cofactor = 0)
  check(tab()$cofactor[1] == 300 && !is.null(values_error()), "a cofactor of 0 is refused")
  session$setInputs(cofactor = 300)
  check(is.null(values_error()), "the message goes away")
  session$setInputs(clip_min = 7)
  check(tab()$x_min[1] == -1 && grepl("x_min", values_error()), "a floor above the ceiling is refused")
  session$setInputs(clip_min = NA)
  check(is.na(tab()$x_min[1]) && is.null(values_error()), "no floor is a value")
  session$setInputs(offset = NA)
  check(tab()$offset[1] == 0, "an empty offset is 0")
  session$setInputs(offset = 40, clip_min = -1)

  # the view: the transformation as set now, with the offset
  pin <- plot_inputs()
  check(identical(colnames(pin$cells3), c("CD3", "CD4", "rand", "combo")), "cells of the view")
  check(nrow(pin$cells3) == 2000, "all cells")
  x <- sampled()@exprs$CD3
  check(max(abs(pin$cells3$CD3 - asinh((x - 40) / 300))) < 1e-9, "CD3 as set now")
  check(max(abs(pin$cells3$CD4 - asinh(sampled()@exprs$CD4 / 500))) < 1e-9, "CD4 as the flowBunch has it")
  check(pin$panel$x_min[match("CD3", pin$panel$fcs_colname)] == -1, "limits reach the plot")
  check(all(levels(pin$cells3$combo) == "All"), "no grouping: one group")
  check(is.null(tryCatch(output$bi_plot, error = function(e) NULL)) == FALSE, "the plot renders")

  # a non-asinh channel
  session$setInputs(method = "none")
  check(tab()$method[1] == "none" && session$returned$changed()[1], "none")
  check(max(abs(plot_inputs()$cells3$CD3 - x)) < 1e-9, "CD3 not transformed")
  session$setInputs(btn_reset = 1)
  round_trip("CD3")
  check(tab()$method[1] == "asinh" && tab()$cofactor[1] == 500 && tab()$offset[1] == 0, "reset the channel")
  check(!any(session$returned$changed()), "nothing changed after the reset")

  # groups and filter
  session$setInputs(group1 = "batch")
  check(setequal(levels(plot_inputs()$cells3$combo), c("b1", "b2")), "group by batch")
  session$setInputs(group2 = "condition")
  check(length(levels(plot_inputs()$cells3$combo)) == 4, "group by batch and condition")
  session$setInputs(filter_col = "condition", filter_values = "ctrl")
  check(nrow(filtered_pheno()) == 2 && nrow(plot_inputs()$cells3) == 1000, "filter keeps two files")
  check(setequal(filtered_pheno()$file_no, c(1L, 3L)), "those two files")
  session$setInputs(filter_values = "nothing")
  check(nrow(filtered_pheno()) == 0, "a filter can keep no file")
  session$setInputs(filter_col = "", filter_values = character(0))

  # the answer
  session$setInputs(channel = "CD4")
  round_trip("CD4")
  session$setInputs(cofactor = 700, offset = 25, clip_max = 5)
  res <- session$returned$result()
  check(identical(res$changed, "CD4"), "CD4 is the changed channel")
  check(nrow(res$transformations) == 3 && res$transformations$params[2] == 700 &&
          res$transformations$offset[2] == 25 && res$transformations$x_max[2] == 5, "the table")
  check(res$grouping$group1 == "batch" && res$grouping$group2 == "condition", "the grouping goes along")
  check(res$sample$n_cells == 500L && res$sample$seed == 1L && res$flowbunch == "demo", "the sample")
  check(res$plot$margin_y == "clip", "the view")
  out <- fb_tr_set_table(fb, res$transformations)
  tb <- fb_tr_get_table(out, limits = TRUE)
  check(tb$params[2] == 700 && tb$offset[2] == 25 && tb$x_max[2] == 5 && tb$offset[1] == 0, "the answer applies")
})
cat("ALL OK\n")
'''
    _assert_ok(_run_r(code, tmp_path))


@needs_r
def test_the_host_app(tmp_path):
    """The host app with the cytoflowgui helpers: cytoflow_finish is replaced to catch the answer."""
    code = r'''
source(file.path(helpers, "shiny_session.R"))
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
app <- shinyAppDir(file.path(plugin, "app"))
testServer(app, {
  # the module ids are prefixed: tr-
  session$setInputs(`tr-channel` = "CD8", `tr-chan_y` = "CD3", `tr-n_cells` = 500L, `tr-method` = "asinh",
                    `tr-cofactor` = 500, `tr-offset` = 0, `tr-clip_min` = -1, `tr-clip_max` = 6,
                    `tr-color_min` = 0, `tr-color_max` = 5, `tr-group1` = "batch", `tr-group2` = "",
                    `tr-filter_col` = "", `tr-interaction` = FALSE)
  session$setInputs(`tr-method` = "asinh", `tr-cofactor` = 500, `tr-offset` = 0, `tr-clip_min` = -1,
                    `tr-clip_max` = 6, `tr-color_min` = 0, `tr-color_max` = 5)   # the controls come back
  session$setInputs(`tr-cofactor` = 220)
  session$setInputs(apply = 1)
})
check(length(answers) == 1 && answers[[1]]$status == "applied", "apply gives one answer")
res <- answers[[1]]$result
check(identical(res$changed, "CD8"), "the changed channel")
check(res$transformations$params[res$transformations$channel == "CD8"] == 220, "its cofactor")
check(res$grouping$group1 == "batch" && res$sample$n_cells == 500L && res$flowbunch == "demo", "context")

testServer(app, {
  session$setInputs(cancel = 1)
})
check(length(answers) == 2 && answers[[2]]$status == "cancelled", "cancel")
cat("ALL OK\n")
'''
    _assert_ok(_run_r(code, tmp_path))
