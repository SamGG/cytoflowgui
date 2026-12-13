"""The 'Cluster cells (graph)' plugin of the plugins repository: its form and its script must agree. The R test
clusters a tiny synthetic flowBunch at two resolutions, then runs a UMAP step that reuses its neighbors."""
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
PLUGIN = PLUGINS / "flowbunch_cluster_graph"
HELPERS = Path(__file__).resolve().parents[1] / "cytoflowgui" / "rhelpers"
RSCRIPT = shutil.which("Rscript")

pytestmark = pytest.mark.skipif(not PLUGIN.is_dir(), reason="the plugins repository is not next to this one")


def _load():
    spec = importlib.util.spec_from_file_location("fbcluster_gui", PLUGIN / "gui.py")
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
    return _load().FlowBunchClusterGraphTool(read_manifest(PLUGIN), ToolContext(lambda: None, None))


def test_manifest():
    pytest.importorskip("PySide6")
    from cytoflowgui.manifest import read_manifest
    m = read_manifest(PLUGIN)
    assert m.error is None
    assert [(i.param, i.lineage) for i in m.inputs] == [("flowbunch_dir", True)]
    assert {"igraph", "pheatmap", "cytoElements"} <= set(m.requires_r)
    assert {"BiocNeighbors", "bluster"} <= set(m.requires_bioc) and "FastPG" not in m.requires_r


def test_resolutions_are_checked():
    parse = _load().parse_resolutions
    assert parse("0.5, 1; 2") == ([0.5, 1.0, 2.0], None)
    assert parse("0.3 0.6") == ([0.3, 0.6], None)
    assert "at least one" in parse("  ")[1]
    assert "not a number" in parse("1, x")[1]
    assert "positive" in parse("0, 1")[1] and "positive" in parse("-1")[1]
    assert "At most 5" in parse("1 2 3 4 5 6")[1]
    assert "twice" in parse("1, 1.0")[1]


def test_defaults_and_validation(tool, tmp_path):
    assert "holds no cells" not in (tool.validate() or "")
    tool.flowbunch_dir.edit.setText(str(_flowbunch(tmp_path / "nocells", cells=False)))
    assert "holds no cells" in tool.validate()
    tool.flowbunch_dir.edit.setText(str(_flowbunch(tmp_path / "fb")))
    assert tool.validate() is None
    assert "300 sampled cells" in tool.folder_note.text()
    p = tool.collect_parameters()
    assert {k: p[k] for k in ("k", "knn_method", "graph", "include_self", "algorithm", "n_iterations",
                              "resolutions", "seed")} == {
        "k": 30, "knn_method": "annoy", "graph": "bluster", "include_self": False, "algorithm": "leiden",
        "n_iterations": 10, "resolutions": [0.5, 1.0, 2.0], "seed": 42}
    assert p["markers"] == [] and "name" not in p
    tool.resolutions.setText("1, 1")
    assert "twice" in tool.validate()
    tool.resolutions.setText("1")
    tool.markers.set_selected(["CD3"])
    assert "at least two markers" in tool.validate()


def test_strict_is_shown_but_not_selectable_and_options_follow(tool):
    box = tool.graph
    strict = box.findData("strict")
    assert strict >= 0 and not box.model().item(strict).isEnabled()
    assert not tool.include_self.isEnabled()                       # bluster
    box.setCurrentIndex(box.findData("fastpg"))
    assert tool.include_self.isEnabled()
    assert tool.n_iterations.isEnabled()
    tool.algorithm.setCurrentIndex(tool.algorithm.findData("louvain"))
    assert not tool.n_iterations.isEnabled()
    assert _load()._select(box, "strict") is False                  # a saved 'strict' is not restored
    assert box.currentData() == "fastpg"


