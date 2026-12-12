"""Read a flowBunch saved by cytoElements >= 0.2.0: `<name>-meta.json` (every slot but the cells, with their R
types) and the cells, `.npy` blocks in `<name>-cells/` (see `docs/flowbunch_cells_format.md`). numpy and the
standard library only; nothing is written here.

    meta = read_meta(folder)              # the name can be omitted when the folder holds one flowBunch
    meta.slot("pheno")                    # {'file_name': [...], 'batch': [...], ...}
    meta.slot("procs")["analysis"]        # the analysis table (fcs_colname, name, type, axis)
    cells = read_cells(meta)              # {'file_no': array, 'cell_no': array, 'CD3': array, ...}
    umap, cols = read_block(meta, "UMAP") # n x 2 float32, ['UMAP_1', 'UMAP_2']

Decoded values: an R vector is a list (None for NA, so a vector of length 1 is a list of one value); a named
vector or list is a dict; a table is a dict of columns (lists); a factor is the list of its labels; a Date a
`datetime.date`; a POSIXct an aware `datetime` in UTC. The transformations are not in the file (R rebuilds
them from the panel).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

FORMAT = "cytoElements flowBunch"
VERSION = 2   # 2: slot analysis (1: in procs$analysis)
META = "{}-meta.json"
_SPECIAL = {"NaN": math.nan, "Inf": math.inf, "-Inf": -math.inf}


class FlowBunchError(Exception):
    """A readable reason why the flowBunch cannot be read."""


@dataclass
class FlowBunchMeta:
    folder: Path
    name: str
    doc: dict

    def slot(self, name: str) -> Any:
        """A slot of the flowBunch (pheno, panel, label, histo, options, procs, input, output), decoded."""
        return decode(self.doc["slots"].get(name))

    @property
    def cells(self) -> dict | None:
        """The description of the cells (n, columns, blocks), or None when they were not saved."""
        return self.doc.get("cells")


def _vector(values: list, rtype: str) -> list:
    if rtype == "double":
        return [None if v is None else _SPECIAL[v] if isinstance(v, str) else float(v) for v in values]
    if rtype == "integer":
        return [None if v is None else int(v) for v in values]
    if rtype == "logical":
        return [None if v is None else bool(v) for v in values]
    if rtype == "character":
        return [None if v is None else str(v) for v in values]
    raise FlowBunchError(f"unknown type {rtype!r} in the metadata")


def _named(names: list | None, values: list) -> Any:
    if names is None:
        return values
    if len(set(names)) == len(names) and all(names):
        return dict(zip(names, values))
    return list(zip(names, values))                 # empty or repeated names


def _column(node: dict) -> list:
    t = node["type"]
    if t == "factor":
        levels = node["levels"]
        return [None if c is None else levels[c - 1] for c in node["codes"]]
    if t == "Date":
        return [None if v is None else dt.date.fromisoformat(v) for v in node["values"]]
    if t == "POSIXct":
        return [None if v is None else dt.datetime.strptime(v, "%Y-%m-%dT%H:%M:%S.%fZ").replace(
            tzinfo=dt.timezone.utc) for v in node["values"]]
    return _vector(node["values"], t)


def decode(node: dict | None) -> Any:
    """A value of `<name>-meta.json` (see the module docstring)."""
    if node is None:
        return None
    t = node.get("type")
    if t == "list":
        return _named(node.get("names"), [decode(v) for v in node["values"]])
    if t == "data.frame":
        return {c["name"]: _column(c) for c in node["columns"]}
    if t is None:
        raise FlowBunchError("a value of the metadata has no type")
    values = _column(node)
    return values if t in ("factor", "Date", "POSIXct") else _named(node.get("names"), values)


def read_meta(folder: str | Path, name: str | None = None) -> FlowBunchMeta:
    """`<name>-meta.json` of a flowBunch folder; the name can be omitted when the folder holds one flowBunch."""
    folder = Path(folder)
    if name is None:
        found = sorted(p.name[: -len("-meta.json")] for p in folder.glob("*-meta.json")
                       if not p.name.startswith((".", "~$")))
        if len(found) != 1:
            raise FlowBunchError(f"{folder} holds {len(found)} flowBunches saved as json; give the name")
        name = found[0]
    path = folder / META.format(name)
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise FlowBunchError(f"cannot read {path}: {e}") from e
    if doc.get("format") != FORMAT:
        raise FlowBunchError(f"{path} is not the metadata of a flowBunch")
    if int(doc.get("version", 0)) > VERSION:
        raise FlowBunchError(f"{path} was written by a newer cytoElements ({doc.get('cytoElements')})")
    return FlowBunchMeta(folder, name, doc)


def _md5(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_block(meta: FlowBunchMeta, name: str, verify: bool = True) -> tuple[np.ndarray, list[str]]:
    """One block of the cells (`key`, `channels`, `integers`, or the name of an analysis): the n x k array (memory
    mapped) and the names of its columns. `verify` checks the md5 of the file (reads it once)."""
    cells = meta.cells
    if cells is None:
        raise FlowBunchError(f"the flowBunch {meta.name} was saved without its cells")
    blocks = {b["name"]: b for b in cells["blocks"]}
    if name not in blocks:
        raise FlowBunchError(f"no block {name!r} in the cells of {meta.name} (has: {', '.join(blocks)})")
    b = blocks[name]
    path = meta.folder / cells["folder"] / b["file"]
    if not path.is_file():
        raise FlowBunchError(f"a block of the cells is missing: {path}")
    if verify and _md5(path) != b["md5"]:
        raise FlowBunchError(f"a block of the cells does not match the metadata (changed, or written in part): {path}")
    key = blocks.get("key")
    if b.get("key_md5") is not None and (key is None or b["key_md5"] != key["md5"]):
        raise FlowBunchError(f"a block of the cells was written for other cells: {path}")
    a = np.load(path, mmap_mode="r")
    if a.dtype.str != b["dtype"] or list(a.shape) != [int(s) for s in b["shape"]]:
        raise FlowBunchError(f"a block of the cells does not have the expected type or size: {path}")
    return a, list(b["columns"])


def read_cells(meta: FlowBunchMeta, verify: bool = True) -> dict[str, np.ndarray]:
    """All the columns of the cells, in their order: name -> 1-D array (a view of the memory-mapped block).

    The codes of pheno columns that the json lists in `derived` are not stored: each is rebuilt from `file_no`
    with the code of each file (`file_no` -> `codes`), as int32 (float32 when the column was double in R)."""
    cells = meta.cells
    if cells is None:
        raise FlowBunchError(f"the flowBunch {meta.name} was saved without its cells")
    columns: dict[str, np.ndarray] = {}
    for b in cells["blocks"]:
        a, cols = read_block(meta, b["name"], verify)
        for j, c in enumerate(cols):
            columns[c] = a[:, j]
    for d in cells.get("derived") or []:
        file_no = columns.get("file_no")
        if file_no is None:
            raise FlowBunchError(f"the codes of {d['pheno_col']!r} need the column file_no, absent from the cells")
        files = np.asarray(d["file_no"], dtype=np.int64)
        codes = np.asarray(d["codes"], dtype=np.int64)
        order = np.argsort(files)
        pos = np.searchsorted(files[order], file_no)
        pos = np.clip(pos, 0, len(files) - 1)
        ok = files[order][pos] == file_no if len(files) else np.zeros(len(file_no), dtype=bool)
        if not ok.all():
            raise FlowBunchError(f"the codes of {d['pheno_col']!r} cannot be rebuilt: a file of the cells has no code")
        dtype = np.int32 if d.get("type") == "integer" else np.float32
        columns[d["column"]] = codes[order][pos].astype(dtype)
    missing = [c for c in cells["columns"] if c not in columns]
    if missing:
        raise FlowBunchError(f"columns of the cells without block: {', '.join(missing)}")
    return {c: columns[c] for c in cells["columns"]}
