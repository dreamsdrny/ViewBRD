"""Compatibility entry point for shared errors."""

from .domain.errors import BoardError, CadenceExportRequired, ImportCancelled

__all__ = ["BoardError", "CadenceExportRequired", "ImportCancelled"]
