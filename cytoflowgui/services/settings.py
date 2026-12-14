"""Per-user settings and folders (never overwritten by app updates)."""
from __future__ import annotations

import os
from pathlib import Path

from platformdirs import user_data_dir
from PySide6.QtCore import QSettings

APP_NAME = "cytoflowgui"


def data_dir() -> Path:
    d = Path(user_data_dir(APP_NAME, appauthor=False))
    d.mkdir(parents=True, exist_ok=True)
    return d


def plugins_dir() -> Path:
    """Plugins folder. CYTOFLOW_PLUGINS_DIR overrides it (handy for development)."""
    env = os.environ.get("CYTOFLOW_PLUGINS_DIR")
    d = Path(env) if env else data_dir() / "plugins"
    d.mkdir(parents=True, exist_ok=True)
    return d


def settings() -> QSettings:
    return QSettings(str(data_dir() / "cytoflowgui.ini"), QSettings.Format.IniFormat)


KEEP_SCRIPT_KEY = "run/keep_script"


def keep_script() -> bool:
    """Whether each step gets a copy of the script, ready to be knitted (? > Plugins). Off by default."""
    return str(settings().value(KEEP_SCRIPT_KEY, "false")).lower() in ("1", "true")


def set_keep_script(value: bool) -> None:
    s = settings()
    s.setValue(KEEP_SCRIPT_KEY, bool(value))
    s.sync()


# Order of the plugin category menus in the menu bar (between Workspace and "?"), ? > Plugins > Order of the menus
CATEGORY_ORDER_KEY = "menus/category_order"
DEFAULT_CATEGORY_ORDER = ("FlowBunch", "FCS")


def category_order() -> list[str]:
    """The category names in the order of the menu bar: the INI setting, else DEFAULT_CATEGORY_ORDER."""
    value = settings().value(CATEGORY_ORDER_KEY)
    if value is None:
        return list(DEFAULT_CATEGORY_ORDER)
    names = value if isinstance(value, list) else str(value).split(",")
    return [n.strip() for n in names if n and n.strip()]


def set_category_order(names: list[str] | None) -> None:
    """Store the order of the category menus; None removes the setting (back to the default)."""
    s = settings()
    if names is None:
        s.remove(CATEGORY_ORDER_KEY)
    else:
        s.setValue(CATEGORY_ORDER_KEY, [str(n) for n in names])
    s.sync()


def ordered_categories(categories, order=None) -> list[str]:
    """The categories (each once) in the menu-bar order: those named in `order` first, in that order, then the
    others by name; names are compared without case, and a name of `order` that is not a category is ignored."""
    order = category_order() if order is None else order
    rank = {}
    for i, name in enumerate(order):
        rank.setdefault(name.strip().lower(), i)
    unique = list(dict.fromkeys(categories))
    return sorted(unique, key=lambda c: (rank.get(c.lower(), len(rank)), c.lower()))
