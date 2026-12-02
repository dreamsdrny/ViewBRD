"""Compatibility entry point; schema and loading have separate responsibilities."""

from .domain.errors import BoardError, CadenceExportRequired
from .importers.board_json import KINDS, SCHEMA, board_from_dict, save_board
from .services.board_io import load_board

__all__ = [
    "BoardError",
    "CadenceExportRequired",
    "KINDS",
    "SCHEMA",
    "board_from_dict",
    "load_board",
    "save_board",
]
