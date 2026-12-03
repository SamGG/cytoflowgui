"""widgets.ColumnSelector, on tables built in memory (no file, no R)."""
import pytest

from cytoflowgui.services.metatable import Table
from cytoflowgui.widgets import ColumnSelector


@pytest.fixture
def table():
    return Table("pheno", ["file_name", "batch", "dose", "note"],
                 [("a.fcs", "b1", 1.0, None), ("b.fcs", "b2", 2.5, "ok"), ("c.fcs", "b1", 3.0, None)])


@pytest.fixture
def make():
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    return ColumnSelector


def test_lists_the_columns_and_counts_the_rows(make, table):
    w = make()
    assert w.info.text() == "No table loaded"
    w.set_table(table)
    assert w.columns() == ["file_name", "batch", "dose", "note"]
    assert "4 column(s), 3 row(s)" in w.info.text()


def test_single_choice(make, table):
    w = make()
    w.set_table(table)
    seen = []
    w.changed.connect(lambda: seen.append(w.current()))
    assert w.set_selected(["batch", "dose"]) == []          # only the first is kept
    assert w.selected() == ["batch"] and w.current() == "batch"
    assert w.set_selected(["BATCH"]) == [] and w.current() == "batch"
    assert w.set_selected(["nope"]) == ["nope"] and w.current() is None
    assert seen                                              # the signal fires on a change


def test_multi_choice_and_missing_names(make, table):
    w = make(multi=True)
    w.set_table(table)
    assert w.set_selected(["dose", "note", "x"]) == ["x"]
    assert w.selected() == ["dose", "note"]
    assert "2 of 4 column(s) selected" in w.info.text()


def test_protected_columns_are_not_listed(make, table):
    w = make(multi=True, protected=["File_Name"])
    w.set_table(table)
    assert w.columns() == ["batch", "dose", "note"]                 # absent, not greyed
    assert w.set_selected(["file_name", "batch"]) == ["file_name"]
    assert w.selected() == ["batch"]
    assert "3 column(s)" in w.info.text() or "1 of 3 column(s) selected" in w.info.text()


def test_tooltip_describes_the_values(make, table):
    w = make()
    w.set_table(table)
    tip = w.list.item(1).toolTip()
    assert tip.startswith("2 different value(s)") and "b1, b2" in tip
    assert "2 empty" in w.list.item(3).toolTip()


def test_the_selection_survives_a_new_table_and_clears_with_none(make, table):
    w = make(multi=True)
    w.set_table(table)
    w.set_selected(["batch", "dose"])
    w.set_table(Table("pheno", ["batch", "other"], [("b1", "x")]))
    assert w.selected() == ["batch"]
    w.set_table(table, keep_selection=False)
    assert w.selected() == []
    w.set_table(None)
    assert w.columns() == [] and w.info.text() == "No table loaded"


def test_a_button_goes_on_the_status_line(make, table):
    from PySide6.QtWidgets import QPushButton
    w = make(multi=True)
    b = QPushButton("Remove")
    w.add_button(b)
    assert w.status_row.indexOf(w.info) == 0 and w.status_row.indexOf(b) == 1
    w.set_table(table)
    assert "0 of 4 column(s) selected" in w.info.text()


# ---- ColumnCombo
def test_combo_lists_the_columns_with_tooltips_and_keeps_the_text(make, table):
    from cytoflowgui.widgets import ColumnCombo
    c = ColumnCombo()
    c.setText("TOT")                                          # typed before any table: kept
    c.set_table(table)
    assert c.columns() == ["file_name", "batch", "dose", "note"] and c.text() == "TOT"
    assert "2 different value(s)" in c.itemData(1, 3)          # Qt.ToolTipRole
    c.setCurrentIndex(1)
    assert c.text() == "batch"
    c.set_table(None)
    assert c.columns() == [] and c.text() == "batch"           # the text survives a table that goes away


def test_combo_numeric_only_and_empty_choice(make, table):
    from cytoflowgui.widgets import ColumnCombo
    c = ColumnCombo(numeric_only=True, allow_empty=True)
    c.set_table(table)
    assert c.columns() == ["dose"] and c.itemText(0) == ""     # "dose" is the only column of numbers
    c.setCurrentIndex(0)
    assert c.text() == ""
    seen = []
    c.editTextChanged.connect(seen.append)
    c.setText(" x ")
    assert c.text() == "x" and seen


# ---- exclude and include_regex: filter what the lists offer
def test_the_selector_hides_excluded_and_not_included_columns(make, table):
    s = make(exclude=("NOTE", " file_name "))                  # ignoring case and spaces
    s.set_table(table)
    assert s.columns() == ["batch", "dose"]
    s = make(include_regex="^(b|d)")
    s.set_table(table)
    assert s.columns() == ["batch", "dose"]
    s = make(include_regex="BATCH|note", exclude=["note"])      # a search, ignoring case; exclude wins
    s.set_table(table)
    assert s.columns() == ["batch"]
    assert s.set_selected(["note"]) == ["note"]                 # hidden: reported as not found


