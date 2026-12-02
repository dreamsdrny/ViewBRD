"""Normalized, millimetre-based PCB model. No GUI or vendor dependencies."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any

Point = tuple[float, float]


@dataclass
class Layer:
    id: str
    name: str
    color: str
    kind: str = "copper"
    visible: bool = True
    role: str = ""


@dataclass
class Entity:
    id: str
    kind: str
    layer: str
    net: str = ""
    points: list[Point] = field(default_factory=list)
    holes: list[list[Point]] = field(default_factory=list)
    x: float = 0.0
    y: float = 0.0
    width: float = 0.0
    height: float = 0.0
    rotation: float = 0.0
    shape: str = "rect"
    drill: float = 0.0
    refdes: str = ""
    pin: str = ""
    package: str = ""
    text: str = ""
    properties: dict[str, Any] = field(default_factory=dict)

    def contour(self) -> list[Point]:
        if self.points:
            return self.points
        # Ellipses and obrounds are converted once, not on each paint event.
        w, h = self.width, self.height or self.width
        if self.shape in ("circle", "oval"):
            if self.shape == "circle":
                points = [
                    (
                        w / 2 * math.cos(i * math.tau / 48),
                        h / 2 * math.sin(i * math.tau / 48),
                    )
                    for i in range(48)
                ]
            else:
                r = min(w, h) / 2
                offset = abs(w - h) / 2
                points = []
                for i in range(48):
                    a = i * math.tau / 48
                    px, py = r * math.cos(a), r * math.sin(a)
                    if w >= h:
                        px += offset if px >= 0 else -offset
                    else:
                        py += offset if py >= 0 else -offset
                    points.append((px, py))
        else:
            points = [
                (-w / 2, -h / 2),
                (w / 2, -h / 2),
                (w / 2, h / 2),
                (-w / 2, h / 2),
            ]
        a = math.radians(self.rotation)
        c, s = math.cos(a), math.sin(a)
        return [
            (self.x + px * c - py * s, self.y + px * s + py * c) for px, py in points
        ]

    def bounds(self) -> tuple[float, float, float, float]:
        points = self.contour()
        if not points:
            return self.x, self.y, self.x, self.y
        margin = self.width / 2 if self.kind in ("track", "outline", "silk") else 0
        return (
            min(p[0] for p in points) - margin,
            min(p[1] for p in points) - margin,
            max(p[0] for p in points) + margin,
            max(p[1] for p in points) + margin,
        )


@dataclass
class Board:
    name: str
    layers: list[Layer]
    objects: list[Entity]
    source: str = ""
    warnings: list[str] = field(default_factory=list)
    import_report: dict[str, Any] = field(default_factory=dict)

    @property
    def nets(self) -> list[str]:
        return sorted({obj.net for obj in self.objects if obj.net})

    @property
    def components(self) -> list[Entity]:
        return [obj for obj in self.objects if obj.kind == "component"]

    def bounds(self) -> tuple[float, float, float, float]:
        outlines = [obj for obj in self.objects if obj.kind == "outline"]
        # Board dimensions follow the outline centerline, not its display stroke.
        if outlines:
            points = [point for obj in outlines for point in obj.points]
            if points:
                return (
                    min(p[0] for p in points),
                    min(p[1] for p in points),
                    max(p[0] for p in points),
                    max(p[1] for p in points),
                )
        boxes = [obj.bounds() for obj in self.objects]
        if not boxes:
            return 0, 0, 100, 80
        return (
            min(b[0] for b in boxes),
            min(b[1] for b in boxes),
            max(b[2] for b in boxes),
            max(b[3] for b in boxes),
        )
