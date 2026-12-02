"""services/metatable.py on small synthetic workbooks written in a temporary folder."""
import openpyxl
import pytest

from cytoflowgui.services import metatable as mt


def _book(path, sheets):
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    wb.save(path)
    return path


@pytest.fixture
def meta(tmp_path):
    return _book(tmp_path / "fb-meta.xlsx", {
        "pheno": [["file_name", "batch", "dose", None, "note"],
                  ["a_b1.fcs", "b1", 1.0, "x", None],
                  ["b_b2.fcs", "b2", 2.5, "x", "ok"],
                  [None, None, None, None, None],
                  ["c_b1.fcs", "b1", 3.0, "x", ""]],
        "panel": [["channel", "marker", "type"],
                  ["FL1-A", "CD3", "type"], ["FL2-A", "Ki67", "state"], ["FSC-A", None, None]],
    })


def test_read_pheno(meta):
    t = mt.read_table(meta, "pheno")
    assert t.sheet == "pheno"
    assert t.columns == ["file_name", "batch", "dose", "note"]       # the unnamed column is dropped
    assert t.n_rows == 3                                              # the empty row is dropped
    assert t.texts("file_name") == ["a_b1.fcs", "b_b2.fcs", "c_b1.fcs"]


def test_sheet_name_ignores_case_and_spaces(meta):
    assert mt.read_table(meta, " PANEL ").sheet == "panel"
    assert mt.sheet_names(meta) == ["pheno", "panel"]


def test_integers_are_not_shown_with_a_decimal_point(meta):
    t = mt.read_table(meta, "pheno")
    assert t.texts("dose") == ["1", "2.5", "3"]
    assert mt.text_of(True) == "TRUE" and mt.text_of(None) == "" and mt.text_of(" a ") == "a"


def test_distinct_counts_and_empty_cells(meta):
    t = mt.read_table(meta, "pheno")
    assert t.distinct("batch") == [("b1", 2), ("b2", 1)]
    assert t.distinct("batch", limit=1) == [("b1", 2)]
    assert t.n_empty("note") == 2


def test_rows_with_a_value_marks_type_markers(meta):
    t = mt.read_table(meta, "panel")
    rows = t.rows_with("type", " TYPE ")
    assert rows == [0]
    assert [t.texts("marker")[i] for i in rows] == ["CD3"]


def test_find_column_ignores_case(meta):
    t = mt.read_table(meta, "pheno")
    assert t.find_column(" Batch ") == "batch" and t.find_column("nope") is None
    assert t.has_column("dose") and not t.has_column("Dose")


def test_unknown_column_is_a_readable_error(meta):
    with pytest.raises(mt.MetaError, match="no column 'nope'"):
        mt.read_table(meta, "pheno").values("nope")


def test_header_not_on_the_first_row_and_short_rows(tmp_path):
    p = _book(tmp_path / "m.xlsx", {"pheno": [[None, None], ["file_name", "batch"], ["a.fcs"], ["b.fcs", "b2"]]})
    t = mt.read_table(p, "pheno")
    assert t.columns == ["file_name", "batch"]
    assert t.values("batch") == [None, "b2"]


def test_duplicated_columns_are_reported(tmp_path):
    p = _book(tmp_path / "m.xlsx", {"pheno": [["file_name", "batch", "batch"], ["a.fcs", "x", "y"]]})
    assert mt.read_table(p, "pheno").duplicated() == ["batch"]


@pytest.mark.parametrize("sheets, message", [
    ({"pheno": []}, "is empty"),
    ({"other": [["a"]]}, "has no sheet 'pheno'"),
])
def test_unreadable_sheets(tmp_path, sheets, message):
    with pytest.raises(mt.MetaError, match=message):
        mt.read_table(_book(tmp_path / "m.xlsx", sheets), "pheno")


def test_missing_wrong_type_and_corrupt_files(tmp_path):
    with pytest.raises(mt.MetaError, match="does not exist"):
        mt.read_table(tmp_path / "none.xlsx", "pheno")
    with pytest.raises(mt.MetaError, match="not an xlsx"):
        mt.read_table(tmp_path / "m.csv", "pheno")
    bad = tmp_path / "bad.xlsx"
    bad.write_text("not a workbook")
    with pytest.raises(mt.MetaError, match="cannot be read"):
        mt.read_table(bad, "pheno")


def test_a_locked_file_asks_to_close_excel(tmp_path, monkeypatch):
    p = _book(tmp_path / "m.xlsx", {"pheno": [["file_name"]]})

    def locked(*a, **k):
        raise PermissionError
    monkeypatch.setattr(mt.openpyxl, "load_workbook", locked)
    with pytest.raises(mt.MetaError, match="close it in Excel"):
        mt.read_table(p, "pheno")
