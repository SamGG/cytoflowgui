"""The 'UMAP' plugin of the plugins repository: its form and its script must agree. The R test runs two UMAP
steps in a row on a tiny synthetic flowBunch: the second reuses the neighbors of the first."""
import importlib.util
import json
import re
import shutil
import subprocess
from pathlib import Path

import openpyxl
import pytest

ROOT = Path(__file__).resolve().parents[2]
PLUGINS = ROOT / "cytoflowplugins" / "plugins"
PLUGIN = PLUGINS / "flowbunch_umap"
HELPERS = Path(__file__).resolve().parents[1] / "cytoflowgui" / "rhelpers"
RSCRIPT = shutil.which("Rscript")

pytestmark = pytest.mark.skipif(not PLUGIN.is_dir(), reason="the plugins repository is not next to this one")


def _load():
    spec = importlib.util.spec_from_file_location("fbumap_gui", PLUGIN / "gui.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _vec(rtype, values):
    return {"type": rtype, "values": values}


def _flowbunch(folder: Path, cells=True, name="demo") -> Path:
    """A <name>-meta.json with a panel, with or without cells (the blocks are not needed by the form)."""
    folder.mkdir(parents=True, exist_ok=True)
    doc = {"format": "cytoElements flowBunch", "version": 2, "name": name, "slots": {
        "panel": {"type": "data.frame", "class": "data.frame", "nrow": 4, "columns": [
            {"name": "fcs_colname", **_vec("character", ["FSC-A", "Nd142Di", "Nd143Di", "Time"])},
            {"name": "antigen", **_vec("character", [None, "CD3", "CD4", None])}]}},
        "cells": {"folder": f"{name}-cells", "n": 300, "columns": [], "blocks": []} if cells else None}
    (folder / f"{name}-meta.json").write_text(json.dumps(doc), encoding="utf-8")
    return folder


def _analysis_info(folder: Path, rows, name="demo"):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "analysis_info"
    ws.append(["name", "type", "step_id", "source", "method", "params", "markers", "created_at", "model", "nn"])
    for r in rows:
        ws.append(r)
    wb.save(folder / f"{name}-meta.xlsx")


@pytest.fixture
def tool():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from cytoflowgui.api import ToolContext
    from cytoflowgui.manifest import read_manifest
    QApplication.instance() or QApplication([])
    return _load().FlowBunchUmapTool(read_manifest(PLUGIN), ToolContext(lambda: None, None))


def test_manifest_keeps_the_lineage_of_the_flowbunch():
    pytest.importorskip("PySide6")
    from cytoflowgui.manifest import read_manifest
    m = read_manifest(PLUGIN)
    assert m.error is None
    assert [(i.param, i.lineage) for i in m.inputs] == [("flowbunch_dir", True)]
    assert "uwot" in m.requires_r


def test_a_flowbunch_without_cells_is_refused(tool, tmp_path):
    tool.flowbunch_dir.edit.setText(str(_flowbunch(tmp_path / "fb", cells=False)))
    assert "holds no cells" in tool.validate()
    assert "holds no cells" in tool.folder_note.text()


def test_the_markers_and_the_defaults(tool, tmp_path):
    tool.flowbunch_dir.edit.setText(str(_flowbunch(tmp_path / "fb")))
    assert tool.validate() is None
    assert "300 sampled cells" in tool.folder_note.text()
    assert tool.markers.markers() == ["FSC-A", "CD3", "CD4", "Time"]
    p = tool.collect_parameters()
    assert {k: p[k] for k in ("method", "n_neighbors", "learning_rate", "n_epochs", "min_dist", "bandwidth",
                              "init", "seed", "store_model")} == {
        "method": "umap", "n_neighbors": 15, "learning_rate": 1, "n_epochs": 200, "min_dist": 0.1,
        "bandwidth": 1, "init": "spectral", "seed": 42, "store_model": True}
    assert p["markers"] == [] and "name" not in p and not hasattr(tool, "name")   # no name row
    tool.markers.set_selected(["CD3"])
    assert "at least two markers" in tool.validate()
    tool.markers.set_selected(["CD3", "CD4"])
    assert tool.collect_parameters()["markers"] == ["Nd142Di", "Nd143Di"]


def _pheno(folder: Path, columns, name="demo", values=None):
    """A pheno sheet of four files; each column has two levels of two files, unless `values` gives its values."""
    values = values or {}
    n = max([4, *(len(v) for v in values.values())])
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "pheno"
    ws.append(["file_name", "file_no", *columns])
    for i in range(n):
        ws.append([f"f{i}.fcs", i + 1, *[values[c][i] if c in values else f"{c}{i // 2}" for c in columns]])
    wb.save(folder / f"{name}-meta.xlsx")


def test_density_columns_rules(tool, tmp_path):
    folder = _flowbunch(tmp_path / "fb")
    _pheno(folder, ["two", "many", "single", "major", "constant", "empty", "with_na"], values={
        "two": ["a", "a", "b", "b"] * 5,                                     # 2 levels of 10 files: kept
        "many": [f"L{i}" for i in range(20)],                                # 20 levels: hidden
        "single": ["a"] * 10 + ["b"] * 9 + ["c"],                            # a level with 1 file: hidden
        "major": ["a"] * 18 + ["b"] * 2,                                     # 90 % in one level: hidden
        "constant": ["x"] * 20,                                              # one level: hidden
        "empty": [None] * 20,                                                # no value: hidden
        "with_na": ["a", "a", "b", "b"] + ["NA"] * 8 + [None] * 8})          # NA and empty left out: kept
    tool.flowbunch_dir.edit.setText(str(folder))
    kept, hidden = _load().density_columns(tool.table)
    assert kept == ["two", "with_na"]
    assert hidden == {"many": "20 levels", "single": "a level with 1 file",
                      "major": "one level holds 90 % of the files", "constant": "one level", "empty": "no value"}
    assert tool.density_by.columns() == ["two", "with_na"]
    assert tool.density_note.text().startswith("Not proposed: many (20 levels), single (a level with 1 file)")
    tool.density_by.setText("many, two")                                     # a hidden column can be typed
    assert tool.collect_parameters()["density_by"] == ["many", "two"]


def test_a_remembered_column_that_fails_the_rules_is_not_filled_in(tool, tmp_path):
    from cytoflowgui.api import ToolContext
    from cytoflowgui.services.workspace import Workspace
    folder = _flowbunch(tmp_path / "fb")
    _pheno(folder, ["condition", "batch"], values={"batch": ["b1"] * 4})
    ws = Workspace.create(tmp_path / "ws")
    tool.ctx = ToolContext(lambda: ws, None)
    tool.flowbunch_dir.edit.setText(str(folder))
    assert tool.collect_parameters()["density_by"] == ["condition"]
    assert tool.density_note.text() == "Not proposed: batch (one level)"
    ws.close()


def test_density_by_is_filled_with_the_condition_and_batch_columns(tool, tmp_path):
    from cytoflowgui.api import ToolContext
    from cytoflowgui.services.workspace import Workspace
    assert tool.collect_parameters()["density_by"] == ["condition", "batch"]   # no table: the usual names
    folder = _flowbunch(tmp_path / "fb")
    _pheno(folder, ["group", "run", "donor"])
    ws = Workspace.create(tmp_path / "ws")
    ws.remember("columns/condition", "group")
    ws.remember("columns/batch", "run")
    tool.ctx = ToolContext(lambda: ws, None)
    tool.flowbunch_dir.edit.setText(str(folder))
    assert tool.collect_parameters()["density_by"] == ["group", "run"]          # remembered, in the table
    assert "file_no" not in tool.density_by.columns() and "donor" in tool.density_by.columns()
    tool.density_by.setText("donor")                                            # changed: kept
    tool.flowbunch_dir.edit.setText("")
    tool.flowbunch_dir.edit.setText(str(folder))
    assert tool.collect_parameters()["density_by"] == ["donor"]
    tool.density_by.setText("")                                                 # emptied: no plot, kept
    tool.flowbunch_dir.edit.setText(str(tmp_path))
    assert tool.collect_parameters()["density_by"] == []
    ws.close()


def test_density_by_round_trip_and_older_steps(tool, tmp_path):
    folder = _flowbunch(tmp_path / "fb")
    _pheno(folder, ["condition", "batch", "donor"])
    tool.flowbunch_dir.edit.setText(str(folder))
    tool.density_by.setText("donor, batch")
    p = tool.collect_parameters()
    assert p["density_by"] == ["donor", "batch"]
    fresh = _load().FlowBunchUmapTool(tool.manifest, tool.ctx)
    assert fresh.apply_parameters(p) == [] and fresh.collect_parameters()["density_by"] == ["donor", "batch"]
    old = {k: v for k, v in p.items() if k != "density_by"}
    fresh.apply_parameters(old)                                                 # an older step: none
    assert fresh.collect_parameters()["density_by"] == []


def test_min_dist_is_for_umap_only(tool):
    assert tool.min_dist.isEnabled()
    tool.method.setCurrentIndex(tool.method.findData("tumap"))
    assert not tool.min_dist.isEnabled() and tool.bandwidth.isEnabled()


def test_the_form_is_filled_from_a_umap_step(tool, tmp_path):
    folder = _flowbunch(tmp_path / "ABCDEFG_umap" / "data")
    params = {"method": "tumap", "n_neighbors": 30, "learning_rate": 0.5, "n_epochs": 400, "bandwidth": 2,
              "init": "spca", "seed": 7, "cores": 1, "store_model": False}
    _analysis_info(folder, [
        ["SOM", "cluster", "ZZZZZZZ", "import", None, None, None, None, None, None],
        ["tUMAP", "dr", "ABCDEFG", "computed", "uwot::tumap", json.dumps(params), "Nd142Di;Nd143Di", None, None,
         "demo-models/tUMAP-nn-idx.npy;demo-models/tUMAP-nn-dist.npy"],
    ])
    tool.flowbunch_dir.edit.setText(str(folder))
    p = tool.collect_parameters()
    assert {k: p[k] for k in params} == params
    assert p["markers"] == ["Nd142Di", "Nd143Di"]
    assert "'tUMAP' (step ABCDEFG)" in tool.source_note.text()
    # a folder of another step: the defaults stay
    other = _flowbunch(tmp_path / "HIJKLMN_import" / "data")
    _analysis_info(other, [["tUMAP", "dr", "ABCDEFG", "computed", "uwot::tumap", "{}", None, None, None, None]])
    tool.flowbunch_dir.edit.setText(str(other))
    assert tool.source_note.text() == ""


def test_parameters_round_trip(tool, tmp_path):
    tool.flowbunch_dir.edit.setText(str(_flowbunch(tmp_path / "fb")))
    tool.method.setCurrentIndex(tool.method.findData("tumap"))
    tool.n_neighbors.setValue(25)
    tool.learning_rate.setCurrentIndex(tool.learning_rate.findData(4))
    tool.init.setCurrentIndex(tool.init.findData("random"))
    tool.seed.setValue(3)
    tool.store_model.setChecked(False)
    tool.markers.set_selected(["CD3", "CD4"])
    p = tool.collect_parameters()
    fresh = _load().FlowBunchUmapTool(tool.manifest, tool.ctx)
    assert fresh.apply_parameters(p) == []
    assert fresh.collect_parameters() == p
    assert fresh.apply_parameters({**p, "name": "my map"}) == []            # an older step: the name is ignored
    assert fresh.collect_parameters() == p


def test_every_parameter_of_the_form_is_used_by_the_script(tool, tmp_path):
    tool.flowbunch_dir.edit.setText(str(_flowbunch(tmp_path / "fb")))
    script = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    used = set(re.findall(r"cfg\$([A-Za-z_]+)", script))
    assert set(tool.collect_parameters()) <= used


# ---- R
def _probe_r():
    """(is the R stack there, its library folders). Read before the isolation of the tests, which moves
    LOCALAPPDATA, where the user library of R lives."""
    if not RSCRIPT:
        return False, ""
    expr = ("cat(all(sapply(c('uwot','rmarkdown','knitr'),requireNamespace,quietly=TRUE)) && "
            "'fb_umap' %in% getNamespaceExports('cytoElements'), "
            "paste(.libPaths(), collapse = .Platform$path.sep), sep = '\\n')")
    r = subprocess.run([RSCRIPT, "-e", expr], capture_output=True, text=True, timeout=120)
    ok, _, libs = r.stdout.partition("\n")
    return ok.strip() == "TRUE", libs.strip()


R_OK, R_LIBS = _probe_r()

CHAIN = r'''
args <- commandArgs(TRUE)
plugins <- args[1]; helpers <- args[2]; root <- args[3]
suppressPackageStartupMessages(library(cytoElements))
check <- function(ok, what) if (!isTRUE(ok)) stop("FAILED: ", what, call. = FALSE)

# a flowBunch with 400 sampled cells, not transformed, in the data folder of a step
src <- file.path(root, "AAAAAAA_import", "data")
dir.create(src, recursive = TRUE)
fb <- flowBunch()
fb@pheno <- data.frame(file_name = c("a.fcs", "b.fcs"), sample_id = c("a", "b"), file_no = 1:2,
                       condition = c("ctrl", NA), batch = c("b1", "b1"), stringsAsFactors = FALSE)
fb@panel <- data.frame(fcs_colname = c("FSC-A", "CD3", "CD4", "CD8"), antigen = c("FSC-A", "CD3", "CD4", "CD8"),
                       stringsAsFactors = FALSE)
fb <- suppressMessages(fb_tr_set_params(fb, "asinh", 5))
set.seed(4)
g <- rep(1:4, length.out = 400)
fb@exprs <- data.frame(`FSC-A` = runif(400, 0, 1e5), CD3 = 5 * sinh(rnorm(400, g)), CD4 = 5 * sinh(rnorm(400, -g)),
                       CD8 = 5 * sinh(rnorm(400, g %% 2)), file_no = rep(1:2, 200L), cell_no = 1:400,
                       check.names = FALSE)
fb@storage$basen <- "demo"
fb@storage$dirn <- src
invisible(fb_write(fb, write_exprs = TRUE))

run <- function(name, step_id, params, input_step) {
  step <- file.path(root, paste0(step_id, "_", name))
  dir.create(step)
  cfg <- c(params, list(data_dir = file.path(step, "data"), reports_dir = file.path(step, "reports"),
                        step_dir = step, helpers_dir = helpers, step_id = step_id, label = name, comment = "",
                        input_steps = list(flowbunch_dir = input_step)))
  pf <- file.path(step, "run_parameters.json")
  jsonlite::write_json(cfg, pf, auto_unbox = TRUE, null = "null")
  err <- tryCatch({
    rmarkdown::render(file.path(plugins, "flowbunch_umap", "script.Rmd"), params = list(params_file = pf),
                      output_dir = step, output_file = "report.html", knit_root_dir = step, envir = new.env(),
                      quiet = TRUE)
    NULL
  }, error = function(e) conditionMessage(e))
  html <- if (is.null(err)) paste(readLines(file.path(step, "report.html"), warn = FALSE), collapse = "\n") else ""
  list(step = step, error = err, html = html)
}
params <- function(dir, ...) {
  modifyList(list(flowbunch_dir = dir, method = "umap", n_neighbors = 15L, learning_rate = 1, n_epochs = 50L,
                  min_dist = 0.1, bandwidth = 1, init = "spca", seed = 42L, store_model = FALSE, cores = 2L,
                  markers = c("CD3", "CD4", "CD8"), name = NULL), list(...))
}

one <- run("umap", "BBBBBBB", params(src, density_by = c("condition", "batch", "nope")), "AAAAAAA")
check(is.null(one$error), paste("first UMAP:", one$error))
# the density by level: one figure per column, one panel per level, the counts of all the cells
check(grepl("Density by level", one$html), "the density by level")
check(grepl("Cells by level: ctrl (200), NA (200).", one$html, fixed = TRUE), "the levels of the condition, NA last")
check(grepl("Cells by level: b1 (400).", one$html, fixed = TRUE), "the level of the batch")
check(grepl("nope is not a column of the pheno table", one$html), "a missing column is told")
check(lengths(regmatches(one$html, gregexpr("<img", one$html))) >= 4, "density, two figures by level, markers")
check(!grepl("## Error", one$html, fixed = TRUE), "no chunk failed")
d1 <- file.path(one$step, "data")
fb1 <- suppressMessages(fb_open(project_dir = d1, from = "rdata", check_fcs = FALSE))
info <- fb_analysis_info(fb1, "UMAP")
check(identical(info$step_id, "BBBBBBB") && identical(info$markers, "CD3;CD4;CD8"), "provenance")
check(all(file.exists(fb_analysis_file(fb1, "UMAP", "nn"))), "the neighbors are saved")
check(is.na(info$model), "no model asked")
check(identical(fb1@exprs$CD3, fb@exprs$CD3 + 0) || max(abs(fb1@exprs$CD3 - fb@exprs$CD3)) < 1e-3 * max(abs(fb@exprs$CD3)),
      "the cells are not transformed")
check(grepl("CD3=asinh\\(5\\)", info$params), "the values were transformed for uwot")
check(grepl("Density", one$html) && grepl("<img", one$html), "the report has its plots")

# a UMAP step plugged after it: other min_dist and seed, the neighbors reused
# (with the options of the workspace: colour scales, contour lines, order of the markers)
opts <- file.path(root, "workspace_options.json")
jsonlite::write_json(list(schema = 1, density_color_scale = "Inferno", marker_color_scale = "RdBu",
                          density_contours = TRUE, markers_order = c("cd8", "CD4")), opts, auto_unbox = TRUE)
two <- run("umap", "CCCCCCC", params(d1, min_dist = 0.5, seed = 7L, workspace_options = opts), "BBBBBBB")
check(is.null(two$error), paste("second UMAP:", two$error))
check(grepl("density Inferno with contour lines, markers RdBu", two$html), "the options in the summary")
check(grepl("enclose 95%, 80%, 50%, 30%, 5% of the cells", two$html), "the contour lines are told")
check(!grepl("with contour lines", one$html), "no contour line without the option")
fb2 <- suppressMessages(fb_open(project_dir = file.path(two$step, "data"), from = "rdata", check_fcs = FALSE))
info2 <- fb_analysis_info(fb2)
check(identical(info2$name, c("UMAP", "UMAP 2")), "both analyses")
check(grepl('"nn_from":"UMAP"', info2$params[2], fixed = TRUE), "the neighbors of the first step are reused")
check(grepl("were reused", two$html), "the report tells it")
check(all(file.exists(c(fb_analysis_file(fb2, "UMAP", "nn"), fb_analysis_file(fb2, "UMAP 2", "nn")))),
      "the files of both analyses follow the flowBunch")

# with the model: the neighbors are searched again, and the model is saved
three <- run("umap", "DDDDDDD", params(file.path(two$step, "data"), store_model = TRUE, method = "tumap"),
             "CCCCCCC")
check(is.null(three$error), paste("third UMAP:", three$error))
fb3 <- suppressMessages(fb_open(project_dir = file.path(three$step, "data"), from = "rdata", check_fcs = FALSE))
check(file.exists(fb_analysis_file(fb3, "tUMAP", "model")), "the model is saved")
check(grepl("needs its own index", three$html), "why the neighbors were not reused")

# a flowBunch without cells
nocells <- file.path(root, "EEEEEEE_create", "data")
dir.create(nocells, recursive = TRUE)
fb0 <- fb
fb0@exprs <- NULL
fb0@storage$dirn <- nocells
invisible(fb_write(fb0))
four <- run("umap", "FFFFFFF", params(nocells), "EEEEEEE")
check(!is.null(four$error) && grepl("holds no cells", four$error), "a flowBunch without cells stops the step")

# cells drawn from FCS files by 'Sample cells and export FCS' (sample only), then a UMAP
fcs <- file.path(root, "fcs")
dir.create(fcs)
set.seed(5)
for (k in 1:2) {
  m <- cbind(`FSC-A` = runif(300, 0, 1e5), CD3 = 5 * sinh(rnorm(300, k)), CD4 = 5 * sinh(rnorm(300, -k)),
             CD8 = 5 * sinh(rnorm(300)))
  flowCore::write.FCS(flowCore::flowFrame(m), file.path(fcs, sprintf("s%d.fcs", k)))
}
src2 <- file.path(root, "GGGGGGG_create", "data")
dir.create(src2, recursive = TRUE)
fbc <- suppressMessages(fb_initiate("demo", src2, fcs, cytometer = "flow"))
fbc@pheno$n_draw <- 150L
fbc@options$do_compensate <- FALSE
invisible(suppressMessages(fb_write(fbc)))
step <- file.path(root, "HHHHHHH_sample")
dir.create(step)
cfg <- list(flowbunch_dir = src2, counts_col = "n_draw", by = "none", batch_col = NULL,
            cond_col = NULL, annotate = list(), seed = 3L, transform = FALSE, exclude_empty = FALSE,
            data_dir = file.path(step, "data"), reports_dir = file.path(step, "reports"), step_dir = step,
            helpers_dir = helpers, step_id = "HHHHHHH", label = "sample", comment = "",
            input_steps = list(flowbunch_dir = "GGGGGGG"))
pf <- file.path(step, "run_parameters.json")
jsonlite::write_json(cfg, pf, auto_unbox = TRUE, null = "null")
rmarkdown::render(file.path(plugins, "flowbunch_export_fcs", "script.Rmd"), params = list(params_file = pf),
                  output_dir = step, output_file = "report.html", knit_root_dir = step, envir = new.env(),
                  quiet = TRUE)
check(!dir.exists(file.path(step, "data", "fcs")), "sample only: no FCS file")
fbs <- suppressMessages(fb_open(project_dir = file.path(step, "data"), from = "rdata", check_fcs = FALSE))
check(nrow(fbs@exprs) == 300 && all(c("file_no", "cell_no", "CD3") %in% colnames(fbs@exprs)), "the cells are kept")
five <- run("umap", "IIIIIII", params(file.path(step, "data")), "HHHHHHH")
check(is.null(five$error), paste("UMAP of the sampled cells:", five$error))
cat("ALL OK\n")
'''


@pytest.mark.skipif(not R_OK, reason="R with uwot and the current cytoElements is not installed")
def test_two_umap_steps_in_a_row(tmp_path, monkeypatch):
    if R_LIBS:
        monkeypatch.setenv("R_LIBS", R_LIBS)
    script = tmp_path / "chain.R"
    script.write_text(CHAIN, encoding="utf-8")
    r = subprocess.run([RSCRIPT, str(script), str(PLUGINS), str(HELPERS), (tmp_path / "my work").as_posix()],
                       capture_output=True, text=True, timeout=900, encoding="utf-8", errors="replace")
    assert r.returncode == 0 and "ALL OK" in r.stdout, r.stdout[-3000:] + r.stderr[-3000:]
