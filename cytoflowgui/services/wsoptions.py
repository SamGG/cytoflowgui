"""Options of a workspace (Workspace > Workspace options): colour scales of the graphs, contour lines and the
order of the markers, shared by the plugins of the workspace. Kept in `.cytoflow/options.json`.

Each run gets a copy of them in its step folder (`workspace_options.json`, path in `cfg$workspace_options`),
read by the R scripts with `read_workspace_options(cfg)` of rhelpers/helpers.R; plugin GUIs read the current
values with `ToolPlugin.workspace_option(name)`. No widget here."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import NamedTuple

from . import stepid
from .settings import settings
from .workspace import Workspace

OPTIONS_FILE = "options.json"            # in .cytoflow/
STEP_FILE = "workspace_options.json"     # the copy given to a run, in its step folder
SCHEMA = 1


class Choice(NamedTuple):
    """An option with a fixed list of values."""
    label: str                    # in the dialog
    choices: dict[str, str]       # value -> text shown; the first one is the default
    tooltip: str = ""

    @property
    def default(self) -> str:
        return next(iter(self.choices))


# palettes built in R (grDevices::hcl.colors), no package needed: the value is the name R knows
PALETTES = {name: name for name in ("Viridis", "Cividis", "Inferno", "Plasma", "Rocket", "Mako")}
PALETTES.update({"Blue-Red 3": "Blue-Red", "RdBu": "RdBu", "RdYlBu": "RdYlBu", "Spectral": "Spectral",
                 "YlOrRd": "YlOrRd", "Blues 3": "Blues", "Heat": "Heat", "Grays": "Grays"})

CHOICES: dict[str, Choice] = {
    "mfi_color_scale": Choice(
        "Color scale", PALETTES, "Palette of the heatmaps of median intensities (MFI)."),
    "mfi_color_scaling": Choice(
        "Color scaling", {"1-99%": "1-99%", "c_values": "c_values", "min-max": "min-max"},
        "What gets the first and the last color, for each marker:\n"
        "1-99%: the 1 % and 99 % quantiles of the cells;\n"
        "c_values: c_min and c_max of the channel in the panel, in transformed units\n"
        "(1-99% for a channel without them);\n"
        "min-max: the lowest and the highest median of the clusters (heatmaps of clusters only;\n"
        "elsewhere 1-99%)."),
    "freq_color_scale": Choice(
        "Color scale", PALETTES, "Palette of the heatmaps of frequencies."),
    "freq_color_scaling": Choice(
        "Color scaling", {"1-99%": "1-99%", "0-max": "0-max"},
        "What gets the first and the last color:\n"
        "1-99%: the 1 % and 99 % quantiles of the frequencies;\n"
        "0-max: from 0 % to the largest frequency."),
    "density_color_scale": Choice(
        "Color scale", PALETTES, "Palette of the density plots of a dimension reduction (UMAP...)."),
    "marker_color_scale": Choice(
        "Marker color scale", PALETTES, "Palette of the cells coloured by the value of a marker."),
}
FLAGS: dict[str, tuple[str, bool]] = {           # name -> (text of the checkbox, default)
    "density_contours": ("Draw contour lines with density of dimension reduced map", False),
}
LISTS = ("markers_order",)                       # lists of texts, empty by default

# the two options that were preferences of the user (INI file) before: a new workspace starts from them
_FROM_INI = {"mfi_color_scale": "graphs/mfi_color_scale", "mfi_color_scaling": "graphs/mfi_color_scaling"}


def defaults() -> dict:
    out: dict = {name: spec.default for name, spec in CHOICES.items()}
    out.update({name: default for name, (_, default) in FLAGS.items()})
    out.update({name: [] for name in LISTS})
    return out


def clean(data) -> dict:
    """Every option, with its default when missing or not valid."""
    data = data if isinstance(data, dict) else {}
    out = defaults()
    for name, spec in CHOICES.items():
        if isinstance(data.get(name), str) and data[name] in spec.choices:
            out[name] = data[name]
    for name in FLAGS:
        if isinstance(data.get(name), bool):
            out[name] = data[name]
    for name in LISTS:
        value = data.get(name)
        if isinstance(value, list):
            out[name] = list(dict.fromkeys(str(v).strip() for v in value if str(v).strip()))
    return out


def options_file(ws: Workspace) -> Path:
    return ws.marker_dir / OPTIONS_FILE


def load(ws: Workspace | None) -> dict:
    """The options of a workspace; the defaults (completed with the old preferences of the INI file) when it
    has none, or when no workspace is given."""
    if ws is not None:
        try:
            return clean(json.loads(options_file(ws).read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
    seed = {}
    for name, key in _FROM_INI.items():
        value = settings().value(key, None)
        if value is not None:
            seed[name] = str(value)
    return clean(seed)


def _write_json_atomic(path: Path, data: dict) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def save(ws: Workspace, options: dict) -> dict:
    """Write the options (invalid values are replaced by the defaults) and return what was written. Raises
    PermissionError in a read-only workspace, OSError when the file cannot be written."""
    if ws.read_only:
        raise PermissionError("This workspace is open read-only: its options cannot be changed.")
    data = {"schema": SCHEMA, **clean(options)}
    ws.marker_dir.mkdir(parents=True, exist_ok=True)
    _write_json_atomic(options_file(ws), data)
    return clean(data)


def write_step_copy(ws: Workspace, step_dir: Path) -> Path:
    """The options as they are now, written in a step folder for its run; returns the file."""
    path = Path(step_dir) / STEP_FILE
    _write_json_atomic(path, {"schema": SCHEMA, **load(ws)})
    return path


def option(ws: Workspace | None, name: str):
    """The current value of one option."""
    return load(ws)[name]


# ---- markers
def scan_markers(ws: Workspace) -> list[str]:
    """The markers of the panels of every flowBunch saved in the data folder of a step of the workspace (the
    antigen, else the channel), each once, in the order met (steps by ID, panels in their order)."""
    from .metatable import flowbunch_markers, flowbunch_names     # openpyxl / numpy: loaded when needed

    found: dict[str, str] = {}                   # lower case -> as written first
    steps = sorted((c for c in ws.root.iterdir() if c.is_dir() and stepid.parse_folder_name(c.name)),
                   key=lambda c: c.name)
    for step in steps:
        data = step / "data"
        if not data.is_dir():
            continue
        try:
            names = flowbunch_names(data)
        except OSError:
            continue
        for name in names:
            try:
                pairs = flowbunch_markers(data, name) or []
            except Exception:  # noqa: BLE001 - a damaged flowBunch must not stop the scan
                pairs = []
            for label, _channel in pairs:
                if label and label.lower() not in found:
                    found[label.lower()] = label
    return list(found.values())


def merge_scan(order: list[str], scanned: list[str]) -> tuple[list[str], set[str]]:
    """The order after a scan: the current order kept, the markers found for the first time added at the end.
    Also returns the markers of the order that the scan did not find (shown greyed)."""
    known = {m.lower() for m in order}
    seen = {m.lower() for m in scanned}
    merged = list(order) + [m for m in scanned if m.lower() not in known]
    return merged, {m for m in order if m.lower() not in seen}


def split_markers(text: str) -> list[str]:
    """The markers of a pasted text: separated by tabs, new lines, commas or semicolons; each once."""
    import re
    parts = (p.strip() for p in re.split(r"[\t\r\n,;]+", text))
    out: dict[str, str] = {}
    for p in parts:
        if p and p.lower() not in out:
            out[p.lower()] = p
    return list(out.values())


def paste_order(order: list[str], pasted: list[str]) -> list[str]:
    """The order after a paste: the listed markers that are pasted come first, in the order of the clipboard;
    then the other listed markers, in their order; then the pasted markers not listed yet, at the end. The
    case is ignored (a listed marker keeps its spelling). Pasting the same text twice gives the clipboard
    order."""
    listed = {m.lower(): m for m in order}
    pasted_l = [p.lower() for p in pasted]
    first = [listed[p] for p in pasted_l if p in listed]
    rest = [m for m in order if m.lower() not in set(pasted_l)]
    new = [p for p in pasted if p.lower() not in listed]
    return first + rest + new
