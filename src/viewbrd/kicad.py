"""Compatibility entry point for the KiCad adapter."""

from .importers.kicad import (
    arc_points,
    child,
    children,
    load_kicad,
    parse_sexpr,
    scalar,
    xy,
)

__all__ = [
    "arc_points",
    "child",
    "children",
    "load_kicad",
    "parse_sexpr",
    "scalar",
    "xy",
]
