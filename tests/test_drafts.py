"""Drafts: copies of a file edited by hand, kept in the hidden folder of the workspace. No Qt, no R."""
import pytest

from cytoflowgui.services import drafts as dr
from cytoflowgui.services.drafts import DraftError, Drafts
from cytoflowgui.services.steps import StepRegistry
from cytoflowgui.services.workspace import Workspace


@pytest.fixture
def ws(tmp_path):
    Workspace.create(tmp_path / "ws")
    w = Workspace.open(tmp_path / "ws")
    yield w
    w.close()


@pytest.fixture
def original(tmp_path):
    f = tmp_path / "creation" / "demo-meta.xlsx"
    f.parent.mkdir()
    f.write_bytes(b"original")
    return f


def test_drafts_live_in_the_hidden_folder_of_the_workspace(ws, original):
    d = Drafts(ws, "flowbunch_validate").create("AAAAAAA", "draft1", original, "AAAAAAA")
    assert d.path == ws.root / ".cytoflow" / "drafts" / "flowbunch_validate" / "AAAAAAA" / "draft1" / "demo-meta.xlsx"
    assert d.path.read_bytes() == b"original" and d.source == str(original.resolve())
    assert (d.folder / "draft.json").is_file()


def test_two_drafts_of_one_origin_are_independent(ws, original):
    ds = Drafts(ws, "p")
    a, b = ds.create("K", "by_date", original), ds.create("K", "by_operator", original)
    a.path.write_bytes(b"edited a")
    assert b.path.read_bytes() == b"original" and original.read_bytes() == b"original"
    assert [d.name for d in ds.list("K")] == ["by_date", "by_operator"]
    assert ds.list("other") == []
    assert ds.next_name("K") == "draft1"
    ds.create("K", "draft1", original)
    assert ds.next_name("K") == "draft2"


def test_names_are_checked(ws, original):
    ds = Drafts(ws, "p")
    for bad in ("", "a b", "../x", ".hidden", "x" * 41, "con", "nul.txt", "a/b", "end."):
        assert dr.check_name(bad), bad
        with pytest.raises(DraftError):
            ds.create("K", bad, original)
    assert dr.check_name("batch_A-1.v2") is None
    ds.create("K", "Draft", original)
    with pytest.raises(DraftError, match="already exists"):
        ds.create("K", "draft", original)                          # Windows folders ignore the case


def test_a_missing_original_gives_no_draft(ws, tmp_path):
    ds = Drafts(ws, "p")
    with pytest.raises(DraftError, match="not found"):
        ds.create("K", "d", tmp_path / "nope.xlsx")
    assert ds.list("K") == [] and not (ds.root / "K" / "d").exists()


def test_source_key(tmp_path):
    assert dr.source_key("ABCDEFG", tmp_path) == "ABCDEFG"
    key = dr.source_key("", tmp_path / "my data (2)")
    assert key == "external_my_data_2" and dr.NAME_RE.match(key[:40])


def test_source_changed(ws, original):
    ds = Drafts(ws, "p")
    d = ds.create("K", "d", original)
    assert not ds.source_changed(d)
    original.write_bytes(b"original, changed")
    assert ds.source_changed(d)
    original.unlink()
    assert ds.source_changed(d)


def test_restart_keeps_the_edited_copy_in_backup(ws, original):
    ds = Drafts(ws, "p")
    d = ds.create("K", "d", original, "AAAAAAA")
    d.path.write_bytes(b"my edits")
    original.write_bytes(b"new original")
    d2 = ds.restart(d)
    assert d2.path.read_bytes() == b"new original" and not ds.source_changed(d2)
    assert d2.created_at == d.created_at and d2.source_step == "AAAAAAA"
    saved = list((d.folder / "backup").iterdir())
    assert len(saved) == 1 and saved[0].read_bytes() == b"my edits" and saved[0].suffix == ".xlsx"
    ds.restart(d2)                                               # twice in the same second: no clash
    assert len(list((d.folder / "backup").iterdir())) == 2


def test_delete_removes_the_draft_and_the_empty_origin_folder(ws, original):
    ds = Drafts(ws, "p")
    a, b = ds.create("K", "a", original), ds.create("K", "b", original)
    ds.delete(a)
    assert not a.folder.exists() and b.folder.exists()
    ds.delete(b)
    assert not (ds.root / "K").exists()
    with pytest.raises(DraftError, match="Not a draft"):
        ds.delete(dr.Draft("x", ws.root, "f", "s"))              # never outside the drafts folder
    assert ws.root.exists()


def test_a_read_only_workspace_can_list_but_not_change(ws, original, tmp_path):
    d = Drafts(ws, "p").create("K", "d", original)
    ws.close()
    ro = Workspace.open(ws.root, read_only=True)
    ds = Drafts(ro, "p")
    assert [x.name for x in ds.list("K")] == ["d"]
    for call in (lambda: ds.create("K", "e", original), lambda: ds.restart(d), lambda: ds.delete(d)):
        with pytest.raises(DraftError, match="read-only"):
            call()
    assert d.folder.exists()


def test_steps_that_used_a_draft_are_found(ws, original):
    ds = Drafts(ws, "p")
    d, other = ds.create("K", "d", original), ds.create("K", "d2", original)
    reg = StepRegistry(ws)
    rel = ds.relative(d)
    assert rel == ".cytoflow/drafts/p/K/d"
    s1 = reg.create("p", "1.0.0", "", "", {}, input_files=[{"param": "meta_file", "rel": f"{rel}/demo-meta.xlsx"}])
    reg.create("p", "1.0.0", "", "", {}, input_files=[{"param": "meta_file", "rel": f"{ds.relative(other)}/x.xlsx"}])
    reg.create("p", "1.0.0", "", "", {})
    assert ds.users(d, reg) == [s1.id]                           # "d" does not match "d2"


def test_a_file_in_a_draft_is_an_input_inside_the_workspace_with_no_step(ws, original):
    from cytoflowgui.services.lineage import resolve_input
    d = Drafts(ws, "p").create("K", "d", original)
    ref = resolve_input(ws.root, StepRegistry(ws), "meta_file", str(d.path))
    assert ref.inside and ref.rel == ".cytoflow/drafts/p/K/d/demo-meta.xlsx"
    assert not ref.step and not ref.orphan
    # Repair registry does not adopt the hidden folder, and does not touch the draft
    assert StepRegistry(ws).repair(set())["adopted"] == []
    assert d.path.read_bytes() == b"original"
