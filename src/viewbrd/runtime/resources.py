"""Resolve source-tree and frozen resources without depending on cwd."""

from pathlib import Path
import os
import sys


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def resource_root() -> Path:
    if is_frozen():
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parents[3]


def resource_file(relative: str) -> Path:
    return resource_root() / relative


def binary_file(name: str) -> Path:
    base = resource_root() / ("bin" if is_frozen() else "build")
    path = base / name
    if not path.is_file() and not is_frozen():
        found = list(base.glob(f"**/{name}"))
        if found:
            return found[0]
    return path


def user_data_dir() -> Path:
    """Writable state never goes into Program Files or a frozen extraction dir."""
    override = os.environ.get("VIEWBRD_DATA_DIR")
    if override:
        return Path(override).resolve()
    return Path(os.environ.get("LOCALAPPDATA", Path.home() / ".cache")) / "ViewBRD"
