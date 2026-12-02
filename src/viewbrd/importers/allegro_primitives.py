"""Testable Allegro coordinate/curve rules, separate from object graph traversal."""

import math
from ..domain.errors import BoardError


def transform_point(point, origin, rotation, mirror=False):
    x, y = point
    if mirror:
        x = -x
    a = math.radians(rotation)
    c, s = math.cos(a), math.sin(a)
    return origin[0] + x * c - y * s, origin[1] + x * s + y * c


def segment_points(item, scale):
    a = tuple(v * scale for v in item["start"])
    b = tuple(v * scale for v in item["end"])
    if item["type"] != 1:
        return [a, b]
    c = tuple(v * scale for v in item["center"])
    r = item["radius"] * scale
    if not math.isfinite(r) or r <= 0:
        raise BoardError("BRD 圆弧半径无效")
    start, end = (
        math.atan2(a[1] - c[1], a[0] - c[0]),
        math.atan2(b[1] - c[1], b[0] - c[0]),
    )
    sweep = (end - start) % math.tau
    if item["cw"]:
        sweep = sweep - math.tau if sweep > 1e-12 else -math.tau
    elif sweep < 1e-12:
        sweep = math.tau
    count = max(8, min(8192, math.ceil(abs(sweep) * r / 0.025)))
    points = [
        (
            c[0] + r * math.cos(start + sweep * i / count),
            c[1] + r * math.sin(start + sweep * i / count),
        )
        for i in range(count + 1)
    ]
    points[0], points[-1] = a, b
    return points