def test_the_form_is_filled_from_a_clustering_step(tool, tmp_path):
    folder = _flowbunch(tmp_path / "ABCDEFG_cluster" / "data")
    base = {"k": 20, "knn_method": "exact", "graph": "fastpg", "include_self": True, "algorithm": "leiden",
            "n_iterations": -1, "seed": 7, "cores": 1}
    nn = "demo-models/a-nn-idx.npy;demo-models/a-nn-dist.npy"
    _analysis_info(folder, [
        ["SOM", "cluster", "ZZZZZZZ", "import", None, None, None, None, None, None],
        ["Leiden res 0.3", "cluster", "ABCDEFG", "computed", "igraph::cluster_leiden",
         json.dumps({**base, "resolution": 0.3}), "Nd142Di;Nd143Di", None, None, nn],
        ["Leiden res 1.5", "cluster", "ABCDEFG", "computed", "igraph::cluster_leiden",
         json.dumps({**base, "resolution": 1.5}), "Nd142Di;Nd143Di", None, None, nn],
    ])
    tool.flowbunch_dir.edit.setText(str(folder))
    p = tool.collect_parameters()
    assert {k: p[k] for k in base} == base
    assert p["resolutions"] == [0.3, 1.5] and p["markers"] == ["Nd142Di", "Nd143Di"]
    assert "'Leiden res 1.5' (step ABCDEFG)" in tool.source_note.text()
    # after a UMAP step: only a note on its neighbors
    umap = _flowbunch(tmp_path / "HIJKLMN_umap" / "data")
    _analysis_info(umap, [["UMAP", "dr", "HIJKLMN", "computed", "uwot::umap", "{}", None, None, None, nn]])
    tool.flowbunch_dir.edit.setText(str(umap))
    assert "neighbors saved by step HIJKLMN (UMAP)" in tool.source_note.text()


