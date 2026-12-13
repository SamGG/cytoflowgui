"""plugin.toml parsing and validation."""
from __future__ import annotations

import importlib.metadata as md
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from packaging.version import Version

from . import API_VERSION, __version__
from .services.apikeys import SECRETS
from .services.rreq import make_spec, parse_requirement, version_key

INPUT_KINDS = ("fcs", "rds", "table", "flowbunch", "any")
REQUIRED = ("id", "name", "category", "tooltip", "version", "api_version", "entry", "rmd")


@dataclass
class InputSpec:
    """An input file of a tool, declared in plugin.toml ([[inputs]]).
    kind: fcs | rds | table | flowbunch | any (for a folder: the kind of files it holds). folder: the
    parameter is a folder, not a file. lineage: the file is normally produced by another step, so the
    tool offers 'From step…' and warns when that step failed or is still running.
    flowbunch: the folder of a flowBunch made by a step (always a folder); its field has no Browse button
    and 'From step…' lists only the folders holding a flowBunch."""
    param: str
    kind: str = "any"
    lineage: bool = False
    label: str = ""
    folder: bool = False


@dataclass
class Manifest:
    dir: Path
    id: str
    name: str
    category: str = "Other"
    tooltip: str = ""
    version: str = "0.0.0"
    api_version: int = 0
    entry: str = ""          # "gui.py:ClassName"
    rmd: str = ""
    help: str = ""
    requires_r: list[str] = field(default_factory=list)      # CRAN (names, without the version)
    requires_bioc: list[str] = field(default_factory=list)   # Bioconductor (names)
    r_min: dict[str, str] = field(default_factory=dict)      # minimum version asked by "pkg>=1.2.3"
    requires_python: list[str] = field(default_factory=list)
    requires_secrets: list[str] = field(default_factory=list)  # API keys set for its R process
    min_app: str = "0.0.0"
    inputs: list[InputSpec] = field(default_factory=list)
    interactive_app: str = ""  # folder of a Shiny app (app.R) run before the script, see [interactive]
    interactive_python: str = ""   # or: a Python file run with the app's Python, before the script
    interactive_prepare: str = ""  # optional R file run before the interactive stage
    order: int | None = None  # place in its category menu (lower first); None: after the numbered ones
    user: bool = False       # created by the user (Create a plugin): updates never replace it
    error: str | None = None  # set when the plugin cannot be used

    @property
    def interactive(self) -> bool:
        return bool(self.interactive_app or self.interactive_python)

    def r_specs(self) -> list[str]:
        """The R requirements as 'pkg' or 'pkg>=1.2.3' (CRAN and Bioconductor), for the checks."""
        return [make_spec(n, self.r_min.get(n)) for n in [*self.requires_r, *self.requires_bioc]]


def _inside(folder: Path, *parts: str) -> bool:
    """The file exists and stays inside the plugin folder (no '..', no absolute path)."""
    try:
        target = folder.joinpath(*parts).resolve()
        return target.is_file() and target.is_relative_to(folder.resolve())
    except (OSError, ValueError):
        return False


def read_manifest(folder: Path) -> Manifest:
    m = Manifest(dir=folder, id=folder.name, name=folder.name)
    try:
        with open(folder / "plugin.toml", "rb") as f:
            d = tomllib.load(f)
    except Exception as e:  # noqa: BLE001
        m.error = f"Cannot read plugin.toml: {e}"
        return m

    missing = [k for k in REQUIRED if k not in d]
    if missing:
        m.error = f"plugin.toml lacks: {', '.join(missing)}"
        return m

    req = d.get("requires", {})
    m.id, m.name, m.category = d["id"], d["name"], d["category"]
    m.tooltip, m.version, m.api_version = d["tooltip"], d["version"], int(d["api_version"])
    m.entry, m.rmd, m.help = d["entry"], d["rmd"], d.get("help", "")
    try:
        for key, names in (("r", m.requires_r), ("bioc", m.requires_bioc)):
            for raw in req.get(key, []):
                name, minimum = parse_requirement(raw)
                names.append(name)
                if minimum and (name not in m.r_min or version_key(minimum) > version_key(m.r_min[name])):
                    m.r_min[name] = minimum
    except ValueError as e:
        m.error = f"[requires] {e}"
        return m
    m.requires_python = list(req.get("python", []))
    m.min_app = req.get("app", "0.0.0")
    m.requires_secrets = list(req.get("secrets", []))
    unknown = [s for s in m.requires_secrets if s not in SECRETS]
    if unknown:
        m.error = f"[requires] secrets: unknown {', '.join(map(str, unknown))} (known: {', '.join(SECRETS)})"
        return m
    m.user = d.get("user") is True
    if "order" in d:
        if isinstance(d["order"], bool) or not isinstance(d["order"], int):
            m.error = "order must be a whole number"
            return m
        m.order = d["order"]
    if "interactive" in d:
        section = d["interactive"] if isinstance(d["interactive"], dict) else {}
        values = {}
        for key in ("app", "python", "prepare"):
            value = section.get(key)
            if value is not None and (not isinstance(value, str) or not value.strip()):
                m.error = f"[interactive] {key} must be a non-empty text"
                return m
            values[key] = value.strip() if value else ""
        if bool(values["app"]) == bool(values["python"]):
            m.error = ("[interactive] needs either app = \"<folder holding app.R>\" or "
                       "python = \"<file.py>\"")
            return m
        m.interactive_app, m.interactive_python = values["app"], values["python"]
        m.interactive_prepare = values["prepare"]
        if m.interactive_app and "shiny" not in m.requires_r:   # the core needs it to start the app
            m.requires_r.append("shiny")
    for item in d.get("inputs", []):
        if "param" not in item:
            m.error = "An [[inputs]] entry lacks 'param'"
            return m
        spec = InputSpec(str(item["param"]), str(item.get("kind", "any")).lower(),
                         bool(item.get("lineage", False)), str(item.get("label", "")),
                         bool(item.get("folder", False)))
        if spec.kind not in INPUT_KINDS:
            m.error = f"Input '{spec.param}': kind must be one of {', '.join(INPUT_KINDS)}"
            return m
        if spec.kind == "flowbunch":                     # a flowBunch is a folder
            spec.folder = True
        m.inputs.append(spec)

    if m.api_version != API_VERSION:
        m.error = f"Plugin API {m.api_version} is not supported (application provides {API_VERSION})"
    elif Version(m.min_app) > Version(__version__):
        m.error = f"Requires cytoflowgui >= {m.min_app} (installed {__version__})"
    elif not (folder / m.entry.partition(":")[0]).is_file():
        m.error = f"GUI file not found: {m.entry}"
    elif not (folder / m.rmd).is_file():
        m.error = f"RMarkdown file not found: {m.rmd}"
    elif m.interactive_app and not _inside(folder, m.interactive_app, "app.R"):
        m.error = f"Shiny app not found: {m.interactive_app}/app.R"
    elif m.interactive_python and not _inside(folder, m.interactive_python):
        m.error = f"Python file not found: {m.interactive_python}"
    elif m.interactive_prepare and not _inside(folder, m.interactive_prepare):
        m.error = f"Preparation script not found: {m.interactive_prepare}"
    else:
        for pkg in m.requires_python:
            try:
                md.version(pkg)
            except md.PackageNotFoundError:
                m.error = f"Missing Python package: {pkg}"
                break
    return m
