"""API keys: where they come from, which process gets them, what stays out of files, and the AI tab."""
import io
import os
import sys
import urllib.error
import urllib.request

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QCoreApplication, QEventLoop, QObject, QTimer, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication, QLineEdit, QMessageBox  # noqa: E402

from cytoflowgui.manifest import read_manifest  # noqa: E402
from cytoflowgui.services import apikeys, claude  # noqa: E402
from cytoflowgui.services.apikeys import ANTHROPIC, Masker, find_key, save_key, saved_key  # noqa: E402
from cytoflowgui.services.runmanager import RunError, RunManager  # noqa: E402
from cytoflowgui.services.runner import RScriptRunner  # noqa: E402
from cytoflowgui.services.settings import settings  # noqa: E402
from cytoflowgui.services.workspace import Workspace  # noqa: E402
from cytoflowgui.widgets import PreferencesDialog  # noqa: E402

from helpers import make_plugin  # noqa: E402

KEY = "sk-ant-test-0123456789abcdef"
ASKS = '[requires]\nsecrets = ["ANTHROPIC_API_KEY"]\n'


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


class FakeRunner(QObject):
    output = Signal(str)
    finished = Signal(int)
    made: list = []

    def __init__(self, parent=None):
        super().__init__(parent)
        self.environment = None
        FakeRunner.made.append(self)

    def start(self, *args):
        pass


def test_the_saved_key_comes_before_the_environment(monkeypatch, fake_keyring):
    assert find_key(ANTHROPIC) == ("", "")
    monkeypatch.setenv(ANTHROPIC, "from-env")
    assert find_key(ANTHROPIC) == ("from-env", apikeys.ENVIRONMENT)
    save_key(ANTHROPIC, f"  {KEY} ")
    assert find_key(ANTHROPIC) == (KEY, apikeys.SAVED)
    apikeys.delete_key(ANTHROPIC)
    apikeys.delete_key(ANTHROPIC)       # nothing left: no error
    assert find_key(ANTHROPIC)[1] == apikeys.ENVIRONMENT


def test_a_broken_credential_store(monkeypatch):
    def broken():
        raise RuntimeError("no backend")
    monkeypatch.setattr(apikeys, "_backend", broken)
    monkeypatch.setenv(ANTHROPIC, "from-env")
    assert find_key(ANTHROPIC)[0] == "from-env"
    with pytest.raises(apikeys.KeyStoreError):
        save_key(ANTHROPIC, KEY)


@pytest.mark.parametrize("size", [1, 3, 7, 100])
def test_a_key_is_masked_even_in_pieces(size):
    text = f"before {KEY} between {KEY}\nafter sk-ant"
    m = Masker([KEY])
    out = "".join(m.feed(text[i:i + size]) for i in range(0, len(text), size)) + m.flush()
    assert out == "before ******** between ********\nafter sk-ant"


def test_manifest_secrets(tmp_path):
    assert read_manifest(make_plugin(tmp_path, "a", ASKS)).requires_secrets == [ANTHROPIC]
    assert read_manifest(make_plugin(tmp_path, "b")).requires_secrets == []
    bad = read_manifest(make_plugin(tmp_path, "c", '[requires]\nsecrets = ["OTHER"]\n'))
    assert "unknown OTHER" in bad.error


def test_only_the_plugins_that_ask_get_the_key_and_no_file_holds_it(app, tmp_path):
    asks = read_manifest(make_plugin(tmp_path / "p", "asks", ASKS))
    other = read_manifest(make_plugin(tmp_path / "p", "other"))
    runs = RunManager()
    runs.runner_factory = FakeRunner
    FakeRunner.made = []
    ws = Workspace.create(tmp_path / "ws", "ws")
    runs.set_workspace(ws)
    with pytest.raises(RunError, match="Preferences > AI"):
        runs.start("Rscript", asks, {})
    assert not runs.registry.steps and not FakeRunner.made      # refused before anything is made

    save_key(ANTHROPIC, KEY)
    seen = []
    runs.run_output.connect(lambda sid, text: seen.append(text))
    step = runs.start("Rscript", asks, {})
    runs.start("Rscript", other, {})
    with_key, without = FakeRunner.made
    assert with_key.environment == {ANTHROPIC: KEY} and without.environment == {}
    with_key.output.emit(f"the key is {KEY[:10]}")
    with_key.output.emit(f"{KEY[10:]} !\n")
    with_key.finished.emit(0)
    without.finished.emit(0)
    runs.flush_now()
    assert "".join(seen) == "the key is ******** !\n"
    for path in ws.root.rglob("*"):
        if path.is_file():
            assert KEY.encode() not in path.read_bytes(), path
    assert "********" in (runs.registry.step_dir(step) / "console.log").read_text(encoding="utf-8")


