"""Read-only design revision comparison, independent of Qt and rendering."""

from .engine import compare_boards
from .model import ComparisonOptions, ComparisonResult, RigidAlignment

__all__ = ["compare_boards", "ComparisonOptions", "ComparisonResult", "RigidAlignment"]
