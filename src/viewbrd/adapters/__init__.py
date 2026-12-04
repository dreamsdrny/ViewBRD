"""Replaceable document import/export adapters; no UI dependency."""

from .registry import AdapterRegistry, default_registry

__all__ = ["AdapterRegistry", "default_registry"]
