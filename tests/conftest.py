import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    """Settings and data folder in a temporary place, never the real ones."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "xdg"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "xdg"))
    # On Windows, platformdirs asks the OS (not LOCALAPPDATA) unless this override is set
    monkeypatch.setenv("WIN_PD_OVERRIDE_LOCAL_APPDATA", str(tmp_path / "xdg"))
    monkeypatch.setenv("CYTOFLOW_PLUGINS_DIR", str(tmp_path / "plugins"))
    monkeypatch.delenv("RSCRIPT_PATH", raising=False)    # set by the IDE terminal; tests opt in
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)


class FakeKeyring:
    """The part of `keyring` used by the application, in memory."""

    def __init__(self):
        self.store = {}

    def get_password(self, service, name):
        return self.store.get((service, name))

    def set_password(self, service, name, value):
        self.store[service, name] = value

    def delete_password(self, service, name):
        del self.store[service, name]


@pytest.fixture(autouse=True)
def fake_keyring(monkeypatch):
    """Never the real credential store of the user."""
    from cytoflowgui.services import apikeys
    fake = FakeKeyring()
    monkeypatch.setattr(apikeys, "_backend", lambda: fake)
    return fake
