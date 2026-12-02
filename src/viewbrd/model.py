"""Compatibility entry point. New code imports viewbrd.domain.model."""

from .domain.model import Board, Entity, Layer, Point

__all__ = ["Board", "Entity", "Layer", "Point"]
