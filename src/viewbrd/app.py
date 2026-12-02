"""Stable public startup API; implementation lives in runtime/ui packages."""

from .runtime.bootstrap import main
from .ui.main_window import MainWindow
from .ui.theme import STYLE, configure_fonts

__all__ = ["main", "MainWindow", "STYLE", "configure_fonts"]
