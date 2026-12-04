"""Preferences of the user that plugins pass to their scripts (? > Preferences), kept in the INI file.

Each one has a fixed list of values. Plugins read them with ToolPlugin.preference(name)."""
from __future__ import annotations

from typing import NamedTuple

from .settings import settings


class Preference(NamedTuple):
    key: str                      # in the INI file
    label: str                    # in the dialog
    choices: dict[str, str]       # value -> text shown; the first one is the default
    tooltip: str = ""

    @property
    def default(self) -> str:
        return next(iter(self.choices))


# palettes built in R (grDevices::hcl.colors), no package needed: the value is the name R knows
_PALETTES = {name: name for name in ("Viridis", "Cividis", "Inferno", "Plasma", "Rocket", "Mako")}
_PALETTES.update({"Blue-Red 3": "Blue-Red", "RdBu": "RdBu", "RdYlBu": "RdYlBu", "Spectral": "Spectral",
                  "YlOrRd": "YlOrRd", "Blues 3": "Blues", "Heat": "Heat", "Grays": "Grays"})

PREFERENCES: dict[str, Preference] = {
    "mfi_color_scale": Preference(
        "graphs/mfi_color_scale", "Color scale", _PALETTES,
        "Palette of the heatmaps of median intensities (MFI)."),
    "mfi_color_scaling": Preference(
        "graphs/mfi_color_scaling", "Color scaling", {"1-99%": "1-99%", "c_values": "c_values"},
        "What gets the first and the last color, for each marker:\n"
        "1-99%: the 1 % and 99 % quantiles of the cells;\n"
        "c_values: c_min and c_max of the channel in the panel, in transformed units."),
}


def preference(name: str) -> str:
    """The value of a preference; its default when none is stored, or an unknown one."""
    spec = PREFERENCES[name]
    value = str(settings().value(spec.key, spec.default))
    return value if value in spec.choices else spec.default


def set_preference(name: str, value: str) -> None:
    spec = PREFERENCES[name]
    if value not in spec.choices:
        raise ValueError(f"{name}: unknown value {value!r}")
    s = settings()
    s.setValue(spec.key, value)
    s.sync()
