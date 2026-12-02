"""R packages that are neither on CRAN nor on Bioconductor (cytoElements): where to get them, and the
install of a tagged release from GitHub. No widgets.

The plugins index (index.json) may hold  "r_packages": {"cytoElements": {"github": "owner/repo",
"tag": "v0.3.0", "version": "0.3.0"}}.  A plugin asks for a minimum version in its own plugin.toml
(`r = ["cytoElements>=0.3.0"]`); the source is used only when that minimum is not met, so an installed
package that is recent enough is never replaced. Only release tags are accepted (never a branch).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from typing import Callable

from . import updater
from .rreq import combine, spec_name
from .runner import missing_r_packages
from .settings import data_dir

_REPO = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9][A-Za-z0-9._-]*$")
_TAG = re.compile(r"^v?\d+(?:[.-]\d+)*$")                 # v0.3.0, 1.2.0: a release, not a branch name
_VERSION = re.compile(r"^\d+(?:[.-]\d+)*$")
CACHE_FILE = "r_sources.json"

# Installs go to the user's R library. install_url downloads the tag archive from github.com (no API,
# no rate limit); the Bioconductor repositories are set so that the dependencies resolve.
GITHUB_EXPR = (
    "l<-Sys.getenv('R_LIBS_USER');dir.create(l,recursive=TRUE,showWarnings=FALSE);.libPaths(c(l,.libPaths()));"
    "invisible(lapply(c('remotes','BiocManager'),function(p)if(!requireNamespace(p,quietly=TRUE))"
    "install.packages(p,lib=l,repos='https://cloud.r-project.org')));"
    "options(repos=BiocManager::repositories());"
    "remotes::install_url(commandArgs(TRUE)[1],upgrade='never',lib=l);"
    # R only warns when a package fails to build or load: check the result (name, version = arguments 2, 3)
    "if(!(requireNamespace(commandArgs(TRUE)[2],quietly=TRUE)&&"
    "packageVersion(commandArgs(TRUE)[2])>=commandArgs(TRUE)[3]))quit(status=1)"
)


@dataclass(frozen=True)
class RSource:
    name: str
    github: str       # "owner/repo"
    tag: str          # release tag, e.g. "v0.3.0"
    version: str      # the package version of that tag (DESCRIPTION)

    @property
    def url(self) -> str:
        return f"https://github.com/{self.github}/archive/refs/tags/{self.tag}.tar.gz"


def parse_sources(entries: dict) -> dict[str, RSource]:
    """Valid entries of the index's r_packages table; the others are ignored."""
    out: dict[str, RSource] = {}
    for name, e in (entries or {}).items():
        try:
            repo, tag, version = str(e["github"]), str(e["tag"]), str(e["version"])
            if _REPO.match(repo) and _TAG.match(tag) and _VERSION.match(version):
                out[str(name)] = RSource(str(name), repo, tag, version)
        except (KeyError, TypeError):
            continue
    return out


def load_sources(url: str | None = None) -> dict[str, RSource]:
    """Read the sources from the plugins index and keep a copy for offline use; without network, the
    last copy is used. Blocking: call it from a worker thread."""
    cache = data_dir() / "cache" / CACHE_FILE
    try:
        entries = updater.fetch_json(url or updater.plugins_index_url()).get("r_packages", {})
        cache.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache.with_name(cache.name + ".tmp")
        tmp.write_text(json.dumps(entries, indent=2), encoding="utf-8")
        os.replace(tmp, cache)
        return parse_sources(entries)
    except Exception:  # noqa: BLE001
        try:
            return parse_sources(json.loads(cache.read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001
            return {}


def to_install(rscript: str, manifests, sources: dict[str, RSource]) -> list[RSource]:
    """Sources to install: packages that a usable plugin needs (with its minimum version), that are
    missing or too old, and that have a published source."""
    specs = combine([s for m in manifests if not m.error for s in m.r_specs()])
    unmet = set(missing_r_packages(rscript, specs))
    return [sources[spec_name(s)] for s in specs if spec_name(s) in unmet and spec_name(s) in sources]


def github_args(src: RSource) -> list[str]:
    """Arguments of Rscript for the install of one source."""
    return ["-e", GITHUB_EXPR, src.url, src.name, src.version]


def install_sources(rscript: str, sources: list[RSource], log: Callable[[str], None]) -> list[tuple[RSource, bool]]:
    """Install each source with Rscript, streaming R's output to log. Blocking (worker thread)."""
    results = []
    for src in sources:
        log(f"Installing {src.name} {src.version} ({src.tag}) from GitHub…")
        ok = False
        try:
            p = subprocess.Popen([rscript, *github_args(src)], stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                 creationflags=0x08000000 if sys.platform == "win32" else 0)
            for line in p.stdout:
                log(line.decode("utf-8", "replace").rstrip())
            ok = p.wait() == 0
        except OSError as e:
            log(f"Cannot start R: {e}")
        results.append((src, ok))
    return results


def ensure_for_plugins(rscript: str | None, manifests, log: Callable[[str], None]) -> list[tuple[RSource, bool]]:
    """After a plugin update: install the GitHub packages that the plugins now need. Blocking."""
    if not rscript:
        log("R was not found: open ? > Check setup… to install the R packages.")
        return []
    sources = load_sources()
    todo = to_install(rscript, manifests, sources)
    return install_sources(rscript, todo, log) if todo else []
