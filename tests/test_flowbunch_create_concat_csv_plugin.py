"""The 'Create flowBunch from a concatenated CSV file' plugin of the plugins repository: its form and its script
must agree. The R test renders the script on a tiny synthetic CSV file."""
import importlib.util
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PLUGINS = ROOT / "cytoflowplugins" / "plugins"
PLUGIN = PLUGINS / "flowbunch_create_concat_csv"
HELPERS = Path(__file__).resolve().parents[1] / "cytoflowgui" / "rhelpers"
RSCRIPT = shutil.which("Rscript")
HEADER = ["SampleID", "EventNumber", "Batch", "Condition", "FSC-A", "SSC-A", "Comp-BV421-A :: CD3",
          "CD19 :: Comp-PE-A", "Time", "UMAP_1", "UMAP_2", "FlowSOM"]

pytestmark = pytest.mark.skipif(not PLUGIN.is_dir(), reason="the plugins repository is not next to this one")


def _load():
    spec = importlib.util.spec_from_file_location("fbcsv_gui", PLUGIN / "gui.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _csv(tmp_path, header=HEADER, sep=",", bom=True, name="concat_export.csv") -> Path:
    """A CSV file with a header and one row of numbers (the form reads only the header)."""
    path = tmp_path / name
    text = sep.join(f'"{h}"' for h in header) + "\n" + sep.join("1" for _ in header) + "\n"
    path.write_text(("﻿" if bom else "") + text, encoding="utf-8")
    return path


@pytest.fixture
def tool():
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication
    from cytoflowgui.api import ToolContext
    from cytoflowgui.manifest import read_manifest
    QApplication.instance() or QApplication([])
    return _load().FlowBunchCreateConcatCsvTool(read_manifest(PLUGIN), ToolContext(lambda: None, None))


def test_manifest():
    pytest.importorskip("PySide6")
    from cytoflowgui.manifest import read_manifest
    m = read_manifest(PLUGIN)
    assert m.error is None and not m.user
    assert m.category == "Misc." and m.order == 11
    assert [(i.param, i.kind, i.folder, i.lineage) for i in m.inputs] == [
        ("scale_file", "table", False, True), ("channel_file", "table", False, True),
        ("labels_file", "table", False, True)]
    assert "cytoElements>=0.2.1" in m.r_specs()


def test_header_is_read_with_its_separator(tmp_path):
    mod = _load()
    assert mod.read_header(_csv(tmp_path)) == HEADER
    assert mod.read_header(_csv(tmp_path, sep=";", bom=False)) == HEADER
    assert mod.read_header(_csv(tmp_path, sep="\t")) == HEADER
    (tmp_path / "empty.csv").write_text("", encoding="utf-8")
    assert mod.read_header(tmp_path / "empty.csv") == []


def test_flowjo_names_give_the_channel_and_the_antigen():
    split = _load().split_column
    assert split("Comp-BV421-A :: CD3") == ("Comp-BV421-A", "CD3")
    assert split("CD19 :: Comp-PE-A") == ("Comp-PE-A", "CD19")           # antigen first
    assert split("Nd142Di :: CD19") == ("Nd142Di", "CD19")
    assert split("FSC-A") == ("FSC-A", "FSC-A")
    assert split("CD3 :: ") == ("CD3 :: ", "CD3")


def test_keys_and_roles_are_guessed():
    mod = _load()
    assert mod.guess_keys(HEADER) == {"file_no": "SampleID", "cell_no": "EventNumber",
                                      "batch_no": "Batch", "condition_no": "Condition"}
    assert mod.guess_keys(["file_no", "cell_no", "CD3"]) == {"file_no": "file_no", "cell_no": "cell_no"}
    assert mod.guess_keys(["CD3", "CD4"]) == {}
    roles = mod.guess_roles(HEADER[4:])
    assert roles["UMAP_1"] == roles["UMAP_2"] == ("dr", "UMAP")
    assert roles["FlowSOM"] == ("cluster", "FlowSOM")
    assert roles["Comp-BV421-A :: CD3"] == ("channel", "CD3")
    assert roles["Time"] == ("channel", "Time")


def test_the_form_lists_the_columns(tool, tmp_path):
    assert tool.channels_note.text() == "Listed once a CSV file is given."
    tool.scale_file.edit.setText(str(_csv(tmp_path)))
    assert tool.fb_name.text() == "concat_export"
    assert tool.key_columns() == {"file_no": "SampleID", "cell_no": "EventNumber", "batch_no": "Batch",
                                  "condition_no": "Condition"}
    assert list(tool.roles()) == HEADER[4:]                         # the keys are not in the table
    assert tool.validate() is None
    p = tool.collect_parameters()
    assert p["keys"] == {"file_no": "SampleID", "cell_no": "EventNumber", "batch_no": "Batch",
                         "condition_no": "Condition"}
    assert p["channels"][2] == {"column": "Comp-BV421-A :: CD3", "fcs_colname": "Comp-BV421-A", "antigen": "CD3"}
    assert p["channels"][3] == {"column": "CD19 :: Comp-PE-A", "fcs_colname": "Comp-PE-A", "antigen": "CD19"}
    assert p["dr"] == [{"name": "UMAP", "x": "UMAP_1", "y": "UMAP_2"}]
    assert p["clusters"] == [{"name": "FlowSOM", "channel": "FlowSOM"}]
    assert p["cofactor"] is None and p["zero_offset"] is True and p["channel_file"] == ""
    # a key given back to the table
    tool.keys["batch_no"].setCurrentText("(none)")
    assert "Batch" in tool.roles() and tool.collect_parameters()["keys"]["batch_no"] == ""


def test_what_the_files_allow(tool, tmp_path):
    scale = _csv(tmp_path)
    channel = _csv(tmp_path, name="concat_channels.csv")
    tool.scale_file.edit.setText(str(scale))
    assert not tool.asinh.isHidden() and tool.zero_offset.isHidden()          # scale alone: the cofactor
    tool.cofactor.setText("-3")
    assert "positive" in tool.validate()
    tool.cofactor.setText("150")
    assert tool.validate() is None
    p = tool.collect_parameters()
    assert p["cofactor"] == 150.0 and p["cytometer"] == "spectral"
    tool.channel_file.edit.setText(str(channel))                             # both: the offset
    assert tool.asinh.isHidden() and not tool.zero_offset.isHidden()
    assert all(c.isEnabled() for c in tool.keys.values()) and tool.labels_file.isEnabled()
    assert tool.validate() is None
    assert "everything else from the scale values" in tool.transformation_note.text()
    tool.scale_file.edit.setText("")                                         # channel alone
    assert tool.asinh.isHidden() and tool.zero_offset.isHidden()
    assert not any(c.isEnabled() for c in tool.keys.values()) and not tool.labels_file.isEnabled()
    assert tool.key_columns() == {}
    roles = tool.roles()
    assert roles["SampleID"][0] == roles["EventNumber"][0] == roles["FlowSOM"][0] == "ignore"
    assert roles["UMAP_1"][0] == "dr" and roles["Comp-BV421-A :: CD3"][0] == "channel"
    assert tool.validate() is None
    tool.set_role("FlowSOM", "cluster", "FlowSOM")
    assert "needs the scale values" in tool.validate()
    tool.set_role("FlowSOM", "ignore", "FlowSOM")
    p = tool.collect_parameters()
    assert p["scale_file"] == "" and p["keys"] == dict.fromkeys(("file_no", "cell_no", "batch_no", "condition_no"), "")
    assert p["labels_file"] == "" and p["astrolabe"] is False


def test_two_files_need_the_same_columns(tool, tmp_path):
    tool.scale_file.edit.setText(str(_csv(tmp_path)))
    tool.channel_file.edit.setText(str(_csv(tmp_path, HEADER[:-1], name="other.csv")))
    assert "same columns" in tool.channels_note.text() and "same columns" in tool.validate()
    tool.channel_file.edit.setText(str(_csv(tmp_path, list(reversed(HEADER)), sep=";", name="reordered.csv")))
    assert tool.validate() is None                                           # the order may differ
    tool.channel_file.edit.setText(str(tmp_path / "gone.csv"))
    assert "channel values CSV file is not found" in tool.validate()


def test_form_checks_the_answers(tool, tmp_path):
    assert "scale values, of the channel values" in tool.validate()
    tool.scale_file.edit.setText(str(_csv(tmp_path)))
    tool.fb_name.setText("")
    assert "name for the flowBunch" in tool.validate()
    tool.fb_name.setText("fj")
    tool.keys["cell_no"].setCurrentText("SampleID")
    assert "two keys" in tool.validate()
    tool.keys["cell_no"].setCurrentText("EventNumber")
    tool.set_role("UMAP_2", "ignore", "UMAP_2")
    assert "exactly two columns" in tool.validate()
    tool.set_role("UMAP_2", "dr", "UMAP")
    tool.set_role("FlowSOM", "cluster", "")
    assert "Give a name" in tool.validate()
    tool.set_role("FlowSOM", "cluster", "som")
    tool.set_role("Time", "cluster", "som")
    assert "Two clusterings" in tool.validate()
    tool.set_role("Time", "channel", "Time")
    tool.set_role("SSC-A", "channel", "FSC-A")                    # the name is the antigen: allowed
    assert tool.validate() is None
    tool.labels_file.edit.setText(str(tmp_path / "nothing.csv"))
    assert "dictionary file" in tool.validate()
    tool.labels_file.edit.setText("")
    for c in tool.roles():
        tool.set_role(c, "ignore", c)
    assert "role of channel" in tool.validate()


def test_two_columns_of_one_channel_are_refused(tool, tmp_path):
    tool.scale_file.edit.setText(str(_csv(tmp_path, HEADER + ["Comp-BV421-A"])))
    assert "Two columns give the channel Comp-BV421-A" in tool.validate()
    tool.set_role("Comp-BV421-A", "ignore", "Comp-BV421-A")
    assert tool.validate() is None


def test_parameters_round_trip(tool, tmp_path):
    tool.scale_file.edit.setText(str(_csv(tmp_path)))
    tool.channel_file.edit.setText(str(_csv(tmp_path, name="channels.csv")))
    tool.keys["condition_no"].setCurrentText("(none)")
    tool.set_role("Condition", "ignore", "Condition")
    tool.set_role("FSC-A", "ignore", "FSC-A")
    tool.set_role("Comp-BV421-A :: CD3", "channel", "CD3 T cells")
    tool.zero_offset.setChecked(False)
    tool.astrolabe.setChecked(True)
    p = tool.collect_parameters()
    for c in tool.roles():
        tool.set_role(c, "ignore", c)
    tool.zero_offset.setChecked(True)
    tool.astrolabe.setChecked(False)
    assert tool.apply_parameters(p) == []
    assert tool.collect_parameters() == p
    p["clusters"].append({"name": "x", "channel": "gone"})
    assert tool.apply_parameters(p) == ["Column not in the CSV file: gone"]
    # scale values alone, with a cofactor
    p = dict(p, channel_file="", cytometer="mass", cofactor=5.0, clusters=p["clusters"][:-1])
    assert tool.apply_parameters(p) == []
    assert tool.collect_parameters() == p


def test_the_note_is_under_the_label_of_the_columns(tool, tmp_path):
    from PySide6.QtWidgets import QFormLayout
    label = tool.form.itemAt(tool.form.getWidgetPosition(tool.table)[0], QFormLayout.ItemRole.LabelRole).widget()
    assert tool.channels_note.parent() is label
    assert tool.channels_note.width() == tool.channels_note.maximumWidth() == _load().NOTE_WIDTH
    tool.scale_file.edit.setText(str(_csv(tmp_path)))
    assert tool.channels_note.text() == f"{len(HEADER)} columns. Key columns not listed."
    tool.channel_file.edit.setText(str(_csv(tmp_path, HEADER[:-1], name="other.csv")))
    assert tool.channels_note.text() == "The two files do not have the same columns."
    assert "exports of the same cells" in tool.channels_note.toolTip()


def test_browse_opens_in_the_folder_of_the_previous_choice(tool, tmp_path):
    assert tool.start_folder() == ""                                  # nothing given, nothing remembered
    first, second = tmp_path / "a", tmp_path / "b"
    first.mkdir()
    second.mkdir()
    scale = _csv(first)
    tool.scale_file.set_path(str(scale))                               # as Browse does
    for picker in tool.pickers():
        assert picker.start_dir() == str(first)
    assert tool.channel_file._initial_dir() == str(first)
    assert tool.labels_file._initial_dir() == str(first)
    tool.channel_file.set_path(str(_csv(second, name="c.csv")))
    assert tool.channel_file._initial_dir() == str(second)           # its own file first
    # remembered for the next time the tool is opened
    tool.scale_file.edit.setText("")
    tool.channel_file.edit.setText("")
    assert tool.start_folder() == str(second.resolve())


def test_astrolabe_files_next_to_the_csv_file(tool, tmp_path):
    path = _csv(tmp_path)
    (tmp_path / "FlowSOM.csv").write_text("value,label\n1,T\n", encoding="utf-8")
    mod = _load()
    assert mod.astrolabe_files(path, ["FlowSOM", "other"]) == [tmp_path / "FlowSOM.csv"]
    assert mod.astrolabe_files(path, ["concat_export"]) == []       # never the CSV file itself
    tool.scale_file.edit.setText(str(path))
    assert tool.astrolabe_note.text() == ""
    tool.astrolabe.setChecked(True)
    assert "FlowSOM.csv" in tool.astrolabe_note.text()
    tool.set_role("FlowSOM", "ignore", "FlowSOM")
    assert "No clustering" in tool.astrolabe_note.text()


def test_every_parameter_of_the_form_is_used_by_the_script(tool, tmp_path):
    tool.scale_file.edit.setText(str(_csv(tmp_path)))
    rmd = (PLUGIN / "script.Rmd").read_text(encoding="utf-8")
    used = set(re.findall(r"cfg\$(\w+)", rmd))
    assert set(tool.collect_parameters()) <= used
    assert 'source(file.path(cfg$helpers_dir, "helpers.R"), local = TRUE)' in rmd
    assert 'child = file.path(cfg$helpers_dir, "footer.Rmd")' in rmd
    assert "write_exprs = TRUE" in rmd and "read_workspace_options(cfg)" in rmd


# ---- R
def _probe_r():
    """(is the R stack there, its library folders). Read before the isolation of the tests, which moves
    LOCALAPPDATA, where the user library of R lives."""
    if not RSCRIPT:
        return False, ""
    expr = ("cat(all(sapply(c('DT','pheatmap','rmarkdown'),requireNamespace,quietly=TRUE)) && "
            "'fb_from_csv' %in% getNamespaceExports('cytoElements'), "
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
dir.create(root, recursive = TRUE)
set.seed(2)
n <- 300
file_no <- rep(1:3, each = n)
cd3 <- rnorm(3 * n, 2, 1)
tab <- data.frame(
  SampleID = file_no, EventNumber = rep(seq_len(n), 3), Batch = c(1, 1, 2)[file_no],
  Condition = c(1, 2, 2)[file_no], `FSC-A` = runif(3 * n, 1e4, 2e5),
  `Comp-BV421-A :: CD3` = cd3, `CD19 :: Comp-PE-A` = rnorm(3 * n, 1, 1),
  UMAP_1 = cd3 + rnorm(3 * n, 0, 0.1), UMAP_2 = rnorm(3 * n),
  FlowSOM = ifelse(cd3 > 2, 2, 1), leiden = sample(1:3, 3 * n, TRUE), check.names = FALSE
)
tab[["Comp-BV421-A :: CD3"]][1:10] <- 0
csv <- file.path(root, "concat.csv")
utils::write.csv(tab, csv, row.names = FALSE)
# the channel values: the markers on a display scale whose linear zero is at 300, the rest rescaled
display <- function(x) 300 + 100 * asinh(x / 0.5)
chn <- tab
for (m in c("Comp-BV421-A :: CD3", "CD19 :: Comp-PE-A")) chn[[m]] <- display(tab[[m]])
for (m in c("SampleID", "FSC-A", "FlowSOM")) chn[[m]] <- tab[[m]] * 3.3
channel_csv <- file.path(root, "concat_channels.csv")
utils::write.csv(chn, channel_csv, row.names = FALSE)
writeLines(c("value,label", "1,Low", "2,High"), file.path(root, "FlowSOM.csv"))
writeLines(c("pheno_col,fcs_colname,level,label", "sample_id,file_no,1,donor A", "sample_id,file_no,2,donor B",
             "sample_id,file_no,3,donor C", "condition,condition_no,1,ctrl", "condition,condition_no,2,trt"),
           file.path(root, "dictionary.csv"))

run <- function(name, params) {
  step <- file.path(root, name)
  dir.create(step)
  cfg <- c(params, list(data_dir = file.path(step, "data"), reports_dir = file.path(step, "reports"),
                        step_dir = step, helpers_dir = helpers, step_id = "AAAAAAA", label = name, comment = "",
                        input_steps = list()))
  pf <- file.path(step, "run_parameters.json")
  jsonlite::write_json(cfg, pf, auto_unbox = TRUE, null = "null")
  err <- tryCatch({
    rmarkdown::render(file.path(plugins, "flowbunch_create_concat_csv", "script.Rmd"),
                      params = list(params_file = pf), output_dir = step, output_file = "report.html",
                      knit_root_dir = step, envir = new.env(), quiet = TRUE)
    NULL
  }, error = function(e) conditionMessage(e))
  html <- if (is.null(err)) paste(readLines(file.path(step, "report.html"), warn = FALSE), collapse = "\n") else ""
  list(step = step, error = err, html = html)
}
channels <- list(
  list(column = "FSC-A", fcs_colname = "FSC-A", antigen = "FSC-A"),
  list(column = "Comp-BV421-A :: CD3", fcs_colname = "Comp-BV421-A", antigen = "CD3"),
  list(column = "CD19 :: Comp-PE-A", fcs_colname = "Comp-PE-A", antigen = "CD19"))
params <- list(
  scale_file = csv, channel_file = channel_csv, fb_name = "fj",
  keys = list(file_no = "SampleID", cell_no = "EventNumber", batch_no = "Batch", condition_no = "Condition"),
  channels = channels, dr = list(list(name = "UMAP", x = "UMAP_1", y = "UMAP_2")),
  clusters = list(list(name = "SOM", channel = "FlowSOM"), list(name = "Leiden", channel = "leiden")),
  cytometer = "spectral", cofactor = NULL, zero_offset = TRUE, labels_file = file.path(root, "dictionary.csv"),
  astrolabe = TRUE)

out <- run("csv", params)
check(is.null(out$error), paste("render:", out$error))
fb <- suppressMessages(fb_open("fj", file.path(out$step, "data"), from = "rdata", check_fcs = FALSE))
check(nrow(fb@exprs) == 900, "the cells are saved")
check(identical(fb@pheno$sample_id, c("donor A", "donor B", "donor C")), "the files are named")
check(identical(fb@pheno$condition, c("ctrl", "trt", "trt")), "the conditions are named")
check(identical(fb@pheno$batch, c("1", "1", "2")), "the batches keep their codes")
check(identical(fb@panel$antigen, c("FSC-A", "CD3", "CD19")), "the antigens")
check(isTRUE(fb@options$transformed), "transformed")
check(all(abs(fb@exprs[["Comp-BV421-A"]] - (chn[["Comp-BV421-A :: CD3"]] - 300)) < 1e-3), "the offset is removed")   # float32 cells
check(all(fb@exprs[["Comp-BV421-A"]][1:10] == 0), "zero stays zero")
check(all(abs(fb@exprs[["FSC-A"]] / tab[["FSC-A"]] - 1) < 1e-6), "scatter from the scale values")
check(identical(fb@exprs$FlowSOM, as.integer(tab$FlowSOM)), "clusters from the scale values")
ch <- read.csv(file.path(out$step, "reports", "channels.csv"))
check(identical(ch$offset_method, c(NA, "zeros", "interpolated")) || identical(ch$offset_method[1:2], c(NA, "zeros")),
      "the offsets")
check(is.na(ch$asinh_cofactor[1]) && all(abs(ch$asinh_cofactor[2:3] / 0.5 - 1) < 0.02) && all(ch$asinh_r2[2:3] > 0.999),
      "the asinh cofactor of the display is estimated")
check(grepl("asinh_cofactor", out$html, fixed = TRUE), "the cofactor in the report")
lab <- fb@label
check(identical(sort(lab$label[lab$fcs_colname == "FlowSOM"]), c("High", "Low")), "the Astrolabe labels")
check(all(fb_analysis_info(fb)$step_id == "AAAAAAA"), "each analysis names its step")
figures <- sort(list.files(file.path(out$step, "reports", "figures")))
check(identical(figures, sort(c("UMAP_SOM.png", "UMAP_Leiden.png", "SOM_sizes.png", "SOM_mfi.png", "Leiden_sizes.png", "Leiden_mfi.png",
                                 "channel_values_near_zero.png"))), "the figures")
check(file.exists(file.path(out$step, "reports", "mfi_SOM.csv")), "the medians")
check(grepl("donor B", out$html), "the files in the report")

# ---- linear values, no key, no analysis
lin <- params
lin$keys <- list(file_no = "", cell_no = "", batch_no = "", condition_no = "")
lin$channels <- channels[2:3]
lin$dr <- list(); lin$clusters <- list(); lin$channel_file <- ""; lin$cofactor <- 150
lin$labels_file <- ""; lin$astrolabe <- FALSE
out <- run("linear", lin)
check(is.null(out$error), paste("linear:", out$error))
fb <- suppressMessages(fb_open("fj", file.path(out$step, "data"), from = "rdata", check_fcs = FALSE))
check(nrow(fb@pheno) == 1 && nrow(fb@exprs) == 900, "one file")
check(all(as.numeric(fb@panel$transf_params) == 150), "the cofactor")
check(!isTRUE(fb@options$transformed), "linear values")

# ---- channel values alone: transformed, as they are
chan <- lin
chan$scale_file <- ""; chan$channel_file <- channel_csv; chan$channels <- channels
chan$dr <- params$dr
out <- run("channel", chan)
check(is.null(out$error), paste("channel values:", out$error))
fb <- suppressMessages(fb_open("fj", file.path(out$step, "data"), from = "rdata", check_fcs = FALSE))
check(isTRUE(fb@options$transformed), "channel values are transformed")
check(all(abs(fb@exprs[["Comp-PE-A"]] - chn[["CD19 :: Comp-PE-A"]]) < 1e-3), "no offset without the scale values")
check(all(abs(fb@exprs[["FSC-A"]] / chn[["FSC-A"]] - 1) < 1e-6), "scatter as exported")
check(file.exists(file.path(out$step, "reports", "figures", "UMAP.png")), "the reduction alone")

# ---- a batch that changes within a file stops the step
bad <- tab; bad$Batch[2] <- 5
utils::write.csv(bad, file.path(root, "bad.csv"), row.names = FALSE)
p <- params; p$scale_file <- file.path(root, "bad.csv"); p$channel_file <- ""
out <- run("bad", p)
check(!is.null(out$error) && grepl("changes within file", out$error), "a batch per file")
cat("ALL OK\n")
'''


@pytest.mark.skipif(not R_OK, reason="R with the current cytoElements is not installed")
def test_render_on_a_synthetic_csv(tmp_path, monkeypatch):
    if R_LIBS:
        monkeypatch.setenv("R_LIBS", R_LIBS)
    script = tmp_path / "chain.R"
    script.write_text(CHAIN, encoding="utf-8")
    r = subprocess.run([RSCRIPT, str(script), str(PLUGINS), str(HELPERS), (tmp_path / "my work").as_posix()],
                       capture_output=True, text=True, timeout=900, encoding="utf-8", errors="replace")
    assert r.returncode == 0 and "ALL OK" in r.stdout, r.stdout[-3000:] + r.stderr[-3000:]
