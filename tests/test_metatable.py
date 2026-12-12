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


# ---------------------------------------------------------------- editing
def _values(path, sheet):
    wb = openpyxl.load_workbook(path)
    try:
        return [list(r) for r in wb[sheet].iter_rows(values_only=True)]
    finally:
        wb.close()


def test_add_column_aligns_values_with_the_data_rows(meta):
    mt.add_column(meta, "pheno", "run", ["r1", "r2", None])           # 3 data rows, the empty row is skipped
    t = mt.read_table(meta, "pheno")
    assert t.columns[-1] == "run" and t.values("run") == ["r1", "r2", None]
    assert t.texts("file_name") == ["a_b1.fcs", "b_b2.fcs", "c_b1.fcs"]      # the rest is unchanged
    rows = _values(meta, "pheno")
    assert all(v is None for v in rows[3])                                    # the empty row stays empty


def test_add_column_leaves_the_other_sheet_alone(meta):
    before = _values(meta, "panel")
    mt.add_column(meta, "pheno", "run", ["a", "b", "c"])
    assert _values(meta, "panel") == before


def test_add_column_refuses_an_existing_name_unless_overwrite(meta):
    with pytest.raises(mt.MetaError, match="already has a column 'BATCH'"):
        mt.add_column(meta, "pheno", " BATCH ", ["x", "y", "z"])
    assert mt.read_table(meta, "pheno").texts("batch") == ["b1", "b2", "b1"]
    mt.add_column(meta, "pheno", "batch", ["x", "y", None], overwrite=True)
    t = mt.read_table(meta, "pheno")
    assert t.texts("batch") == ["x", "y", ""] and t.columns.count("batch") == 1


def test_add_column_checks_the_number_of_values_and_the_name(meta):
    with pytest.raises(mt.MetaError, match=r"2 value\(s\) given for 3 row"):
        mt.add_column(meta, "pheno", "run", ["a", "b"])
    with pytest.raises(mt.MetaError, match="name of the column is empty"):
        mt.add_column(meta, "pheno", "  ", ["a", "b", "c"])
    assert "run" not in mt.read_table(meta, "pheno").columns


def test_drop_column_moves_the_next_ones_left(meta):
    mt.drop_column(meta, "pheno", "Batch", protected=["file_name"])
    t = mt.read_table(meta, "pheno")
    assert t.columns == ["file_name", "dose", "note"]
    assert t.texts("dose") == ["1", "2.5", "3"] and t.texts("note") == ["", "ok", ""]


def test_drop_column_refuses_protected_and_unknown_columns(meta):
    with pytest.raises(mt.MetaError, match="needed and cannot be removed"):
        mt.drop_column(meta, "pheno", "FILE_NAME", protected=["file_name"])
    with pytest.raises(mt.MetaError, match="no column 'nope'"):
        mt.drop_column(meta, "pheno", "nope")
    assert mt.read_table(meta, "pheno").columns == ["file_name", "batch", "dose", "note"]


def test_ambiguous_duplicated_columns_are_refused(tmp_path):
    p = _book(tmp_path / "m.xlsx", {"pheno": [["file_name", "batch", "batch"], ["a.fcs", "x", "y"]]})
    with pytest.raises(mt.MetaError, match="appears 2 times"):
        mt.drop_column(p, "pheno", "batch")
    with pytest.raises(mt.MetaError, match="appears 2 times"):
        mt.add_column(p, "pheno", "batch", ["z"], overwrite=True)


def test_editing_errors_leave_the_file_as_it_was(meta, monkeypatch):
    before = meta.read_bytes()
    for call in (lambda: mt.add_column(meta, "nosheet", "run", []),
                 lambda: mt.add_column(meta.with_suffix(".xlsm"), "pheno", "run", []),
                 lambda: mt.drop_column(meta.with_name("none.xlsx"), "pheno", "batch")):
        with pytest.raises(mt.MetaError):
            call()

    def locked(self, filename):
        raise PermissionError
    monkeypatch.setattr(openpyxl.Workbook, "save", locked)
    with pytest.raises(mt.MetaError, match="close it in Excel"):
        mt.add_column(meta, "pheno", "run", ["a", "b", "c"])
    assert meta.read_bytes() == before
    assert not list(meta.parent.glob("*.tmp"))


def test_is_numeric(meta):
    t = mt.read_table(meta, "pheno")
    assert t.is_numeric("dose") and not t.is_numeric("batch") and not t.is_numeric("note")   # note: all empty
    assert not mt.Table("p", ["a"], [(True,), (False,)]).is_numeric("a")                    # booleans are not numbers
    assert mt.Table("p", ["a"], [(1,), (None,), (2.5,)]).is_numeric("a")
    assert not mt.Table("p", ["a"], [(1,), ("x",)]).is_numeric("a")


# ---- the derived sheets of a flowBunch and its folder

