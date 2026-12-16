"""Plugin flowbunch_cluster_som: the form (k parsing, fields, parameters) and, with R, the render on a flowBunch made
by cytoElements::fb_from_csv from synthetic cells."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
from PySide6.QtWidgets import QApplication

from cytoflowgui.api import ToolContext
from cytoflowgui.manifest import read_manifest

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "cytoflowplugins" / "plugins" / "flowbunch_cluster_som"
HELPERS = ROOT / "cytoflowgui" / "cytoflowgui" / "rhelpers"
_LOCALAPPDATA = os.environ.get("LOCALAPPDATA")   # R finds its user library through the real one


def _gui():
    spec = importlib.util.spec_from_file_location("cytoflow_plugin_flowbunch_cluster_som", PLUGIN / "gui.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


gui = _gui()


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app
    for w in QApplication.topLevelWidgets():
        w.close()
        w.deleteLater()
    app.processEvents()


@pytest.fixture
def tool(qapp):
    t = gui.FlowBunchClusterSomTool(read_manifest(PLUGIN), ToolContext(lambda: None, None))
    yield t
    t.deleteLater()


def write_flowbunch(folder: Path, with_cells=True) -> Path:
    """The json of a flowBunch (the form reads only the json)."""
    folder.mkdir(parents=True, exist_ok=True)
    panel = {"type": "data.frame", "class": "data.frame", "nrow": 3, "columns": [
        {"name": "fcs_colname", "type": "character", "values": ["FSC-A", "Comp-BV421-A", "Comp-PE-A"]},
        {"name": "antigen", "type": "character", "values": ["FSC-A", "CD3", "CD19"]}]}
    doc = {"format": "cytoElements flowBunch", "version": 2, "name": "fj", "slots": {"panel": panel},
           "cells": {"n": 50, "columns": ["file_no", "cell_no", "Comp-BV421-A", "Comp-PE-A"], "blocks": []}
           if with_cells else None}
    (folder / "fj-meta.json").write_text(json.dumps(doc), encoding="utf-8")
    return folder


def test_manifest():
    m = read_manifest(PLUGIN)
    assert m.error is None and m.category == "Analysis" and m.name == "Cluster cells (SOM)"
    assert [i.param for i in m.inputs] == ["flowbunch_dir"] and m.inputs[0].kind == "flowbunch"
    assert m.requires_bioc == ["FlowSOM", "ConsensusClusterPlus"] and "igraph" in m.requires_r


def test_k_values_are_parsed():
    assert gui.parse_k("8, 12;20") == ([8, 12, 20], None)
    assert gui.parse_k("") [1].startswith("Give at least one k")
    assert "whole number" in gui.parse_k("8, 1.5")[1]
    assert "2 or more" in gui.parse_k("1")[1]
    assert "At most 5" in gui.parse_k("2 3 4 5 6 7")[1]
    assert "twice" in gui.parse_k("4, 4")[1]
    assert "more than the 16 nodes" in gui.parse_k("12, 20", nodes=16)[1]


def test_the_form_and_its_checks(tool, tmp_path):
    assert tool.xdim.value() == 10 and tool.rlen.value() == 10 and tool.consensus_k.text() == "8, 12, 20"
    assert tool.cc_reps.value() == 100 and tool.cc_pitem.value() == pytest.approx(0.9)
    tool.flowbunch_dir.edit.setText(str(write_flowbunch(tmp_path / "fb")))
    assert "50 sampled cells in fj" in tool.folder_note.text()
    assert tool.validate() is None
    tool.xdim.setValue(3)
    tool.ydim.setValue(3)
    assert "more than the 9 nodes" in tool.validate()
    tool.consensus.setChecked(False)
    assert not tool.consensus_k.isEnabled()
    assert "below the number of nodes" in tool.validate()           # elbow up to 20 > 9 nodes
    tool.elbow.setChecked(False)
    assert tool.validate() is None and not tool.elbow_max.isEnabled()
    tool.flowbunch_dir.edit.setText(str(write_flowbunch(tmp_path / "none", with_cells=False)))
    assert "holds no cells" in tool.validate()


def test_parameters_round_trip(tool, tmp_path):
    folder = write_flowbunch(tmp_path / "fb")
    tool.flowbunch_dir.edit.setText(str(folder))
    tool.markers.set_selected(["Comp-BV421-A", "Comp-PE-A"])
    tool.xdim.setValue(6)
    tool.ydim.setValue(5)
    tool.rlen.setValue(20)
    tool.distance.setCurrentIndex(tool.distance.findData("cosine"))
    tool.consensus_k.setText("4 6")
    tool.cc_distance.setCurrentIndex(tool.cc_distance.findData("largest5_l1"))
    tool.cc_pitem.setValue(0.8)
    tool.elbow_max.setValue(12)
    p = tool.collect_parameters()
    assert p == {"flowbunch_dir": str(folder.resolve()), "markers": ["Comp-BV421-A", "Comp-PE-A"], "xdim": 6,
                 "ydim": 5, "rlen": 20, "distance": "cosine", "seed": 42, "consensus": True, "consensus_k": [4, 6],
                 "cc_reps": 100, "cc_pitem": 0.8, "cc_distance": "largest5_l1", "elbow": True, "elbow_max": 12}
    other = gui.FlowBunchClusterSomTool(read_manifest(PLUGIN), ToolContext(lambda: None, None))
    assert other.apply_parameters(dict(p, markers=["Comp-PE-A", "Gone"])) == ["Markers not found: Gone"]
    assert other.collect_parameters() == dict(p, markers=["Comp-PE-A"])
    other.deleteLater()


def test_every_parameter_is_read_by_the_script(tool, tmp_path):
    tool.flowbunch_dir.edit.setText(str(write_flowbunch(tmp_path / "fb")))
    script = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    for key in tool.collect_parameters():
        assert f"cfg${key}" in script, key


# ---------------------------------------------------------------- render (R)
R_SCRIPT = r'''
args <- commandArgs(TRUE)
root <- args[1]; plugin <- args[2]; helpers <- args[3]
suppressPackageStartupMessages(library(cytoElements))
check <- function(ok, what) if (!isTRUE(ok)) stop("FAILED: ", what, call. = FALSE)
set.seed(3)
n <- 600
g <- rep(1:3, length.out = n)
tab <- data.frame(
  SampleID = rep(1:2, each = n / 2), `FSC-A` = round(runif(n, 1e4, 2e5)),
  CD3 = rnorm(n, 6 * g, 0.5), CD4 = rnorm(n, -6 * g, 0.5), CD8 = rnorm(n, 6 * (g == 2), 0.5),
  UMAP_1 = rnorm(n) + g, UMAP_2 = rnorm(n), check.names = FALSE
)
csv <- file.path(root, "cells.csv")
utils::write.csv(tab, csv, row.names = FALSE)
fb_dir <- file.path(root, "fb")
dir.create(fb_dir)
res <- fb_from_csv(csv, "fj", fb_dir,
                   markers = data.frame(column = c("FSC-A", "CD3", "CD4", "CD8"),
                                        antigen = c("FSC-A", "CD3", "CD4", "CD8")),
                   keys = c(file_no = "SampleID"), dr = list(UMAP = c("UMAP_1", "UMAP_2")),
                   transformed = TRUE, verbose = 0)
fb_write(res$fb, write_exprs = TRUE)

step <- file.path(root, "som")
dir.create(step)
cfg <- list(flowbunch_dir = fb_dir, markers = c("CD3", "CD4", "CD8"), xdim = 4, ydim = 4, rlen = 10,
            distance = "euclidean", seed = 42, consensus = TRUE, consensus_k = c(3, 5), cc_reps = 50,
            cc_pitem = 0.9, cc_distance = "largest5_l1", elbow = TRUE, elbow_max = 8,
            data_dir = file.path(step, "data"), reports_dir = file.path(step, "reports"), step_dir = step,
            helpers_dir = helpers, step_id = "ZZZZZZZ", label = "som", comment = "", input_steps = list())
pf <- file.path(step, "run_parameters.json")
jsonlite::write_json(cfg, pf, auto_unbox = TRUE, null = "null")
rmarkdown::render(file.path(plugin, "script.Rmd"), params = list(params_file = pf), output_dir = step,
                  output_file = "report.html", knit_root_dir = step, envir = new.env(), quiet = TRUE)
fb <- suppressMessages(fb_open("fj", file.path(step, "data"), from = "rdata", check_fcs = FALSE))
a <- fb_analysis(fb)
names <- unique(a$name[a$type == "cluster"])
check(identical(names[1:3], c("SOM 4x4", "SOM 4x4 consensus k3", "SOM 4x4 consensus k5")),
      paste(names, collapse = ", "))
check(grepl("^SOM 4x4 elbow k[0-9]+$", names[4]), "the elbow clustering")
k3 <- fb@exprs[[a$fcs_colname[a$name == "SOM 4x4 consensus k3"]]]
check(all(rowSums(table(k3, g) > 0) == 1), "the three groups")
check(identical(fb_analysis_info(fb, "SOM 4x4")$step_id, "ZZZZZZZ"), "the step of the SOM")
check(file.exists(fb_analysis_file(fb, "SOM 4x4", "model")), "the codes of the nodes")
figs <- list.files(file.path(step, "reports", "figures"))
check(all(c("som_tree.png", "consensus_cdf.png", "SOM 4x4_mfi.png") %in% figs), paste(figs, collapse = ", "))
check(file.exists(file.path(step, "reports", "consensus_area.csv")), "the consensus areas")
cat("ALL OK\n")
'''


@pytest.mark.skipif(not shutil.which("Rscript"), reason="Rscript not on PATH")
def test_render_on_a_flowbunch_with_cells(tmp_path, monkeypatch):
    if _LOCALAPPDATA:
        monkeypatch.setenv("LOCALAPPDATA", _LOCALAPPDATA)
    script = tmp_path / "chain.R"
    script.write_text(R_SCRIPT, encoding="utf-8")
    r = subprocess.run(["Rscript", str(script), tmp_path.as_posix(), PLUGIN.as_posix(), HELPERS.as_posix()],
                       capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
    assert r.returncode == 0 and "ALL OK" in r.stdout, r.stdout[-3000:] + r.stderr[-3000:]
