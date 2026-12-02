"""R package requirements as written in plugin.toml: "pkg" or "pkg>=1.2.3". Pure helpers, no imports
from the application (the manifest parser uses them)."""
from __future__ import annotations

import re

_REQ = re.compile(r"^(?P<name>[A-Za-z][A-Za-z0-9.]*[A-Za-z0-9])(?:\s*>=\s*(?P<min>\d+(?:[.-]\d+)*))?$")


def parse_requirement(text: str) -> tuple[str, str | None]:
    """'cytoElements>=0.3.0' -> ('cytoElements', '0.3.0'); 'ggplot2' -> ('ggplot2', None)."""
    m = _REQ.match(str(text).strip())
    if not m:
        raise ValueError(f"Invalid R requirement {text!r}: write 'package' or 'package>=1.2.3'")
    return m["name"], m["min"]


def version_key(version: str) -> tuple[int, ...]:
    """Sortable form of an R version ('1.2-3' -> (1, 2, 3))."""
    return tuple(int(x) for x in re.findall(r"\d+", version))


def make_spec(name: str, minimum: str | None) -> str:
    return f"{name}>={minimum}" if minimum else name


def combine(specs: list[str]) -> list[str]:
    """One entry per package, with the highest minimum asked by anybody (order of first appearance)."""
    best: dict[str, str | None] = {}
    for s in specs:
        name, mn = parse_requirement(s)
        if name not in best or (mn and (not best[name] or version_key(mn) > version_key(best[name]))):
            best[name] = mn if mn else best.get(name)
    return [make_spec(n, mn) for n, mn in best.items()]


def spec_name(spec: str) -> str:
    return parse_requirement(spec)[0]
