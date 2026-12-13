"""The tables of a flowBunch's metadata file, `<name>-meta.xlsx` (sheets `pheno` and `panel`, and the derived
copies `analysis` and `dictionary`, see `read_clusterings` and `read_dictionary`).

`read_table` loads one sheet into a `Table`, which answers the questions a plugin form asks (which columns,
which values in a column, which rows hold a given value). `add_column` and `drop_column` edit one sheet of a
file in place: call them on a draft (`services/drafts.py`), never on the output of a step. Nothing here needs
R or a widget. The xlsx is an editable copy of the flowBunch: it can differ from the flowBunch itself
(`<name>-meta.json`, read by `services/fbstore.py`; `.rds` before cytoElements 0.2.0) when it was edited in
Excel, so the caller says which file it read.

    t = read_table(path, "pheno")
    t.columns                      # ['file_name', 'batch', ...]
    t.distinct("batch")            # [('b1', 12), ('b2', 10)]   value, number of rows
    t.rows_with("type", "type")    # row numbers whose value in 'type' is 'type'
"""
from __future__ import annotations

import os
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

import openpyxl

SHEETS = ("pheno", "panel")
XLSX_EXT = {".xlsx", ".xlsm"}
# the files of a flowBunch folder: <name>-meta.json, or the .rds / .RData of older versions
SNAPSHOT = re.compile(r"^(?P<name>.+)-(meta\.json|flowBunch\.rds|fcsBunch\.RData)$")   # also lineage.FLOWBUNCH_FILE


class MetaError(Exception):
    """A readable reason why the table cannot be read."""


