"""The tables of a flowBunch's metadata file, `<name>-meta.xlsx` (sheets `pheno` and `panel`).

Read only: `read_table` loads one sheet into a `Table`, which answers the questions a plugin form asks
(which columns, which values in a column, which rows hold a given value). Nothing here needs R or a
widget. The xlsx is an editable copy of the flowBunch: it can differ from the snapshot (`.rds`) when it was
edited in Excel, so the caller says which file it read.

    t = read_table(path, "pheno")
    t.columns                      # ['file_name', 'batch', ...]
    t.distinct("batch")            # [('b1', 12), ('b2', 10)]   value, number of rows
    t.rows_with("type", "type")    # row numbers whose value in 'type' is 'type'
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import openpyxl

SHEETS = ("pheno", "panel")
XLSX_EXT = {".xlsx", ".xlsm"}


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
