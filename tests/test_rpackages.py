"""R requirements with a minimum version ('pkg>=1.2.3') and R packages published on GitHub."""
import json
import shutil
import subprocess

import pytest

from cytoflowgui.manifest import read_manifest
from cytoflowgui.services import rpackages, runner
from cytoflowgui.services.rreq import combine, parse_requirement, spec_name, version_key

from helpers import make_plugin

SRC = {"cytoElements": {"github": "SamGG/cytoElements", "tag": "v0.3.0", "version": "0.3.0"}}


# ---- requirement strings
def test_parse_requirement():
    assert parse_requirement("ggplot2") == ("ggplot2", None)
    assert parse_requirement(" cytoElements >= 0.3.0 ") == ("cytoElements", "0.3.0")
    assert parse_requirement("pkg>=1.2-3") == ("pkg", "1.2-3")
    for bad in ("", "pkg>1.0", "pkg>=", "pkg>=x", "1pkg", "pkg; rm -rf", "a b"):
        with pytest.raises(ValueError):
            parse_requirement(bad)


def test_versions_compare_as_numbers_not_text():
    assert version_key("0.10.0") > version_key("0.9.0")
    assert version_key("1.2-3") == (1, 2, 3)
    assert combine(["aa>=0.9.0", "bb", "aa>=0.10.0", "bb>=2.0", "cc"]) == ["aa>=0.10.0", "bb>=2.0", "cc"]
    assert combine(["aa>=1.0", "aa"]) == ["aa>=1.0"]       # a plain mention never lowers a minimum
    assert spec_name("aa>=1.0") == "aa"


def test_manifest_reads_minimum_versions(tmp_path):
    req = '[requires]\nr = ["cytoElements>=0.3.0", "ggplot2"]\nbioc = ["flowCore>=2.0.0"]\n'
    m = read_manifest(make_plugin(tmp_path, "p", inputs=req))
    assert m.error is None
    assert m.requires_r == ["cytoElements", "ggplot2"] and m.requires_bioc == ["flowCore"]
    assert m.r_min == {"cytoElements": "0.3.0", "flowCore": "2.0.0"}
    assert m.r_specs() == ["cytoElements>=0.3.0", "ggplot2", "flowCore>=2.0.0"]


def test_manifest_refuses_a_bad_requirement(tmp_path):
    m = read_manifest(make_plugin(tmp_path, "p", inputs='[requires]\nr = ["pkg>=latest"]\n'))
    assert m.error and "Invalid R requirement" in m.error


def test_plain_requirements_are_unchanged(tmp_path):
    m = read_manifest(make_plugin(tmp_path, "p", inputs='[requires]\nr = ["jsonlite"]\n'))
    assert m.error is None and m.r_min == {} and m.r_specs() == ["jsonlite"]


# ---- the R side (needs Rscript; base packages only)
@pytest.mark.skipif(not shutil.which("Rscript"), reason="Rscript not on PATH")
def test_r_reports_missing_and_too_old_packages():
    rscript = shutil.which("Rscript")
    out = runner.missing_r_packages(rscript, ["utils", "utils>=1.0", "utils>=999.0", "nopkgxyz", "nopkgabc>=1.0"])
    assert sorted(out) == ["nopkgabc", "nopkgxyz", "utils"]        # utils only because of >=999.0
    assert runner.missing_r_packages(rscript, ["utils>=1.0", "utils"]) == []
    assert runner.missing_r_packages(rscript, ["utils>=999.0"]) == ["utils"]


# ---- sources
def test_sources_accept_only_releases(tmp_path):
    ok = rpackages.parse_sources(SRC)
    assert ok["cytoElements"].url == "https://github.com/SamGG/cytoElements/archive/refs/tags/v0.3.0.tar.gz"
    bad = {
        "branch": {"github": "o/r", "tag": "main", "version": "1.0"},
        "other host": {"github": "https://evil.example/x", "tag": "v1.0", "version": "1.0"},
        "injection": {"github": "o/r", "tag": "v1.0;rm", "version": "1.0"},
        "no tag": {"github": "o/r", "version": "1.0"},
        "not a dict": "x",
    }
    assert rpackages.parse_sources(bad) == {}


def _index(tmp_path, monkeypatch, with_sources=True):
    d = {"schema": 1, "plugins": []}
    if with_sources:
        d["r_packages"] = SRC
    f = tmp_path / "index.json"
    f.write_text(json.dumps(d), encoding="utf-8")
    monkeypatch.setenv("CYTOFLOW_PLUGINS_INDEX", f.as_uri())
    return f


def test_load_sources_keeps_a_copy_for_offline_use(tmp_path, monkeypatch):
    f = _index(tmp_path, monkeypatch)
    assert rpackages.load_sources()["cytoElements"].tag == "v0.3.0"
    f.unlink()                                                  # network gone
    assert rpackages.load_sources()["cytoElements"].tag == "v0.3.0"


def test_load_sources_without_index_or_copy_is_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("CYTOFLOW_PLUGINS_INDEX", (tmp_path / "none.json").as_uri())
    assert rpackages.load_sources() == {}


def test_an_index_without_r_packages_is_fine(tmp_path, monkeypatch):
    _index(tmp_path, monkeypatch, with_sources=False)
    assert rpackages.load_sources() == {}