def test_parameters_round_trip(tool, tmp_path):
    tool.flowbunch_dir.edit.setText(str(_flowbunch(tmp_path / "fb")))
    tool.k.setValue(15)
    tool.knn_method.setCurrentIndex(tool.knn_method.findData("hnsw"))
    tool.graph.setCurrentIndex(tool.graph.findData("fastpg"))
    tool.include_self.setChecked(True)
    tool.algorithm.setCurrentIndex(tool.algorithm.findData("louvain"))
    tool.resolutions.setText("0.2 0.4 0.8 1.6 3.2")
    tool.seed.setValue(3)
    tool.markers.set_selected(["CD3", "CD4"])
    p = tool.collect_parameters()
    assert p["resolutions"] == [0.2, 0.4, 0.8, 1.6, 3.2]
    fresh = _load().FlowBunchClusterGraphTool(tool.manifest, tool.ctx)
    assert fresh.apply_parameters(p) == []
    assert fresh.collect_parameters() == p
    assert "graph strict" in fresh.apply_parameters({**p, "graph": "strict"})[0]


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
    expr = ("cat(all(sapply(c('igraph','bluster','BiocNeighbors','pheatmap','uwot','rmarkdown','knitr'),"
            "requireNamespace,quietly=TRUE)) && 'fb_cluster_graph' %in% getNamespaceExports('cytoElements'), "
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

# a flowBunch with 600 sampled cells in three groups, not transformed, in the data folder of a step
src <- file.path(root, "AAAAAAA_import", "data")
dir.create(src, recursive = TRUE)
fb <- flowBunch()
fb@pheno <- data.frame(file_name = c("a.fcs", "b.fcs"), sample_id = c("a", "b"), file_no = 1:2,
                       stringsAsFactors = FALSE)
fb@panel <- data.frame(fcs_colname = c("FSC-A", "CD3", "CD4", "CD8"), antigen = c("FSC-A", "CD3", "CD4", "CD8"),
                       stringsAsFactors = FALSE)
fb <- suppressMessages(fb_tr_set_params(fb, "asinh", 5))
set.seed(4)
g <- rep(1:3, length.out = 600)
fb@exprs <- data.frame(`FSC-A` = runif(600, 0, 1e5), CD3 = 5 * sinh(rnorm(600, 5 * g, 0.4)),
                       CD4 = 5 * sinh(rnorm(600, -5 * g, 0.4)), CD8 = 5 * sinh(rnorm(600, 5 * (g == 2), 0.4)),
                       file_no = rep(1:2, 300L), cell_no = 1:600, check.names = FALSE)
fb@storage$basen <- "demo"
fb@storage$dirn <- src
invisible(fb_write(fb, write_exprs = TRUE))

run <- function(plugin, name, step_id, params, input_step) {
  step <- file.path(root, paste0(step_id, "_", name))
  dir.create(step)
  cfg <- c(params, list(data_dir = file.path(step, "data"), reports_dir = file.path(step, "reports"),
                        step_dir = step, helpers_dir = helpers, step_id = step_id, label = name, comment = "",
                        input_steps = list(flowbunch_dir = input_step)))
  pf <- file.path(step, "run_parameters.json")
  jsonlite::write_json(cfg, pf, auto_unbox = TRUE, null = "null")
  err <- tryCatch({
    rmarkdown::render(file.path(plugins, plugin, "script.Rmd"), params = list(params_file = pf),
                      output_dir = step, output_file = "report.html", knit_root_dir = step, envir = new.env(),
                      quiet = TRUE)
    NULL
  }, error = function(e) conditionMessage(e))
  html <- if (is.null(err)) paste(readLines(file.path(step, "report.html"), warn = FALSE), collapse = "\n") else ""
  list(step = step, error = err, html = html)
}
cluster_params <- function(dir, ...) {
  modifyList(list(flowbunch_dir = dir, k = 15L, knn_method = "annoy", graph = "bluster", include_self = FALSE,
                  algorithm = "leiden", n_iterations = 10L, resolutions = c(0.2, 1), seed = 42L, cores = 2L,
                  markers = c("CD3", "CD4", "CD8")), list(...))
}

one <- run("flowbunch_cluster_graph", "cluster", "BBBBBBB", cluster_params(src), "AAAAAAA")
check(is.null(one$error), paste("clustering:", one$error))
check(!grepl("## Error", one$html, fixed = TRUE), "no chunk failed")
check(grepl("Agreement between resolutions", one$html), "the agreement")
check(lengths(regmatches(one$html, gregexpr("<img", one$html))) >= 3, "sizes and two heatmaps")
d1 <- file.path(one$step, "data")
fb1 <- suppressMessages(fb_open(project_dir = d1, from = "rdata", check_fcs = FALSE))
info <- fb_analysis_info(fb1)
check(identical(info$name, c("Leiden res 0.2", "Leiden res 1")), "one clustering per resolution")
check(all(info$step_id == "BBBBBBB") && all(info$markers == "CD3;CD4;CD8"), "provenance")
codes <- fb1@exprs[["Leiden_res_0.2"]]
check(all(rowSums(table(codes, g) > 0) == 1) && length(unique(codes)) == 3, "the three groups are found")
check(all(file.exists(fb_analysis_file(fb1, "Leiden res 1", "nn"))), "the neighbors are saved")
check(file.exists(file.path(one$step, "reports", "resolutions.csv")), "the table of the resolutions")
check(length(list.files(file.path(one$step, "reports"), "^mfi_.*\\.csv$")) == 2, "the medians")
check(length(list.files(file.path(one$step, "reports", "figures"), "_mfi\\.png$")) == 2, "the heatmap files")
check(!grepl("## Error", one$html, fixed = TRUE), "no chunk failed in the first clustering")
check(grepl("Median intensity by cluster", one$html) && grepl("Cluster sizes", one$html), "the sections")

# a UMAP step plugged after it reuses its neighbors (16 = k + the cell)
umap <- list(flowbunch_dir = d1, method = "umap", n_neighbors = 16L, learning_rate = 1, n_epochs = 30L,
             min_dist = 0.1, bandwidth = 1, init = "spca", seed = 42L, store_model = FALSE, cores = 2L,
             markers = c("CD3", "CD4", "CD8"))
two <- run("flowbunch_umap", "umap", "CCCCCCC", umap, "BBBBBBB")
check(is.null(two$error), paste("UMAP:", two$error))
check(grepl("were reused", two$html), "the UMAP reuses the neighbors of the clustering")

# a clustering after the UMAP: Louvain, the clusters drawn on the UMAP, the neighbors of the UMAP reused
three <- run("flowbunch_cluster_graph", "cluster", "DDDDDDD",
             cluster_params(file.path(two$step, "data"), algorithm = "louvain", resolutions = 0.5, k = 15L),
             "CCCCCCC")
check(is.null(three$error), paste("clustering after the UMAP:", three$error))
check(grepl("Clusters on UMAP", three$html), "the clusters on the UMAP")
check(grepl("were reused", three$html), "the neighbors of the UMAP are reused")
check(!grepl("## Error", three$html, fixed = TRUE), "no chunk failed")

# the strict graph is refused
four <- run("flowbunch_cluster_graph", "cluster", "EEEEEEE", cluster_params(src, graph = "strict"), "AAAAAAA")
check(!is.null(four$error) && grepl("not available yet", four$error), "strict is refused")
cat("ALL OK\n")
'''


@pytest.mark.skipif(not R_OK, reason="R with igraph, bluster, BiocNeighbors and the current cytoElements is "
                                     "not installed")
def test_cluster_then_umap(tmp_path, monkeypatch):
    if R_LIBS:
        monkeypatch.setenv("R_LIBS", R_LIBS)
    script = tmp_path / "chain.R"
    script.write_text(CHAIN, encoding="utf-8")
    r = subprocess.run([RSCRIPT, str(script), str(PLUGINS), str(HELPERS), (tmp_path / "my work").as_posix()],
                       capture_output=True, text=True, timeout=900, encoding="utf-8", errors="replace")
    assert r.returncode == 0 and "ALL OK" in r.stdout, r.stdout[-3000:] + r.stderr[-3000:]
