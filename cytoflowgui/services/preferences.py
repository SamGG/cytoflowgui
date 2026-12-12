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


# None for now: the colour scales of the graphs are options of the workspace (services/wsoptions.py), which
# starts from the values once stored here under graphs/.
PREFERENCES: dict[str, Preference] = {}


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
