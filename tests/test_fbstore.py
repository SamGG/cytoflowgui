"""services/fbstore.py: reading <name>-meta.json and the .npy blocks of the cells. Fixtures are written here
in the format of cytoElements; one test, gated on Rscript, reads files written by cytoElements itself."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from cytoflowgui.services import fbstore, metatable

CYTOELEMENTS = Path(__file__).resolve().parents[2] / "cytoElements"
# conftest redirects LOCALAPPDATA to a temporary folder; R finds its user library through the real one
_LOCALAPPDATA = os.environ.get("LOCALAPPDATA")


def _vec(rtype, values, **extra):
    return {"type": rtype, "values": values, **extra}


def _block(folder: Path, name, kind, fname, a, columns, types, key_md5=None):
    path = folder / fname
    np.save(path, np.asfortranarray(a))
    return {"name": name, "kind": kind, "file": fname, "dtype": a.dtype.str, "shape": list(a.shape),
            "columns": columns, "types": types, "md5": hashlib.md5(path.read_bytes()).hexdigest(),
            "key_md5": key_md5}


def write_fixture(folder: Path, name="demo", with_cells=True) -> dict:
    cells = None
    if with_cells:
        bdir = folder / f"{name}-cells"
        bdir.mkdir()
        key = _block(bdir, "key", "key", "key.npy",
                     np.array([[1, 11], [1, 12], [2, 5]], dtype="<i4"), ["file_no", "cell_no"],
                     ["integer", "integer"])
        dr = _block(bdir, "UMAP", "analysis", "analysis-UMAP.npy",
                    np.array([[0.5, 1.5], [np.nan, 2.0], [3.0, -1.0]], dtype="<f4"), ["UMAP_1", "UMAP_2"],
                    ["double", "double"], key["md5"])
        ch = _block(bdir, "channels", "channels", "channels.npy",
                    np.array([[10.0], [20.0], [30.0]], dtype="<f4"), ["CD3"], ["double"], key["md5"])
        cells = {"folder": f"{name}-cells", "n": 3, "class": "data.frame",
                 "columns": ["CD3", "file_no", "condition_no", "cell_no", "UMAP_1", "UMAP_2"],
                 "derived": [{"column": "condition_no", "pheno_col": "condition", "type": "integer",
                              "file_no": [1, 2], "codes": [2, 1]}],
                 "blocks": [key, dr, ch]}
    doc = {
        "format": "cytoElements flowBunch", "version": 1, "written_at": "2026-12-11T10:00:00Z",
        "cytoElements": "0.2.0", "name": name,
        "slots": {
            "pheno": {"type": "data.frame", "class": "data.frame", "nrow": 2, "columns": [
                {"name": "file_name", **_vec("character", ["a.fcs", "b.fcs"])},
                {"name": "TOT", **_vec("integer", [10, None])},
                {"name": "batch", "type": "factor", "levels": ["b1", "b2"], "codes": [2, None]},
                {"name": "date", **_vec("Date", ["2026-01-02", None])},
            ]},
            "panel": None,
            "histo": {"type": "list", "values": [_vec("character", ["read_fcs"]), None,
                                                 _vec("double", [1000, "NaN", "Inf", None])]},
            "options": {"type": "list", "names": ["transformed", "when"], "values": [
                _vec("logical", [True]),
                {"type": "POSIXct", "tz": "Europe/Paris", "values": ["2026-03-04T04:06:07.250000Z"]}]},
            "procs": {"type": "list", "names": ["analysis"], "values": [
                {"type": "data.frame", "class": "data.frame", "nrow": 2, "columns": [
                    {"name": "fcs_colname", **_vec("character", ["UMAP_1", "UMAP_2"])},
                    {"name": "type", **_vec("character", ["dr", "dr"])}]}]},
            "label": None, "input": None, "output": None,
        },
        "cells": cells,
        "xlsx": {"file": f"{name}-meta.xlsx", "md5": "0" * 32},
    }
    (folder / f"{name}-meta.json").write_text(json.dumps(doc), encoding="utf-8")
    return doc


def test_slots_are_decoded_with_their_types(tmp_path):
    write_fixture(tmp_path)
    meta = fbstore.read_meta(tmp_path)
    assert meta.name == "demo"
    pheno = meta.slot("pheno")
    assert list(pheno) == ["file_name", "TOT", "batch", "date"]
    assert pheno["TOT"] == [10, None]
    assert pheno["batch"] == ["b2", None]
    assert pheno["date"] == [dt.date(2026, 1, 2), None]
    assert meta.slot("panel") is None
    histo = meta.slot("histo")
    assert histo[0] == ["read_fcs"] and histo[1] is None
    assert histo[2][0] == 1000.0 and math.isnan(histo[2][1]) and histo[2][2] == math.inf and histo[2][3] is None
    options = meta.slot("options")
    assert options["transformed"] == [True]
    assert options["when"] == [dt.datetime(2026, 3, 4, 4, 6, 7, 250000, tzinfo=dt.timezone.utc)]
    assert meta.slot("procs")["analysis"]["type"] == ["dr", "dr"]


def test_cells_are_read_in_their_order(tmp_path):
    write_fixture(tmp_path)
    meta = fbstore.read_meta(tmp_path, "demo")
    cells = fbstore.read_cells(meta)
    assert list(cells) == ["CD3", "file_no", "condition_no", "cell_no", "UMAP_1", "UMAP_2"]
    assert cells["condition_no"].dtype == np.int32 and cells["condition_no"].tolist() == [2, 2, 1]
    assert cells["cell_no"].dtype == np.int32 and cells["cell_no"].tolist() == [11, 12, 5]
    assert np.isnan(cells["UMAP_1"][1])
    umap, cols = fbstore.read_block(meta, "UMAP")
    assert umap.shape == (3, 2) and cols == ["UMAP_1", "UMAP_2"]


def test_a_file_without_code_is_refused(tmp_path):
    doc = write_fixture(tmp_path)
    doc["cells"]["derived"][0]["file_no"] = [1, 3]
    (tmp_path / "demo-meta.json").write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(fbstore.FlowBunchError, match="has no code"):
        fbstore.read_cells(fbstore.read_meta(tmp_path))


def test_without_cells(tmp_path):
    write_fixture(tmp_path, with_cells=False)
    meta = fbstore.read_meta(tmp_path)
    assert meta.cells is None
    with pytest.raises(fbstore.FlowBunchError, match="without its cells"):
        fbstore.read_cells(meta)


def test_damaged_or_missing_blocks_are_refused(tmp_path):
    write_fixture(tmp_path)
    meta = fbstore.read_meta(tmp_path)
    block = tmp_path / "demo-cells" / "channels.npy"
    block.write_bytes(block.read_bytes()[:-1])
    with pytest.raises(fbstore.FlowBunchError, match="does not match"):
        fbstore.read_block(meta, "channels")
    block.unlink()
    with pytest.raises(fbstore.FlowBunchError, match="missing"):
        fbstore.read_block(meta, "channels")
    with pytest.raises(fbstore.FlowBunchError, match="no block 'tSNE'"):
        fbstore.read_block(meta, "tSNE")


def test_a_block_of_other_cells_is_refused(tmp_path):
    doc = write_fixture(tmp_path)
    doc["cells"]["blocks"][1]["key_md5"] = "f" * 32
    (tmp_path / "demo-meta.json").write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(fbstore.FlowBunchError, match="other cells"):
        fbstore.read_block(fbstore.read_meta(tmp_path), "UMAP")


def test_names_format_and_version(tmp_path):
    with pytest.raises(fbstore.FlowBunchError, match="holds 0"):
        fbstore.read_meta(tmp_path)
    doc = write_fixture(tmp_path)
    write_fixture(tmp_path, name="other", with_cells=False)
    with pytest.raises(fbstore.FlowBunchError, match="holds 2"):
        fbstore.read_meta(tmp_path)
    doc["version"] = 99
    (tmp_path / "demo-meta.json").write_text(json.dumps(doc), encoding="utf-8")
    with pytest.raises(fbstore.FlowBunchError, match="newer cytoElements"):
        fbstore.read_meta(tmp_path, "demo")
    (tmp_path / "other-meta.json").write_text(json.dumps({"format": "x"}), encoding="utf-8")
    with pytest.raises(fbstore.FlowBunchError, match="not the metadata"):
        fbstore.read_meta(tmp_path, "other")


def test_the_markers_come_from_the_json(tmp_path):
    doc = write_fixture(tmp_path)
    doc["slots"]["panel"] = {"type": "data.frame", "class": "data.frame", "nrow": 2, "columns": [
        {"name": "fcs_colname", **_vec("character", ["FSC-A", "Nd142Di"])},
        {"name": "antigen", **_vec("character", [None, "CD19"])}]}
    (tmp_path / "demo-meta.json").write_text(json.dumps(doc), encoding="utf-8")
    assert metatable.flowbunch_markers(tmp_path) == [("FSC-A", "FSC-A"), ("CD19", "Nd142Di")]


def test_flowbunch_names_finds_the_json(tmp_path):
    (tmp_path / "new-meta.json").write_text("{}", encoding="utf-8")
    (tmp_path / "old-flowBunch.rds").write_bytes(b"")
    (tmp_path / "new-meta.xlsx").write_bytes(b"")
    assert metatable.flowbunch_names(tmp_path) == ["new", "old"]


R_SCRIPT = r"""
args <- commandArgs(TRUE)
pkgload::load_all(args[1], quiet = TRUE, export_all = FALSE)
fb <- flowBunch()
fb@pheno <- data.frame(file_name = c("a.fcs", "b.fcs"), file_no = 1:2, condition = c("ctrl", "stim"),
                       when = as.Date(c("2026-01-02", NA)), stringsAsFactors = FALSE)