def text_of(value) -> str:
    """The text of a cell: empty for None, integers without '.0' (Excel stores 3 as 3.0), else str()."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


@dataclass
class Table:
    """One sheet. `columns` are the non-empty header cells, in order; `rows` hold the raw cell values,
    one tuple per row, aligned with `columns` (empty rows are dropped)."""
    sheet: str
    columns: list[str]
    rows: list[tuple] = field(default_factory=list)

    @property
    def n_rows(self) -> int:
        return len(self.rows)

    def has_column(self, name: str) -> bool:
        return name in self.columns

    def find_column(self, name: str) -> str | None:
        """The column called `name`, ignoring case and surrounding spaces; None if there is none."""
        key = name.strip().lower()
        return next((c for c in self.columns if c.lower() == key), None)

    def values(self, column: str) -> list:
        """Raw values of a column, one per row (None for an empty cell)."""
        return [r[self._index(column)] for r in self.rows]

    def texts(self, column: str) -> list[str]:
        """Values of a column as text (see `text_of`), one per row."""
        return [text_of(v) for v in self.values(column)]

    def distinct(self, column: str, limit: int | None = None) -> list[tuple[str, int]]:
        """(text, number of rows) for each different non-empty value, most frequent first, then by text."""
        counts = Counter(t for t in self.texts(column) if t)
        out = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        return out if limit is None else out[:limit]

    def n_empty(self, column: str) -> int:
        return sum(1 for t in self.texts(column) if not t)

    def rows_with(self, column: str, value: str) -> list[int]:
        """Numbers (from 0) of the rows whose text in `column` equals `value`, ignoring case."""
        want = value.strip().lower()
        return [i for i, t in enumerate(self.texts(column)) if t.lower() == want]

    def is_numeric(self, column: str) -> bool:
        """True when the column holds at least one value and every non-empty cell is a number."""
        values = [v for v in self.values(column) if text_of(v)]
        return bool(values) and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values)

    def duplicated(self) -> list[str]:
        """Column names that are used more than once (the second one is shadowed in lookups)."""
        return [c for c, n in Counter(self.columns).items() if n > 1]

    def _index(self, column: str) -> int:
        try:
            return self.columns.index(column)
        except ValueError:
            raise MetaError(f"The sheet '{self.sheet}' has no column '{column}'.") from None


def sheet_names(path: str | Path) -> list[str]:
    """Names of the sheets of an xlsx file."""
    wb = _open(Path(path))
    try:
        return list(wb.sheetnames)
    finally:
        wb.close()


def read_table(path: str | Path, sheet: str) -> Table:
    """Load a sheet (the name is matched ignoring case). The first non-empty row is the header; columns with
    an empty header are ignored. Raises MetaError with a readable message."""
    p = Path(path)
    wb = _open(p)
    try:
        real = next((n for n in wb.sheetnames if n.strip().lower() == sheet.strip().lower()), None)
        if real is None:
            raise MetaError(f"{p.name} has no sheet '{sheet}' (it has: {', '.join(wb.sheetnames) or 'none'}).")
        it = wb[real].iter_rows(values_only=True)
        header = next((r for r in it if any(text_of(c) for c in r)), None)
        if header is None:
            raise MetaError(f"The sheet '{real}' of {p.name} is empty.")
        keep = [(i, text_of(c)) for i, c in enumerate(header) if text_of(c)]
        columns = [name for _, name in keep]
        rows = []
        for r in it:
            row = tuple(r[i] if i < len(r) else None for i, _ in keep)
            if any(text_of(v) for v in row):
                rows.append(row)
    finally:
        wb.close()
    return Table(real, columns, rows)


def _open(p: Path):
    if p.suffix.lower() not in XLSX_EXT:
        raise MetaError(f"{p.name} is not an xlsx file.")
    if not p.is_file():
        raise MetaError(f"{p} does not exist.")
    try:
        return openpyxl.load_workbook(p, read_only=True, data_only=True)
    except PermissionError:
        raise MetaError(f"{p.name} cannot be opened: close it in Excel and try again.") from None
    except Exception as e:  # noqa: BLE001 - a corrupt file raises many kinds of errors
        raise MetaError(f"{p.name} cannot be read: {e}") from None


# ---------------------------------------------------------------- editing a sheet
def add_column(path: str | Path, sheet: str, name: str, values: Sequence, overwrite: bool = False) -> None:
    """Add the column `name` at the right of the sheet, with one value per data row (the rows that
    `read_table` returns, in order; None or "" leaves a cell empty). An existing column of that name is an
    error unless `overwrite`, which replaces its values in place. The other sheets are not touched. The file
    is replaced atomically: if anything fails, it is left as it was. Raises MetaError."""
    name = name.strip()
    if not name:
        raise MetaError("The name of the column is empty.")

    def edit(ws, header_row, keep, data_rows):
        if len(values) != len(data_rows):
            raise MetaError(f"{len(values)} value(s) given for {len(data_rows)} row(s) of '{ws.title}'.")
        same = _same_name(ws, keep, name)
        if same and not overwrite:
            raise MetaError(f"The sheet '{ws.title}' already has a column '{name}'.")
        col = same[0] if same else ws.max_column + 1
        if not same:
            ws.cell(row=header_row, column=col, value=name)
        for r, v in zip(data_rows, values):
            ws.cell(row=r, column=col).value = None if v is None or v == "" else v   # cell(value=None) keeps the old one

    _edit_sheet(path, sheet, edit)


def drop_column(path: str | Path, sheet: str, name: str, protected: Sequence[str] = ()) -> None:
    """Remove the column `name` (matched ignoring case) from the sheet; the columns to its right move left.
    A column listed in `protected` (ignoring case) is refused. Same guarantees as `add_column`."""
    if name.strip().lower() in {p.strip().lower() for p in protected}:
        raise MetaError(f"The column '{name}' is needed and cannot be removed.")

    def edit(ws, header_row, keep, data_rows):
        same = _same_name(ws, keep, name)
        if not same:
            raise MetaError(f"The sheet '{ws.title}' has no column '{name}'.")
        ws.delete_cols(same[0])

    _edit_sheet(path, sheet, edit)


def _same_name(ws, keep, name: str) -> list[int]:
    """Column numbers called `name` (ignoring case); more than one is ambiguous, so it is an error."""
    same = [c for c, n in keep if n.lower() == name.strip().lower()]
    if len(same) > 1:
        raise MetaError(f"The column '{name}' appears {len(same)} times in '{ws.title}': fix it in Excel first.")
    return same


def _edit_sheet(path, sheet: str, edit) -> None:
    p = Path(path)
    if p.suffix.lower() != ".xlsx":
        raise MetaError(f"{p.name}: only .xlsx files can be edited.")
    if not p.is_file():
        raise MetaError(f"{p} does not exist.")
    try:
        wb = openpyxl.load_workbook(p)                 # not read-only, with the formulas: it is saved again
    except PermissionError:
        raise MetaError(f"{p.name} cannot be opened: close it in Excel and try again.") from None
    except Exception as e:  # noqa: BLE001
        raise MetaError(f"{p.name} cannot be read: {e}") from None
    try:
        ws = next((wb[n] for n in wb.sheetnames if n.strip().lower() == sheet.strip().lower()), None)
        if ws is None:
            raise MetaError(f"{p.name} has no sheet '{sheet}' (it has: {', '.join(wb.sheetnames) or 'none'}).")
        edit(ws, *_layout(ws))
        tmp = p.with_name(p.name + ".tmp")
        try:
            wb.save(tmp)
            os.replace(tmp, p)
        except PermissionError:
            raise MetaError(f"{p.name} cannot be written: close it in Excel and try again.") from None
        finally:
            tmp.unlink(missing_ok=True)
    finally:
        wb.close()


def _layout(ws) -> tuple[int, list[tuple[int, str]], list[int]]:
    """(row number of the header, [(column number, name)] of the named columns, numbers of the data rows),
    found with the same rules as `read_table`."""
    header_row, keep, data_rows = 0, [], []
    for r, cells in enumerate(ws.iter_rows(values_only=True), start=1):
        if not header_row:
            if any(text_of(c) for c in cells):
                header_row = r
                keep = [(i + 1, text_of(c)) for i, c in enumerate(cells) if text_of(c)]
            continue
        if any(text_of(cells[c - 1]) for c, _ in keep if c <= len(cells)):
            data_rows.append(r)
    if not header_row:
        raise MetaError(f"The sheet '{ws.title}' is empty.")
    return header_row, keep, data_rows


def flowbunch_names(folder: str | Path) -> list[str]:
    """Names of the flowBunches saved in a folder (temporary and Excel lock files are ignored)."""
    names = set()
    for f in Path(folder).iterdir():
        m = SNAPSHOT.match(f.name)
        if m and f.is_file() and not f.name.startswith(("~$", ".")):
            names.add(m.group("name"))
    return sorted(names)


def try_read_table(meta: str | Path, sheet: str) -> Table | None:
    """The sheet as a Table, or None when the file or the sheet is not there."""
    try:
        return read_table(meta, sheet)
    except MetaError:
        return None


def _texts(table: Table, name: str) -> list[str] | None:
    real = table.find_column(name)
    return table.texts(real) if real else None


def read_clusterings(meta: str | Path) -> list[tuple[str, str]] | None:
    """[(channel, name)] of the clusterings (type `cluster`) of the sheet `analysis` of `<name>-meta.xlsx`, a
    derived copy of `fb@analysis`. None when the file or the sheet is not there (the Python side cannot read the
    `.rds`)."""
    table = try_read_table(meta, "analysis")
    if table is None:
        return None
    channel, name, kind = (_texts(table, c) for c in ("fcs_colname", "name", "type"))
    if channel is None or kind is None:
        return None
    names = name or channel
    return [(c, n or c) for c, n, k in zip(channel, names, kind) if k.strip().lower() == "cluster" and c]


def _value(text: str) -> str | None:
    """A cell of a derived sheet: None when empty or NA (as R writes a missing value)."""
    text = text.strip()
    return None if not text or text.upper() == "NA" else text


def read_analysis_info(meta: str | Path) -> dict[str, dict] | None:
    """{name: {type, step_id, source, method, params, markers, created_at}} of the sheet `analysis_info` of
    `<name>-meta.xlsx`, a derived copy of `fb@analysis_info`: where each analysis comes from. `markers` is the list
    of the channels the analysis was computed on (empty when not known), `params` the JSON text of the parameters;
    a value not known is None. None when there is no such sheet (flowBunch written by an older version)."""
    table = try_read_table(meta, "analysis_info")
    if table is None:
        return None
    names = _texts(table, "name")
    if names is None:
        return None
    fields = ("type", "step_id", "source", "method", "params", "markers", "created_at")
    columns = {f: _texts(table, f) or [""] * len(names) for f in fields}
    out: dict[str, dict] = {}
    for i, name in enumerate(names):
        if not name.strip():
            continue
        info = {f: _value(columns[f][i]) for f in fields}
        info["markers"] = [m.strip() for m in (info["markers"] or "").split(";") if m.strip()]
        out[name.strip()] = info
    return out


def flowbunch_markers(folder: str | Path, name: str | None = None) -> list[tuple[str, str]] | None:
    """[(label, channel)] of the panel of a flowBunch, for a `widgets.MarkerSelector`: the antigen (else the
    channel) and the `fcs_colname` of each channel, in the order of the panel. Read from `<name>-meta.json` (the
    flowBunch itself), else from the sheet `panel` of `<name>-meta.xlsx`. Every channel is listed (scatter and
    time too). `name` may be omitted when the folder holds one flowBunch. None when nothing can be read."""
    from cytoflowgui.services import fbstore      # numpy: loaded only when needed

    folder = Path(folder)
    names = [name] if name else flowbunch_names(folder) if folder.is_dir() else []
    if not names and folder.is_dir():              # a folder with the xlsx only
        names = sorted(f.name[:-len("-meta.xlsx")] for f in folder.glob("*-meta.xlsx")
                       if not f.name.startswith(("~$", ".")))
    if len(names) != 1:
        return None
    channels: list[str] | None = None
    antigens: list[str] = []
    try:
        panel = fbstore.read_meta(folder, names[0]).slot("panel")
    except fbstore.FlowBunchError:
        panel = None
    if isinstance(panel, dict) and panel.get("fcs_colname"):
        channels = ["" if v is None else str(v) for v in panel["fcs_colname"]]
        antigens = ["" if v is None else str(v) for v in (panel.get("antigen") or [None] * len(channels))]
    else:
        table = try_read_table(folder / f"{names[0]}-meta.xlsx", "panel")
        if table is not None:
            channels = _texts(table, "fcs_colname")
            antigens = _texts(table, "antigen") or [""] * len(channels or [])
    if channels is None:
        return None
    return [(_value(a) or c, c) for c, a in zip(channels, antigens) if c]


def read_dictionary(meta: str | Path) -> dict[str, dict[str, list[tuple[int, str]]]] | None:
    """{channel: {annotation: [(level, label)]}} of the sheet `dictionary`, a derived copy of `fb@label`. The
    annotation of a clustering that has one only, without a name, is ''. None when there is no such sheet."""
    table = try_read_table(meta, "dictionary")
    if table is None:
        return None
    channel, level, label = (_texts(table, c) for c in ("fcs_colname", "level", "label"))
    if channel is None or level is None or label is None:
        return None
    annotation = _texts(table, "pheno_col") or [""] * len(channel)
    out: dict[str, dict[str, list[tuple[int, str]]]] = {}
    for c, a, lv, lb in zip(channel, annotation, level, label):
        if not c:
            continue
        try:
            code = int(float(lv))
        except ValueError:
            continue
        out.setdefault(c, {}).setdefault("" if a.strip().upper() == "NA" else a, []).append((code, lb))
    return out