def test_the_combo_hides_excluded_and_not_included_columns_but_accepts_typed_names(make, table):
    from cytoflowgui.widgets import ColumnCombo
    c = ColumnCombo(exclude=("file_name", "dose"))
    c.set_table(table)
    assert c.columns() == ["batch", "note"]
    c = ColumnCombo(numeric_only=True, include_regex="^d", exclude=("dose",))
    c.set_table(table)
    assert c.columns() == []
    c = ColumnCombo(include_regex="o")
    c.set_table(table)
    assert c.columns() == ["dose", "note"]
    c.setText("file_name")                                       # filtered out of the list, still allowed
    c.set_table(table)
    assert c.text() == "file_name"


def test_an_invalid_include_regex_is_refused_with_a_message(make):
    from cytoflowgui.widgets import ColumnCombo
    with pytest.raises(ValueError, match="Invalid include_regex"):
        ColumnCombo(include_regex="(")
    with pytest.raises(ValueError, match="Invalid include_regex"):
        make(include_regex="[a")


# ---- ColumnListEdit: several columns, typed or ticked in a dialog
@pytest.fixture
def spaced():
    return Table("pheno", ["batch", "my column", "note"], [("b1", "x", None)])


def test_names_are_split_on_separators_and_on_spaces_only_when_safe(table, spaced):
    from cytoflowgui.widgets import split_names
    assert split_names(" a, b;c\nd,a ") == ["a", "b", "c", "d"]
    assert split_names("my column") == ["my column"]                       # columns unknown: one name
    assert split_names("batch dose", table.columns) == ["batch", "dose"]    # no column holds a space
    assert split_names("batch, my dose", table.columns) == ["batch", "my dose"]   # a comma: spaces are kept
    assert split_names("my column", spaced.columns) == ["my column"]


def test_the_list_edit_offers_filtered_columns_and_marks_unknown_names(make, table):
    from cytoflowgui.widgets import ColumnListEdit
    e = ColumnListEdit(exclude=("file_name",))
    assert not e.button.isEnabled() and e.selected() == []
    e.setText("anything")
    assert e.unknown() == []                                              # no table: no check
    e.set_table(table)
    assert e.columns() == ["batch", "dose", "note"] and e.button.isEnabled()
    assert e.text() == "anything" and e.unknown() == ["anything"]
    assert "Not in the table: anything" in e.edit.toolTip() and e.edit.styleSheet()
    e.setToolTip("help")
    e.setText("BATCH, file_name")                                          # in the table, whatever the filter
    assert e.unknown() == [] and e.edit.toolTip() == "help" and not e.edit.styleSheet()
    assert e.set_selected(["Dose", "gone"]) == ["gone"] and e.selected() == ["dose", "gone"]
    numbers = ColumnListEdit(numeric_only=True, include_regex="^d|name")
    numbers.set_table(table)
    assert numbers.columns() == ["dose"]


def test_completion_is_of_the_name_being_typed(make, table):
    from cytoflowgui.widgets import ColumnListEdit
    e = ColumnListEdit()
    e.set_table(table)
    for typed, expected in (("bat", "batch"), ("note, DOS", "note, dose"), ("note;no", "note; note")):
        e.edit.setText(typed)
        e.completer.setCompletionPrefix(typed)
        assert e.completer.setCurrentRow(0)
        assert e.completer.currentCompletion() == expected        # what the field becomes


def test_the_dialog_keeps_the_order_and_filters(make, table):
    from PySide6.QtCore import Qt
    from cytoflowgui.widgets import ColumnPickDialog
    d = ColumnPickDialog(["file_name", "batch", "dose", "note"], ["note", "gone", "batch"], table)
    assert d.chosen() == ["note", "gone", "batch"]
    d.list.item(2).setCheckState(Qt.CheckState.Checked)                    # dose: added at the end
    d.list.item(1).setCheckState(Qt.CheckState.Unchecked)                  # batch: removed
    assert d.chosen() == ["note", "gone", "dose"]
    d.filter.setText("O")
    assert [d.list.item(i).text() for i in range(4) if not d.list.item(i).isHidden()] == ["dose", "note"]
    d.none_btn.click()                                                     # only the shown ones
    assert d.chosen() == ["gone"]
    d.filter.setText("")
    d.all_btn.click()
    assert d.chosen() == ["note", "gone", "batch", "file_name", "dose"] and "4 of 4" in d.info.text()   # first order


def test_choose_writes_the_ticked_columns_back(make, table, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QDialog
    from cytoflowgui.widgets import ColumnListEdit, ColumnPickDialog
    e = ColumnListEdit()
    e.set_table(table)
    e.setText("Note")

    def tick(dlg):
        dlg.list.item(1).setCheckState(Qt.CheckState.Checked)
        return QDialog.DialogCode.Accepted

    monkeypatch.setattr(ColumnPickDialog, "exec", tick)
    seen = []
    e.changed.connect(lambda: seen.append(1))
    e.choose()
    assert e.text() == "note, batch" and seen
    monkeypatch.setattr(ColumnPickDialog, "exec", lambda dlg: QDialog.DialogCode.Rejected)
    e.choose()
    assert e.text() == "note, batch"
