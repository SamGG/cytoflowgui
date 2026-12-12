"""The 'Import analysis results' plugin of the plugins repository: its form and its script must agree.
The R test runs the whole chain, create, export, analysis made by hand, import, on tiny synthetic files."""
import importlib.util
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PLUGINS = ROOT / "cytoflowplugins" / "plugins"
PLUGIN = PLUGINS / "flowbunch_import_analysis"
HELPERS = Path(__file__).resolve().parents[1] / "cytoflowgui" / "rhelpers"
RSCRIPT = shutil.which("Rscript")
SENT = ["CD3", "CD4", "file_no", "cell_no", "batch_no"]
NEW = ["UMAP_1", "UMAP_2", "tSNE-X", "tSNE-Y", "FlowSOM", "Time2"]

pytestmark = pytest.mark.skipif(not PLUGIN.is_dir(), reason="the plugins repository is not next to this one")


def _load():
    spec = importlib.util.spec_from_file_location("fbimport_gui", PLUGIN / "gui.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _write_fcs(path: Path, channels: list[str]):
    from flowio import create_fcs
    with open(path, "wb") as fh:
        create_fcs(fh, [1.0] * (3 * len(channels)), channels)


def _files(tmp_path, analyzed=SENT + NEW):
    export = tmp_path / "export" / "data"
    (export / "fcs").mkdir(parents=True)
    (export / "demo-flowBunch.rds").write_bytes(b"")
    _write_fcs(export / "fcs" / "demo_all.fcs", SENT)
    _write_fcs(tmp_path / "analyzed.fcs", analyzed)
    return export, tmp_path / "analyzed.fcs"


@pytest.fixture
def tool():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from cytoflowgui.api import ToolContext
    from cytoflowgui.manifest import read_manifest
    QApplication.instance() or QApplication([])
    return _load().FlowBunchImportAnalysisTool(read_manifest(PLUGIN), ToolContext(lambda: None, None))


def _fill(tool, export, analyzed):
    tool.export_dir.edit.setText(str(export))
    tool.analyzed.edit.setText(str(analyzed))


def test_manifest_keeps_the_lineage_of_the_export_and_of_the_files():
    pytest.importorskip("PySide6")
    from cytoflowgui.manifest import read_manifest
    m = read_manifest(PLUGIN)
    assert m.error is None and not m.user
    assert [(i.param, i.folder, i.lineage) for i in m.inputs] == [
        ("export_dir", True, True), ("analyzed_file", False, True),
        ("labels_file", False, True), ("labels_dir", True, True)]
    assert "cytoElements>=0.2.0" in m.r_specs()


def test_roles_are_guessed_from_the_names():
    roles = _load().guess_roles(NEW + ["PC1", "PC2", "umap_x", "leiden_0.5", "CD3_1"])
    assert roles["UMAP_1"] == roles["UMAP_2"] == ("dr", "UMAP")
    assert roles["tSNE-X"] == roles["tSNE-Y"] == ("dr", "tSNE")
    assert roles["PC1"] == roles["PC2"] == ("dr", "PC")
    assert roles["FlowSOM"][0] == roles["leiden_0.5"][0] == "cluster"
    assert roles["Time2"][0] == roles["CD3_1"][0] == roles["umap_x"][0] == "ignore"     # an axis alone


def test_the_new_channels_are_listed_with_their_roles(tool, tmp_path):
    assert "once the export folder" in tool.channels_note.text()
    _fill(tool, *_files(tmp_path))
    assert (tool.file_no.currentText(), tool.cell_no.currentText()) == ("file_no", "cell_no")
    assert list(tool.roles()) == NEW
    assert tool.validate() is None
    p = tool.collect_parameters()
    assert p["dr"] == [{"name": "UMAP", "x": "UMAP_1", "y": "UMAP_2"}, {"name": "tSNE", "x": "tSNE-X", "y": "tSNE-Y"}]
    assert p["clusters"] == [{"name": "FlowSOM", "channel": "FlowSOM"}]


def test_renamed_key_channels(tool, tmp_path):
    names = [{"file_no": "FileNo"}.get(c, c) for c in SENT] + NEW
    _fill(tool, *_files(tmp_path, names))
    assert tool.file_no.currentText() == "" and "Choose the channels" in tool.channels_note.text()
    assert "Choose the channels" in tool.validate()
    tool.file_no.setCurrentText("FileNo")
    assert "FileNo" not in tool.roles() and tool.validate() is None


def test_form_checks_the_answers(tool, tmp_path):
    assert "export step" in tool.validate()
    export, analyzed = _files(tmp_path)
    tool.export_dir.edit.setText(str(export))
    assert "returned by the other software" in tool.validate()
    tool.analyzed.edit.setText(str(analyzed))
    tool.set_role("UMAP_2", "ignore", "UMAP")
    assert "exactly two channels" in tool.validate()
    tool.set_role("UMAP_2", "dr", "UMAP")
    tool.set_role("FlowSOM", "cluster", "UMAP")
    assert "exactly two channels" in tool.validate()
    tool.set_role("FlowSOM", "cluster", "")
    assert "Give a name" in tool.validate()
    tool.set_role("FlowSOM", "cluster", "som")
    tool.set_role("Time2", "cluster", "som")
    assert "Two clusterings" in tool.validate()
    tool.set_role("Time2", "ignore", "Time2")
    (tmp_path / "labels.csv").write_text("x", encoding="utf-8")
    tool.labels_file.edit.setText(str(tmp_path / "labels.csv"))
    tool.labels_dir.edit.setText(str(tmp_path))
    assert "not both" in tool.validate()
    tool.labels_dir.edit.setText("")
    assert tool.validate() is None
    for c in NEW:
        tool.set_role(c, "ignore", c)
    assert "at least one" in tool.validate()
    shutil.rmtree(export / "fcs")
    assert "No exported FCS file" in tool.validate()


def test_parameters_round_trip(tool, tmp_path):
    _fill(tool, *_files(tmp_path))
    tool.set_role("tSNE-X", "ignore", "tSNE-X")
    tool.set_role("tSNE-Y", "ignore", "tSNE-Y")
    tool.set_role("Time2", "cluster", "second")
    p = tool.collect_parameters()
    for c in NEW:
        tool.set_role(c, "ignore", c)
    assert tool.apply_parameters(p) == []
    assert tool.collect_parameters() == p
    p["clusters"].append({"name": "x", "channel": "gone"})
    assert tool.apply_parameters(p) == ["Channel not among the new channels: gone"]


def test_one_dimension_reduction_and_one_clustering_are_displayed(tool, tmp_path):
    assert not tool.show_dr.isEnabled() and not tool.show_cluster.isEnabled()
    _fill(tool, *_files(tmp_path))
    tool.set_role("Time2", "cluster", "second")
    texts = lambda combo: [combo.itemText(i) for i in range(combo.count())]  # noqa: E731
    assert texts(tool.show_dr) == ["UMAP", "tSNE"] and texts(tool.show_cluster) == ["FlowSOM", "second"]
    assert (tool.show_dr.currentText(), tool.show_cluster.currentText()) == ("UMAP", "FlowSOM")
    tool.show_dr.setCurrentText("tSNE")
    tool.show_cluster.setCurrentText("second")
    tool.set_role("Time2", "cluster", "renamed")                      # the choice stays when renamed
    p = tool.collect_parameters()
    assert (p["display_dr"], p["display_cluster"]) == ("tSNE", "renamed")
    tool.show_dr.setCurrentIndex(0)
    tool.show_cluster.setCurrentIndex(0)
    assert tool.apply_parameters(p) == []
    assert tool.collect_parameters() == p
    tool.set_role("Time2", "ignore", "Time2")
    assert tool.show_cluster.currentText() == "FlowSOM"


def test_the_heatmap_colours_come_from_the_workspace_options(tool, tmp_path):
    from cytoflowgui.api import ToolContext
    from cytoflowgui.services import wsoptions
    from cytoflowgui.services.workspace import Workspace
    _fill(tool, *_files(tmp_path))
    p = tool.collect_parameters()
    assert "mfi_color_scale" not in p and "mfi_color_scaling" not in p   # given to the run by the core
    assert "Viridis, 1-99%" in tool.heatmap_note.text()
    ws = Workspace.create(tmp_path / "ws")
    tool.ctx = ToolContext(lambda: ws, None)
    wsoptions.save(ws, {"mfi_color_scale": "RdBu", "mfi_color_scaling": "c_values"})
    tool.workspace_options_changed()
    assert "RdBu, c_values" in tool.heatmap_note.text() and "Workspace options" in tool.heatmap_note.text()
    ws.close()
    rmd = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    assert "read_workspace_options(cfg)" in rmd


def test_every_parameter_of_the_form_is_used_by_the_script(tool, tmp_path):
    _fill(tool, *_files(tmp_path))
    rmd = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    used = set(re.findall(r"cfg\$(\w+)", rmd))
    assert set(tool.collect_parameters()) <= used
    assert 'source(file.path(cfg$helpers_dir, "helpers.R"), local = TRUE)' in rmd
    assert 'child = file.path(cfg$helpers_dir, "footer.Rmd")' in rmd
    assert "write_exprs = TRUE" in rmd


# ---- R
def _probe_r():
    """(is the R stack there, its library folders). Read before the isolation of the tests, which moves
    LOCALAPPDATA, where the user library of R lives."""
    if not RSCRIPT:
        return False, ""
    expr = ("cat(all(sapply(c('DT','ggplot2','ggrepel','pheatmap','rmarkdown'),requireNamespace,quietly=TRUE)) && "
            "'fb_import_analysis' %in% getNamespaceExports('cytoElements'), "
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
dir.create(file.path(root, "fcs"), recursive = TRUE)
dir.create(file.path(root, "src"))
set.seed(2)
for (k in 1:3) {
  m <- cbind(`FSC-A` = runif(900, 0, 1e5), CD3 = rnorm(900, 2000, 500), CD4 = rnorm(900, 4000, 800))
  flowCore::write.FCS(flowCore::flowFrame(m), file.path(root, "fcs", sprintf("s%d.fcs", k)))
}
fb <- suppressMessages(fb_initiate("demo", file.path(root, "src"), file.path(root, "fcs"), cytometer = "flow"))
fb@pheno$batch <- c("b1", "b1", "b2")
fb@pheno$condition <- c("ctrl", "trt", "trt")
fb@pheno$n_draw <- 200L
fb@options$do_compensate <- FALSE
invisible(suppressMessages(fb_write(fb)))

run <- function(plugin, name, params) {
  step <- file.path(root, name)
  dir.create(step)
  cfg <- c(params, list(data_dir = file.path(step, "data"), reports_dir = file.path(step, "reports"),
                        step_dir = step, helpers_dir = helpers, step_id = "AAAAAAA", label = name, comment = "",
                        input_steps = list(export_dir = "BBBBBBB")))
  pf <- file.path(step, "run_parameters.json")
  jsonlite::write_json(cfg, pf, auto_unbox = TRUE, null = "null")
  err <- tryCatch({
    rmarkdown::render(file.path(plugins, plugin, "script.Rmd"), params = list(params_file = pf), output_dir = step,
                      output_file = "report.html", knit_root_dir = step, envir = new.env(), quiet = TRUE)
    NULL
  }, error = function(e) conditionMessage(e))
  html <- if (is.null(err)) paste(readLines(file.path(step, "report.html"), warn = FALSE), collapse = "\n") else ""
  list(step = step, error = err, html = html)
}

exp <- run("flowbunch_export_fcs", "export",
           list(flowbunch_dir = file.path(root, "src"), counts_col = "n_draw", by = "all", batch_col = "batch",
                cond_col = "condition", annotate = c("condition", "batch"), seed = 1L, transform = FALSE,
                exclude_empty = FALSE))
check(is.null(exp$error), paste("export:", exp$error))
export_dir <- file.path(exp$step, "data")
sent <- flowCore::exprs(flowCore::read.FCS(list.files(file.path(export_dir, "fcs"), full.names = TRUE),
                                           transformation = FALSE, truncate_max_range = FALSE))

# ---- the "analysis": shuffled, 100 cells removed, a UMAP and a clustering added
analyze <- function(keep) {
  m <- cbind(sent, UMAP_1 = sent[, "CD3"] / 1000, UMAP_2 = sent[, "CD4"] / 1000,
             PC1 = sent[, "CD3"], PC2 = sent[, "CD4"],
             leiden = ifelse(sent[, "CD3"] > 2000, 2, 1), som = ifelse(sent[, "CD4"] > 4000, 2, 1))
  m <- m[sample(nrow(m))[seq_len(keep)], ]
  path <- file.path(root, sprintf("analyzed%d.fcs", keep))
  flowCore::write.FCS(flowCore::flowFrame(m), path)
  path
}
writeLines(c("fcs_colname,level,label", "leiden,1,Low cells", "leiden,2,High cells"), file.path(root, "labels.csv"))
params <- function(file, labels = "") list(
  export_dir = export_dir, analyzed_file = file, labels_file = labels, labels_dir = "",
  file_no_channel = "file_no", cell_no_channel = "cell_no",
  dr = list(list(name = "PCA", x = "PC1", y = "PC2"), list(name = "UMAP", x = "UMAP_1", y = "UMAP_2")),
  clusters = list(list(name = "SOM", channel = "som"), list(name = "Leiden", channel = "leiden")),
  display_dr = "UMAP", display_cluster = "Leiden")

out <- run("flowbunch_import_analysis", "import", params(analyze(500), file.path(root, "labels.csv")))
check(is.null(out$error), paste("import:", out$error))
back <- suppressMessages(fb_open(project_dir = file.path(out$step, "data"), from = "rdata", check_fcs = FALSE))
check(nrow(back@exprs) == 500, "the cells are saved")
check(all(c("UMAP_1", "UMAP_2", "leiden", "file_no", "cell_no") %in% colnames(back@exprs)), "columns")
# the code of the condition reads back (rebuilt from file_no when it was not stored)
check("condition_no" %in% colnames(back@exprs), "pheno codes read back")
check(file.exists(file.path(out$step, "data", "demo-cells", "key.npy")), "the cells in blocks")
check(!anyDuplicated(colnames(back@exprs)), "no column twice")
check(all(abs(back@exprs$UMAP_1 - back@exprs$CD3 / 1000) < 1e-5), "each cell has its coordinates")
check(identical(fb_analysis(back)$type, rep(c("dr", "cluster"), c(4, 2))), "the description of the analysis")
check(identical(fb_analysis_info(back)$step_id, rep("AAAAAAA", 4)), "each analysis names its step")
check(all(fb_analysis_info(back)$source == "import"), "the source of the analysis")
check(all(c("Low cells", "High cells") %in% back@label$label), "the labels")
check(all(file.exists(back@pheno$file_name)), "the original files are found")
counts <- read.csv(file.path(out$step, "reports", "matched_cells.csv"))
check(sum(counts$unmatched) == 100 && sum(counts$matched) == 500, "unmatched cells counted")
cc <- read.csv(file.path(out$step, "reports", "cluster_counts.csv"))
check(sum(cc$cells[cc$clustering == "Leiden"]) == 500 && sum(cc$cells) == 1000 && all(c("condition", "batch", "label") %in% names(cc)), "cluster counts")
check(file.exists(file.path(out$step, "reports", "astrolabe", "leiden.csv")), "astrolabe")
figures <- sort(list.files(file.path(out$step, "reports", "figures")))
check(identical(figures, sort(c("UMAP_Leiden.png", "Leiden_mfi.png", "SOM_mfi.png"))), "one plot and the heatmaps")
check(length(gregexpr("<img [^>]*data:image/png", out$html)[[1]]) == 3, "the figures are in the report")
mfi <- read.csv(file.path(out$step, "reports", "mfi_Leiden.csv"), check.names = FALSE)
check(identical(names(mfi), c("cluster", "label", "CD3", "CD4")), "the markers of the MFI, without FSC-A")
check(abs(mfi$CD3[2] - median(back@exprs$CD3[back@exprs$leiden == 2])) < 1e-6, "the median")
check(grepl("100 unmatched cell", out$html), "the unmatched cells in the verdict")
check(grepl("High cells", out$html), "labels in the report")

# ---- every cell, no label; the dictionary written is read back as labels
out <- run("flowbunch_import_analysis", "all", params(analyze(600)))
check(is.null(out$error), paste("import all:", out$error))
check(grepl("All the 600 exported cells", out$html), "all matched")
again <- run("flowbunch_import_analysis", "again",
             params(analyze(600), file.path(out$step, "reports", "dictionary.csv")))
check(is.null(again$error), paste("dictionary as labels:", again$error))

# ---- two annotations of a clustering
writeLines(c("pheno_col,fcs_colname,level,label", "celltype,leiden,1,Low cells", "celltype,leiden,2,High cells",
             "lineage,leiden,1,myeloid", "lineage,leiden,2,lymphoid"), file.path(root, "two.csv"))
two <- run("flowbunch_import_analysis", "two", params(analyze(600), file.path(root, "two.csv")))
check(is.null(two$error), paste("two annotations:", two$error))
mfi <- read.csv(file.path(two$step, "reports", "mfi_Leiden.csv"))
check(identical(mfi$lineage, c("myeloid", "lymphoid")), "annotations in the MFI table")
cc <- read.csv(file.path(two$step, "reports", "cluster_counts.csv"))
check(all(c("celltype", "lineage", "label") %in% names(cc)) && sum(cc$cells) == 1200, "annotations in the counts")
check(file.exists(file.path(two$step, "reports", "astrolabe", "lineage", "leiden.csv")), "astrolabe of the annotation")

# ---- colours from c_min and c_max of the panel of the export, one limit missing
efb <- suppressMessages(fb_open(project_dir = export_dir, from = "rdata", check_fcs = FALSE))
efb <- fb_tr_set_table(efb, data.frame(channel = c("CD3", "CD4"), method = "asinh", params = 150,
                                       c_min = c(1, NA), c_max = c(4, 5)))
invisible(suppressMessages(fb_write(efb)))
# the colours, from the copy of the options of the workspace given to the run
opts_file <- file.path(root, "workspace_options.json")
jsonlite::write_json(list(schema = 1, mfi_color_scale = "Blues 3", mfi_color_scaling = "c_values"), opts_file,
                     auto_unbox = TRUE)
colours <- run("flowbunch_import_analysis", "colours",
               c(params(analyze(600)), list(workspace_options = opts_file)))
check(is.null(colours$error), paste("c_values:", colours$error))
lim <- read.csv(file.path(colours$step, "reports", "mfi_color_limits.csv"))
check(identical(lim$from, c("c_min", "quantile")) && identical(lim$to, c("c_max", "c_max")), "where the limits are from")
check(lim$first_color[1] == 1 && all(lim$last_color == c(4, 5)), "the limits of the panel")
q <- asinh(unname(quantile(sent[, "CD4"], 0.01)) / 150)
check(abs(lim$first_color[2] - q) < 1e-4, "the missing limit is the transformed quantile")
check(grepl("No c_min in the panel for CD4", colours$html), "the missing limit is told")
check(grepl("Blues 3, c_values", colours$html), "the colours in the summary")

# ---- a folder that is not that of the export of these cells
m <- sent; m[1, "cell_no"] <- 5e6
m <- cbind(m, UMAP_1 = 0, UMAP_2 = 0, PC1 = 0, PC2 = 0, leiden = 1, som = 1)
flowCore::write.FCS(flowCore::flowFrame(m), file.path(root, "wrong.fcs"))
out <- run("flowbunch_import_analysis", "wrong", params(file.path(root, "wrong.fcs")))
check(!is.null(out$error) && grepl("were not exported", out$error), "an unknown cell stops the step")
cat("ALL OK\n")
'''


@pytest.mark.skipif(not R_OK, reason="R with the current cytoElements is not installed")
def test_export_analysis_and_import(tmp_path, monkeypatch):
    if R_LIBS:
        monkeypatch.setenv("R_LIBS", R_LIBS)
    script = tmp_path / "chain.R"
    script.write_text(CHAIN, encoding="utf-8")
    r = subprocess.run([RSCRIPT, str(script), str(PLUGINS), str(HELPERS), (tmp_path / "my work").as_posix()],
                       capture_output=True, text=True, timeout=900, encoding="utf-8", errors="replace")
    assert r.returncode == 0 and "ALL OK" in r.stdout, r.stdout[-3000:] + r.stderr[-3000:]