def test_the_process_receives_the_variable(app):
    runner = RScriptRunner()
    runner.environment = {ANTHROPIC: KEY}
    out, loop = [], QEventLoop()
    runner.output.connect(out.append)
    runner.finished.connect(lambda code: loop.quit())
    # Python stands for Rscript: only the environment matters here
    runner.start_args(sys.executable, ["-c", f"import os; print(os.environ['{ANTHROPIC}'], 'PATH' in os.environ)"])
    QTimer.singleShot(20000, loop.quit)
    loop.exec()
    assert "".join(out).split() == [KEY, "True"]
    assert ANTHROPIC not in os.environ


def _wait(section):
    for _ in range(1000):
        if section._check is None:
            return
        section._check.wait(10)
        QCoreApplication.processEvents()
    raise AssertionError("the test of the key does not end")


def test_ai_tab_saves_tests_and_removes(app, monkeypatch):
    tested = []
    monkeypatch.setattr(claude, "check_key", lambda key: (tested.append(key) or (True, "The key works.")))
    d = PreferencesDialog()
    s = d.claude
    assert d.tabs.tabText(3) == "AI" and d.tabs.widget(3).isAncestorOf(s)
    assert s.key.echoMode() == QLineEdit.EchoMode.Password
    assert s.status.text() == "no key" and not s.test.isEnabled() and not s.remove.isEnabled()
    s.key.setText(KEY)
    s.start_test()
    _wait(s)
    assert tested == [KEY] and "works" in s.result.text() and saved_key(ANTHROPIC) == ""
    d._save()
    assert saved_key(ANTHROPIC) == KEY
    settings().sync()
    from cytoflowgui.services.settings import data_dir
    for path in data_dir().rglob("*.ini"):
        assert KEY not in path.read_text(encoding="utf-8")

    d = PreferencesDialog()
    assert d.claude.key.text() == "" and d.claude.status.text() == "the saved key"
    d._save()                                    # an empty field keeps the saved key
    assert saved_key(ANTHROPIC) == KEY
    d = PreferencesDialog()
    d.claude.remove.click()
    assert saved_key(ANTHROPIC) == KEY           # not before OK
    d.reject()
    d = PreferencesDialog()
    d.claude.remove.click()
    d._save()
    assert saved_key(ANTHROPIC) == ""


def test_ai_tab_stays_open_when_the_key_cannot_be_saved(app, monkeypatch, fake_keyring):
    def refuse(*args):
        raise OSError("locked")
    monkeypatch.setattr(fake_keyring, "set_password", refuse)
    warned = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: warned.append(a[2]))
    d = PreferencesDialog()
    d.claude.key.setText(KEY)
    d._save()
    assert warned and KEY not in warned[0] and d.result() == 0


@pytest.mark.parametrize("status, body, expected", [
    (200, b'{"data": []}', "works"),
    (200, b"<html>portal</html>", "not the one of the Claude API"),
    (200, b"[]", "not the one of the Claude API"),
    (401, b"{}", "refused"),
    (403, b"{}", "not allowed"),
    (302, b"", "redirects"),
    (529, b'{"error": {"message": "Overloaded ' + KEY.encode() + b'"}}', "(529): Overloaded ********"),
    (None, b"", "cannot be reached")])
def test_check_key_messages(monkeypatch, status, body, expected):
    """No network: the sending of the request is replaced."""
    sent = []

    def fake_open(request):
        sent.append(request)
        if status is None:
            raise urllib.error.URLError("no route")
        if status != 200:
            raise urllib.error.HTTPError(request.full_url, status, "reason", {}, io.BytesIO(body))
        return io.BytesIO(body)

    monkeypatch.delenv(claude.BASE_URL_ENV, raising=False)
    monkeypatch.setattr(claude, "_open", fake_open)
    ok, message = claude.check_key(KEY)
    assert ok is (expected == "works") and expected in message and KEY not in message
    assert sent[0].full_url == "https://api.anthropic.com/v1/models?limit=1"
    assert sent[0].get_header("X-api-key") == KEY and sent[0].get_header("Anthropic-version")


def test_check_key_sends_nothing_without_key_or_https(monkeypatch):
    monkeypatch.setattr(claude, "_open", lambda request: pytest.fail("a request was sent"))
    assert claude.check_key("  ") == (False, "No key to test.")
    monkeypatch.setenv(claude.BASE_URL_ENV, "http://gateway.example")
    assert "https://" in claude.check_key(KEY)[1]


def test_a_redirect_is_not_followed():
    handler = claude._NoRedirect()
    request = urllib.request.Request("https://api.anthropic.com/v1/models", headers={"x-api-key": KEY})
    assert handler.redirect_request(request, None, 302, "Found", {}, "https://elsewhere.example") is None


def test_an_error_text_with_the_key_is_not_shown(monkeypatch):
    def fail(request):
        raise ValueError(f"Invalid header value {KEY!r}")
    monkeypatch.delenv(claude.BASE_URL_ENV, raising=False)
    monkeypatch.setattr(claude, "_open", fail)
    ok, message = claude.check_key(KEY)
    assert not ok and "ValueError" in message and KEY not in message
