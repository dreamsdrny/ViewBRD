"""User-confirmed rigid registration from named component/physical-hole anchors."""

import math

from ..domain.errors import BoardError
from .model import RigidAlignment


def fit_anchors(baseline_points, target_points, names=()):
    if len(baseline_points) != len(target_points) or len(baseline_points) < 2:
        raise BoardError("旋转对齐至少需要两个明确对应的锚点")
    count = len(baseline_points)
    a = tuple(sum(p[i] for p in baseline_points) / count for i in (0, 1))
    b = tuple(sum(p[i] for p in target_points) / count for i in (0, 1))
    dot = cross = spread = 0.0
    for p, q in zip(baseline_points, target_points):
        px, py, qx, qy = p[0] - a[0], p[1] - a[1], q[0] - b[0], q[1] - b[1]
        dot += qx * px + qy * py
        cross += qx * py - qy * px
        spread += qx * qx + qy * qy
    if spread < 1e-12 or math.hypot(dot, cross) < 1e-12:
        raise BoardError("对齐锚点重合或退化，不能确定旋转")
    angle = math.degrees(math.atan2(cross, dot))
    rotation = RigidAlignment(angle=angle)
    bx, by = rotation.point(*b)
    transform = RigidAlignment(a[0] - bx, a[1] - by, angle, tuple(names))
    residual = math.sqrt(sum(math.dist(p, transform.point(*q)) ** 2 for p, q in zip(baseline_points, target_points)) / count)
    return RigidAlignment(transform.dx, transform.dy, angle, tuple(names), residual)