def _sheets(path, analysis=True, dictionary=True):
    wb = openpyxl.Workbook()
    wb.active.title = "pheno"
    wb.active.append(["file_no", "file_name"])
    wb.active.append([1, "a.fcs"])
    if analysis:
        ws = wb.create_sheet("analysis")
        ws.append(["fcs_colname", "name", "type", "axis"])
        ws.append(["UMAP_1", "UMAP", "dr", 1])
        ws.append(["FlowSOM", "", "cluster", None])             # no name: the channel is used
        ws.append(["Leiden", "Leiden 0.5", "Cluster", None])    # the type is read ignoring case
    if dictionary:
        ws = wb.create_sheet("dictionary")
        ws.append(["pheno_col", "fcs_colname", "level", "label"])
        ws.append(["batch", "batch_no", 1, "b1"])
        ws.append(["cell type", "FlowSOM", 1, "T"])
        ws.append(["cell type", "FlowSOM", 2.0, "B"])
        ws.append(["lineage", "FlowSOM", 1, "lym"])
        ws.append([None, "Leiden", 1, "x"])                     # one annotation without a name
        ws.append(["NA", "Leiden", 2, "y"])
        ws.append(["cell type", "FlowSOM", "n/a", "ignored"])   # not a code
        ws.append(["cell type", "", 3, "no channel"])
    wb.save(path)


def test_the_clusterings_come_from_the_sheet_analysis(tmp_path):
    _sheets(tmp_path / "m.xlsx")
    assert mt.read_clusterings(tmp_path / "m.xlsx") == [("FlowSOM", "FlowSOM"), ("Leiden", "Leiden 0.5")]


def test_the_dictionary_comes_from_the_sheet_dictionary(tmp_path):
    _sheets(tmp_path / "m.xlsx")
    d = mt.read_dictionary(tmp_path / "m.xlsx")
    assert d["FlowSOM"] == {"cell type": [(1, "T"), (2, "B")], "lineage": [(1, "lym")]}
    assert d["Leiden"] == {"": [(1, "x"), (2, "y")]}               # empty and "NA" both mean no name
    assert d["batch_no"] == {"batch": [(1, "b1")]}
    assert "" not in d


def test_a_flowbunch_without_the_sheets_or_the_file_gives_none(tmp_path):
    _sheets(tmp_path / "old.xlsx", analysis=False, dictionary=False)
    for read in (mt.read_clusterings, mt.read_dictionary):
        assert read(tmp_path / "old.xlsx") is None
        assert read(tmp_path / "nope.xlsx") is None
    assert mt.try_read_table(tmp_path / "old.xlsx", "pheno").columns == ["file_no", "file_name"]
    assert mt.try_read_table(tmp_path / "old.xlsx", "analysis") is None


def test_flowbunch_names_ignores_lock_and_other_files(tmp_path):
    for name in ("b-flowBunch.rds", "a-fcsBunch.RData", "~$c-flowBunch.rds", ".d-flowBunch.rds",
                 "e-meta.xlsx", "f-flowBunch.rds.bak"):
        (tmp_path / name).write_bytes(b"")
    (tmp_path / "g-flowBunch.rds").mkdir()                         # a folder is not a file
    assert mt.flowbunch_names(tmp_path) == ["a", "b"]
    assert mt.flowbunch_names(str(tmp_path)) == ["a", "b"]


def test_the_provenance_comes_from_the_sheet_analysis_info(tmp_path):
    path = tmp_path / "demo-meta.xlsx"
    _book(path, {"analysis_info": [
        ["name", "type", "step_id", "source", "method", "params", "markers", "created_at"],
        ["UMAP", "dr", "AAAABCD", "computed", "umap", '{"k":15}', "CD3;CD4", "2026-12-12T10:00:00Z"],
        ["FlowSOM", "cluster", None, "import", "NA", None, None, None],
    ]})
    info = mt.read_analysis_info(path)
    assert info["UMAP"]["markers"] == ["CD3", "CD4"] and info["UMAP"]["params"] == '{"k":15}'
    assert info["UMAP"]["step_id"] == "AAAABCD" and info["UMAP"]["type"] == "dr"
    assert info["FlowSOM"] == {"type": "cluster", "step_id": None, "source": "import", "method": None,
                               "params": None, "markers": [], "created_at": None}
    _book(tmp_path / "old-meta.xlsx", {"pheno": [["file_name"], ["a.fcs"]]})
    assert mt.read_analysis_info(tmp_path / "old-meta.xlsx") is None


def test_the_markers_come_from_the_xlsx_without_json(tmp_path):
    _book(tmp_path / "demo-meta.xlsx", {"panel": [
        ["fcs_colname", "antigen"], ["FSC-A", None], ["Nd142Di", "CD19"], ["Time", "NA"]]})
    assert mt.flowbunch_markers(tmp_path) == [("FSC-A", "FSC-A"), ("CD19", "Nd142Di"), ("Time", "Time")]
    assert mt.flowbunch_markers(tmp_path / "nowhere") is None
    _book(tmp_path / "other-meta.xlsx", {"panel": [["fcs_colname"], ["X"]]})
    assert mt.flowbunch_markers(tmp_path) is None                     # two flowBunches: give the name
    assert mt.flowbunch_markers(tmp_path, "other") == [("X", "X")]
