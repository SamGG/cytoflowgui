"""Plugin flowbunch_export_csv: the form (columns offered by a flowBunch, name of the file, parameters) and, with R,
the render on a flowBunch made by cytoElements::fb_from_csv from synthetic cells."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from cytoflowgui.api import ToolContext
from cytoflowgui.manifest import read_manifest

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "cytoflowplugins" / "plugins" / "flowbunch_export_csv"
HELPERS = ROOT / "cytoflowgui" / "cytoflowgui" / "rhelpers"
_LOCALAPPDATA = os.environ.get("LOCALAPPDATA")   # R finds its user library through the real one


def _gui():
    spec = importlib.util.spec_from_file_location("cytoflow_plugin_flowbunch_export_csv", PLUGIN / "gui.py")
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
    t = gui.FlowBunchExportCsvTool(read_manifest(PLUGIN), ToolContext(lambda: None, None))
    yield t
    t.deleteLater()


def _vec(rtype, values):
    return {"type": rtype, "values": values}


def _frame(**columns):
    cols = [{"name": k, **_vec(t, v)} for k, (t, v) in columns.items()]
    return {"type": "data.frame", "class": "data.frame", "nrow": len(next(iter(columns.values()))[1]),
            "columns": cols}


def write_flowbunch(folder: Path, name="fj", with_cells=True, transformed=False, step="BCDEFGH") -> Path:
    """The json of a flowBunch (no cell block: the form reads only the json)."""
    folder.mkdir(parents=True, exist_ok=True)
    columns = ["file_no", "cell_no", "FSC-A", "Comp-BV421-A", "UMAP_1", "UMAP_2", "som", "leiden"]
    doc = {
        "format": "cytoElements flowBunch", "version": 2, "name": name,
        "slots": {
            "pheno": _frame(file_no=("integer", [1, 2]), file_name=("character", ["a", "b"]),
                            sample_id=("character", ["donor A", "donor B"]), TOT=("integer", [5, 5]),
                            batch=("character", ["b1", "b1"]), condition=("character", ["c", "t"])),
            "panel": _frame(fcs_colname=("character", ["FSC-A", "Comp-BV421-A", "Comp-PE-A"]),
                            antigen=("character", ["FSC-A", "CD3", "CD19"])),
            "analysis": _frame(fcs_colname=("character", ["UMAP_2", "UMAP_1", "som", "leiden"]),
                               name=("character", ["UMAP", "UMAP", "SOM", "Leiden res 1"]),
                               type=("character", ["dr", "dr", "cluster", "cluster"]),
                               axis=("integer", [2, 1, None, None])),
            "analysis_info": _frame(name=("character", ["UMAP", "SOM", "Leiden res 1"]),
                                    step_id=("character", [step, step, None])),
            "label": _frame(pheno_col=("character", ["major", "major", "fine", "sample_id"]),
                            fcs_colname=("character", ["som", "som", "som", "file_no"]),
                            level=("integer", [1, 2, 1, 1]), label=("character", ["T", "B", "CD4", "donor A"])),
            "options": {"type": "list", "names": ["transformed"], "values": [_vec("logical", [transformed])]},
        },
        "cells": {"folder": f"{name}-cells", "n": 10, "columns": columns, "blocks": []} if with_cells else None,
    }
    (folder / f"{name}-meta.json").write_text(json.dumps(doc), encoding="utf-8")
    return folder


def ticked(t):
    return {k: v for k, v in t.selection().items() if v}


def test_manifest():
    m = read_manifest(PLUGIN)
    assert m.error is None and m.category == "Misc." and m.name == "Export cells as CSV"
    assert [i.param for i in m.inputs] == ["flowbunch_dir"] and m.inputs[0].kind == "flowbunch"
    assert "cytoElements" in m.requires_r and "data.table" in m.requires_r


def test_safe_name_is_that_of_the_r_helpers():
    assert gui.safe_name("Leiden res 1") == "Leiden res 1"
    assert gui.safe_name(" a/b:c* ") == "a_b_c_"
    assert gui.safe_name("x__y.z-w") == "x__y.z-w"


def test_describe_reads_what_the_form_offers(tmp_path):
    info = gui.describe(write_flowbunch(tmp_path / "fb"), "fj")
    assert info["n"] == 10 and info["has_cells"] and not info["transformed"]
    assert info["keys"] == ["file_no", "cell_no"]
    assert info["channels"] == [("FSC-A", "FSC-A"), ("Comp-BV421-A", "CD3")]        # PE not in the cells
    assert [(a["name"], a["type"], a["channels"], a["step_id"]) for a in info["analyses"]] == [
        ("UMAP", "dr", ["UMAP_1", "UMAP_2"], "BCDEFGH"), ("SOM", "cluster", ["som"], "BCDEFGH"),
        ("Leiden res 1", "cluster", ["leiden"], "")]
    assert info["labels"] == [("SOM", "major"), ("SOM", "fine")]


def test_the_tree_lists_the_columns_ticked_by_default(tool, tmp_path):
    tool.flowbunch_dir.edit.setText(str(write_flowbunch(tmp_path / "fb")))
    assert "10 sampled cells in fj, not transformed" in tool.folder_note.text()
    assert ticked(tool) == {
        "keys": ["file_no", "cell_no"], "pheno": ["sample_id", "batch", "condition"],
        "channels": ["FSC-A", "Comp-BV421-A"], "analyses": ["UMAP", "SOM", "Leiden res 1"],
        "labels": [("SOM", "major"), ("SOM", "fine")]}
    assert tool.transform.isEnabled()
    assert tool.file_note.text() == "reports/fj_cells.csv"
    tool._check_all(False)
    assert ticked(tool) == {} and "no column ticked" in tool.file_note.text()
    assert tool.validate() == "Tick at least one column."
    tool._check_all(True)
    assert "TOT" in tool.selection()["pheno"] and "file_no" not in tool.selection()["pheno"]  # a key only
    assert tool.validate() is None


def test_one_analysis_alone_names_the_file(tool, tmp_path):
    tool.flowbunch_dir.edit.setText(str(write_flowbunch(tmp_path / "fb")))
    tool.set_selection({"keys": ["file_no", "cell_no"], "analyses": ["SOM"]})
    assert tool.file_note.text() == "reports/SOM_BCDEFGH.csv"
    tool.set_selection({"labels": [{"name": "SOM", "annotation": "fine"}]})             # its labels alone
    assert tool.file_note.text() == "reports/SOM_BCDEFGH.csv"
    tool.set_selection({"analyses": ["UMAP"]})                                          # both axes
    assert tool.file_note.text() == "reports/UMAP_BCDEFGH.csv"
    tool.set_selection({"analyses": ["Leiden res 1"]})                                  # step not known
    assert tool.file_note.text() == "reports/Leiden res 1_<this step>.csv"
    tool.set_selection({"analyses": ["SOM", "UMAP"]})
    assert tool.file_note.text() == "reports/fj_cells.csv"
    tool.set_selection({"analyses": ["SOM"], "channels": ["FSC-A"]})
    assert tool.file_note.text() == "reports/fj_cells.csv"


def test_without_cells_or_transformed(tool, tmp_path):
    tool.flowbunch_dir.edit.setText(str(write_flowbunch(tmp_path / "none", with_cells=False)))
    assert "holds no cells" in tool.folder_note.text() and tool.tree.topLevelItemCount() == 0
    assert "holds no cells" in tool.validate()
    tool.flowbunch_dir.edit.setText(str(write_flowbunch(tmp_path / "tr", transformed=True)))
    assert "transformed." in tool.folder_note.text() and not tool.transform.isEnabled()
    tool.flowbunch_dir.edit.setText(str(tmp_path / "missing"))
    assert tool.validate() == "Select the folder of a flowBunch."


def test_parameters_round_trip(tool, tmp_path, qapp):
    folder = write_flowbunch(tmp_path / "fb")
    tool.flowbunch_dir.edit.setText(str(folder))
    tool.set_selection({"keys": ["cell_no"], "channels": ["Comp-BV421-A"], "analyses": ["UMAP"],
                        "labels": [{"name": "SOM", "annotation": "major"}]})
    tool.transform.setChecked(True)
    tool.header_group.button(2).setChecked(True)
    p = tool.collect_parameters()
    assert p == {"flowbunch_dir": str(folder.resolve()), "keys": ["cell_no"], "pheno": [],
                 "channels": ["Comp-BV421-A"], "analyses": ["UMAP"],
                 "labels": [{"name": "SOM", "annotation": "major"}], "transform": True, "header": "both"}
    other = gui.FlowBunchExportCsvTool(read_manifest(PLUGIN), ToolContext(lambda: None, None))
    assert other.apply_parameters(dict(p, channels=["Comp-BV421-A", "Gone"])) == [
        "Columns not in this flowBunch: Gone"]
    assert other.collect_parameters() == p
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
n <- 40
tab <- data.frame(
  SampleID = rep(1:2, each = n / 2), `FSC-A` = round(runif(n, 1e4, 2e5)),
  `Comp-BV421-A :: CD3` = rnorm(n, 300, 100) + 0.123, UMAP_1 = rnorm(n), UMAP_2 = rnorm(n),
  som = rep(1:2, length.out = n), check.names = FALSE
)
csv <- file.path(root, "cells.csv")
utils::write.csv(tab, csv, row.names = FALSE)
labels <- data.frame(pheno_col = c("major", "major", "sample_id", "sample_id"),
                     fcs_colname = c("som", "som", "file_no", "file_no"), level = c(1, 2, 1, 2),
                     label = c("T", "B", "donor A", "donor B"))
fb_dir <- file.path(root, "fb")
dir.create(fb_dir)
res <- fb_from_csv(csv, "fj", fb_dir,
                   markers = data.frame(column = c("FSC-A", "Comp-BV421-A :: CD3"),
                                        fcs_colname = c("FSC-A", "Comp-BV421-A"), antigen = c("FSC-A", "CD3")),
                   keys = c(file_no = "SampleID"), dr = list(UMAP = c("UMAP_1", "UMAP_2")),
                   clusters = c(SOM = "som"), labels = labels, transformed = FALSE, step_id = "BCDEFGH",
                   verbose = 0)
fb_write(res$fb, write_exprs = TRUE)

run <- function(name, params) {
  step <- file.path(root, name)
  dir.create(step)
  cfg <- c(params, list(flowbunch_dir = fb_dir, data_dir = file.path(step, "data"),
                        reports_dir = file.path(step, "reports"), step_dir = step, helpers_dir = helpers,
                        step_id = "ZZZZZZZ", label = name, comment = "", input_steps = list()))
  pf <- file.path(step, "run_parameters.json")
  jsonlite::write_json(cfg, pf, auto_unbox = TRUE, null = "null")
  rmarkdown::render(file.path(plugin, "script.Rmd"), params = list(params_file = pf), output_dir = step,
                    output_file = "report.html", knit_root_dir = step, envir = new.env(), quiet = TRUE)
  list.files(file.path(step, "reports"), pattern = "\\.csv$", full.names = TRUE)
}

# everything, FlowJo names
out <- run("all", list(keys = c("file_no", "cell_no"), pheno = c("sample_id"),
                       channels = c("FSC-A", "Comp-BV421-A"), analyses = c("UMAP", "SOM"),
                       labels = list(list(name = "SOM", annotation = "major")), transform = FALSE,
                       header = "both"))
check(identical(basename(out), "fj_cells.csv"), paste("the name of the file:", basename(out)))
t <- data.table::fread(out, data.table = FALSE, check.names = FALSE)
check(identical(colnames(t), c("file_no", "cell_no", "sample_id", "FSC-A", "Comp-BV421-A :: CD3", "UMAP_1",
                               "UMAP_2", "som", "SOM_major")), paste(colnames(t), collapse = ","))
check(nrow(t) == n, "the cells")
check(identical(t$sample_id, rep(c("donor A", "donor B"), each = n / 2)), "the pheno column")
check(identical(t$SOM_major, c("T", "B")[tab$som]), "the labels")
check(all(abs(t[["Comp-BV421-A :: CD3"]] - tab[["Comp-BV421-A :: CD3"]]) < 1e-3), "the values")
check(max(nchar(sub("^-?[0-9]*\\.?", "", format(t[["Comp-BV421-A :: CD3"]], digits = 15)))) <= 15, "digits")
# one clustering alone: named by the step that made it
out <- run("som", list(keys = c("file_no", "cell_no"), pheno = list(), channels = list(), analyses = "SOM",
                       labels = list(), transform = FALSE, header = "channel"))
check(identical(basename(out), "SOM_BCDEFGH.csv"), paste("the name of the clustering file:", basename(out)))
check(identical(colnames(data.table::fread(out, nrows = 0)), c("file_no", "cell_no", "som")), "its columns")
# transformed with the panel
out <- run("tr", list(keys = list(), pheno = list(), channels = "Comp-BV421-A", analyses = list(),
                      labels = list(), transform = TRUE, header = "antigen"))
v <- data.table::fread(out, data.table = FALSE)$CD3
check(all(abs(v - asinh(tab[["Comp-BV421-A :: CD3"]] / 500)) < 1e-5), "asinh of the panel")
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
    # the form reads the json written by cytoElements
    info = gui.describe(tmp_path / "fb", "fj")
    assert info["n"] == 40 and info["keys"] == ["file_no", "cell_no"]
    assert [(a["name"], a["channels"], a["step_id"]) for a in info["analyses"]] == [
        ("UMAP", ["UMAP_1", "UMAP_2"], "BCDEFGH"), ("SOM", ["som"], "BCDEFGH")]
    assert info["labels"] == [("SOM", "major")]