fb@panel <- data.frame(fcs_colname = c("FSC-A", "CD3"), antigen = c("FSC-A", "CD3"),
                       transf_method = c(NA, "asinh"), transf_params = c(NA, 5))
fb@label <- data.frame(pheno_col = "condition", fcs_colname = "condition_no", level = 1:2,
                       label = c("ctrl", "stim"))
fb@exprs <- data.frame(`FSC-A` = c(1.5, 2.5, 3.5), CD3 = c(NA, 0.25, 1e6), file_no = c(1L, 1L, 2L),
                       cell_no = c(7L, 9L, 16777216L),
                       condition_no = c(1L, 1L, 2L), check.names = FALSE)
fb <- fb_add_reduction(fb, cbind(c(0.5, -1, 2), c(1, 2, 3)), "UMAP", channels = c("U1", "U2"), step_id = "AAAABCD")
fb <- fb_add_clustering(fb, c(0L, 3L, 1L), "FlowSOM", channel = "cl", method = "FlowSOM")
fb@storage$basen <- "demo"
fb@storage$dirn <- args[2]
fb <- fb_tr_update_from_panel(fb)
invisible(fb_write(fb, write_exprs = TRUE))
"""


@pytest.mark.skipif(not shutil.which("Rscript"), reason="Rscript is not on the PATH")
def test_reads_what_cytoelements_writes(tmp_path):
    script = tmp_path / "write.R"
    script.write_text(R_SCRIPT, encoding="utf-8")
    out = tmp_path / "fb"
    out.mkdir()
    env = dict(os.environ)
    if _LOCALAPPDATA:
        env["LOCALAPPDATA"] = _LOCALAPPDATA
    r = subprocess.run(["Rscript", str(script), str(CYTOELEMENTS), str(out)], capture_output=True, text=True,
                       timeout=300, env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert r.returncode == 0, r.stderr
    assert metatable.flowbunch_names(out) == ["demo"]
    meta = fbstore.read_meta(out)
    pheno = meta.slot("pheno")
    assert pheno["condition"] == ["ctrl", "stim"]
    assert pheno["when"] == [dt.date(2026, 1, 2), None]
    assert meta.slot("panel")["transf_params"][1] == 5.0
    assert meta.slot("analysis")["name"] == ["UMAP", "UMAP", "FlowSOM"]
    info = meta.slot("analysis_info")                  # one row per analysis
    assert info["name"] == ["UMAP", "FlowSOM"]
    assert info["step_id"] == ["AAAABCD", None] and info["method"] == [None, "FlowSOM"]
    assert metatable.read_analysis_info(out / "demo-meta.xlsx")["UMAP"]["step_id"] == "AAAABCD"
    assert metatable.flowbunch_markers(out) == [("FSC-A", "FSC-A"), ("CD3", "CD3")]
    cells = fbstore.read_cells(meta)
    assert list(cells) == ["FSC-A", "CD3", "file_no", "cell_no", "condition_no", "U1", "U2", "cl"]
    assert [d["column"] for d in meta.cells["derived"]] == ["condition_no"]           # not stored, rebuilt
    assert cells["condition_no"].dtype == np.int32 and cells["condition_no"].tolist() == [1, 1, 2]
    assert cells["cell_no"].tolist() == [7, 9, 16777216]
    assert cells["cl"].dtype == np.int32 and cells["cl"].tolist() == [0, 3, 1]
    assert np.isnan(cells["CD3"][0]) and cells["CD3"][2] == 1e6
    umap, cols = fbstore.read_block(meta, "UMAP")
    assert cols == ["U1", "U2"] and umap.dtype == np.float32