# ---- what to install
def _plugins(tmp_path):
    a = read_manifest(make_plugin(tmp_path, "a", inputs='[requires]\nr = ["cytoElements>=0.3.0", "ggplot2"]\n'))
    b = read_manifest(make_plugin(tmp_path, "b", inputs='[requires]\nr = ["cytoElements>=0.2.0"]\n'))
    return [a, b]


def test_to_install_only_what_is_unmet_and_has_a_source(tmp_path, monkeypatch):
    seen = {}

    def fake_missing(rscript, specs):
        seen["specs"] = specs
        return ["cytoElements", "ggplot2"]            # ggplot2 is missing too, but it is a CRAN package

    monkeypatch.setattr(rpackages, "missing_r_packages", fake_missing)
    todo = rpackages.to_install("Rscript", _plugins(tmp_path), rpackages.parse_sources(SRC))
    assert seen["specs"] == ["cytoElements>=0.3.0", "ggplot2"]       # the highest minimum of the plugins
    assert [s.name for s in todo] == ["cytoElements"]


def test_nothing_to_install_when_the_minimum_is_met(tmp_path, monkeypatch):
    monkeypatch.setattr(rpackages, "missing_r_packages", lambda r, s: [])
    assert rpackages.to_install("Rscript", _plugins(tmp_path), rpackages.parse_sources(SRC)) == []


def test_plugins_with_an_error_do_not_ask_for_packages(tmp_path, monkeypatch):
    bad = read_manifest(make_plugin(tmp_path, "bad", inputs='[requires]\nr = ["cytoElements>=9.0"]\n'))
    bad.error = "broken"
    seen = []
    monkeypatch.setattr(rpackages, "missing_r_packages", lambda r, s: seen.append(s) or [])
    assert rpackages.to_install("Rscript", [bad], rpackages.parse_sources(SRC)) == []
    assert seen == [[]]


def test_install_runs_rscript_with_the_tag_archive(tmp_path, monkeypatch):
    calls, lines = [], []

    class FakeProc:
        stdout = iter([b"installing...\n", b"done\n"])

        def wait(self):
            return 0

    def fake_popen(cmd, **kw):
        calls.append(cmd)
        return FakeProc()

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    src = rpackages.parse_sources(SRC)["cytoElements"]
    out = rpackages.install_sources("Rscript", [src], lines.append)
    assert out == [(src, True)]
    cmd = calls[0]
    assert cmd[0] == "Rscript" and cmd[1] == "-e" and cmd[3:] == [src.url, "cytoElements", "0.3.0"]
    assert "install_url" in cmd[2] and "main" not in cmd[2]
    assert "quit(status=1)" in cmd[2]                  # R exits 0 when a package fails to load: checked
    assert "done" in lines


def test_a_failed_install_is_reported(tmp_path, monkeypatch):
    class FakeProc:
        stdout = iter([b"error\n"])

        def wait(self):
            return 1

    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: FakeProc())
    src = rpackages.parse_sources(SRC)["cytoElements"]
    assert rpackages.install_sources("Rscript", [src], lambda s: None) == [(src, False)]


def test_ensure_without_r_is_a_message_not_an_error(tmp_path):
    lines = []
    assert rpackages.ensure_for_plugins(None, [], lines.append) == []
    assert lines and "Check setup" in lines[0]


# ---- make_index (plugins repo tool)
def _run_make_index(tmp_path, plugin_req, sources):
    import sys
    from pathlib import Path
    tool = Path(__file__).parents[2] / "cytoflowplugins" / "tools" / "make_index.py"
    plugins = tmp_path / "plugins"
    make_plugin(plugins, "demo", inputs=plugin_req)
    (tmp_path / "r.json").write_text(json.dumps(sources), encoding="utf-8")
    return subprocess.run([sys.executable, "-I", str(tool), "--base-url", "https://github.com/o/r/releases/download/t",
                           "--plugins", str(plugins), "--dist", str(tmp_path / "dist"),
                           "--index", str(tmp_path / "index.json"), "--r-packages", str(tmp_path / "r.json")],
                          capture_output=True, text=True)


def test_make_index_publishes_the_sources(tmp_path):
    r = _run_make_index(tmp_path, '[requires]\nr = ["cytoElements>=0.3.0"]\n', SRC)
    assert r.returncode == 0, r.stderr
    assert json.loads((tmp_path / "index.json").read_text(encoding="utf-8"))["r_packages"] == SRC


def test_make_index_refuses_a_minimum_the_source_cannot_satisfy(tmp_path):
    r = _run_make_index(tmp_path, '[requires]\nr = ["cytoElements>=0.4.0"]\n', SRC)
    assert r.returncode != 0 and "release a newer tag" in r.stderr
    assert not (tmp_path / "index.json").exists()


def test_make_index_refuses_a_branch(tmp_path):
    bad = {"cytoElements": {"github": "SamGG/cytoElements", "tag": "main", "version": "0.3.0"}}
    r = _run_make_index(tmp_path, '[requires]\nr = ["cytoElements"]\n', bad)
    assert r.returncode != 0 and "not a branch" in r.stderr
