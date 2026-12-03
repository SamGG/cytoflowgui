import json
import os
import socket
import subprocess
import sys

import pytest

from cytoflowgui.services import workspace as W


def test_create_open_close(tmp_path):
    root = tmp_path / "proj"
    ws = W.Workspace.create(root, name="My project")
    assert W.Workspace.is_workspace(root) and ws.name == "My project"
    assert W.Workspace.peek_name(root) == "My project"
    with pytest.raises(W.WorkspaceError):
        W.Workspace.create(root)
    ws = W.Workspace.open(root)
    lock = json.loads((root / ".cytoflow" / "lock.json").read_text())
    assert lock["pid"] == os.getpid() and lock["host"] == socket.gethostname()
    ws.close()
    assert not (root / ".cytoflow" / "lock.json").exists()


def test_open_not_a_workspace(tmp_path):
    with pytest.raises(W.WorkspaceError):
        W.Workspace.open(tmp_path)


def test_live_lock_is_refused_then_readonly(tmp_path):
    W.Workspace.create(tmp_path / "p")
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        info = W.LockInfo(socket.gethostname(), other.pid, "bob", "2026-11-23T10:00:00Z", "0.5.0")
        (tmp_path / "p" / ".cytoflow" / "lock.json").write_text(json.dumps(info.__dict__))
        with pytest.raises(W.WorkspaceLocked) as e:
            W.Workspace.open(tmp_path / "p")
        assert not e.value.remote and e.value.info.pid == other.pid
        ro = W.Workspace.open(tmp_path / "p", read_only=True)       # allowed, takes no lock
        assert ro.read_only
        ro.close()
        assert json.loads((tmp_path / "p" / ".cytoflow" / "lock.json").read_text())["pid"] == other.pid
    finally:
        other.kill()


def test_stale_lock_of_a_dead_process_is_taken(tmp_path):
    W.Workspace.create(tmp_path / "p")
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    info = W.LockInfo(socket.gethostname(), dead.pid, "bob", "2026-11-23T10:00:00Z", "0.5.0")
    (tmp_path / "p" / ".cytoflow" / "lock.json").write_text(json.dumps(info.__dict__))
    ws = W.Workspace.open(tmp_path / "p")
    assert ws.read_lock().pid == os.getpid()
    ws.close()


def test_lock_from_another_computer_needs_take_over(tmp_path):
    W.Workspace.create(tmp_path / "p")
    info = W.LockInfo("OTHER-PC", 1234, "alice", "2026-11-23T10:00:00Z", "0.5.0")
    (tmp_path / "p" / ".cytoflow" / "lock.json").write_text(json.dumps(info.__dict__))
    with pytest.raises(W.WorkspaceLocked) as e:
        W.Workspace.open(tmp_path / "p")
    assert e.value.remote
    ws = W.Workspace.open(tmp_path / "p", take_over=True)
    assert ws.read_lock().host == socket.gethostname()
    ws.close()


def test_close_does_not_remove_a_foreign_lock(tmp_path):
    ws = W.Workspace.create(tmp_path / "p")
    ws = W.Workspace.open(tmp_path / "p")
    (tmp_path / "p" / ".cytoflow" / "lock.json").write_text(
        json.dumps(W.LockInfo("OTHER-PC", 1, "x", "t", "v").__dict__))
    ws.close()
    assert (tmp_path / "p" / ".cytoflow" / "lock.json").exists()


def test_pid_alive():
    assert W.pid_alive(os.getpid()) and not W.pid_alive(0) and not W.pid_alive(-5)


def test_recent_list(tmp_path):
    dirs = [tmp_path / f"w{i}" for i in range(12)]
    for d in dirs:
        d.mkdir()
        W.remember_workspace(d)
    recent = W.recent_workspaces()
    assert len(recent) == W.MAX_RECENT and recent[0] == str(dirs[-1].resolve())
    W.remember_workspace(dirs[5])                                  # moves to the top, no duplicate
    assert W.recent_workspaces()[0] == str(dirs[5].resolve())
    assert len(set(W.recent_workspaces())) == len(W.recent_workspaces())
    assert W.last_workspace() == str(dirs[5].resolve())
    W.forget_workspace(dirs[5])
    assert str(dirs[5].resolve()) not in W.recent_workspaces()
    W.clear_recent()
    assert W.recent_workspaces() == []


# ---- what the plugins remember in a workspace
def test_remembered_values_are_kept_in_the_workspace(tmp_path):
    ws = W.Workspace.create(tmp_path / "w")
    assert ws.remembered("columns/batch") == "" and ws.remembered("columns/batch", "x") == "x"
    ws.remember("columns/batch", "run")
    ws.remember("columns/condition", "group")
    assert ws.remembered("columns/batch") == "run"
    again = W.Workspace.open(tmp_path / "w", take_over=True)
    assert again.remembered("columns/condition") == "group"           # kept on disk, per workspace
    again.remember("columns/batch", "")                                # an empty text forgets the key
    assert again.remembered("columns/batch") == "" and again.remembered("columns/condition") == "group"
    assert not list((tmp_path / "w" / ".cytoflow").glob("*.tmp"))
    again.close()
    other = W.Workspace.create(tmp_path / "w2")
    assert other.remembered("columns/condition") == ""                 # another workspace knows nothing


def test_a_corrupt_memory_file_is_ignored_and_replaced(tmp_path):
    ws = W.Workspace.create(tmp_path / "w")
    mem = tmp_path / "w" / ".cytoflow" / "memory.json"
    for bad in ("not json", "[1, 2]", '{"columns/batch": 3}'):
        mem.write_text(bad, encoding="utf-8")
        assert ws.remembered("columns/batch") == ""
    ws.remember("columns/batch", "run")
    assert json.loads(mem.read_text(encoding="utf-8")) == {"columns/batch": "run"}


def test_nothing_is_remembered_in_a_read_only_workspace(tmp_path):
    W.Workspace.create(tmp_path / "w").close()
    ro = W.Workspace.open(tmp_path / "w", read_only=True)
    ro.remember("columns/batch", "run")
    assert not (tmp_path / "w" / ".cytoflow" / "memory.json").exists()
