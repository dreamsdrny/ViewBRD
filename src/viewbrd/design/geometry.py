"""Pure placement transforms. Original imported contours remain authoritative."""

from copy import deepcopy
import math

from ..domain.errors import BoardError


def coordinate(value):
    if (
        type(value) not in (int, float)
        or not math.isfinite(value)
        or abs(value) > 1_000_000
    ):
        raise BoardError("编辑坐标必须是有限数字，范围 ±1,000,000 mm")
    return float(value)


def snap_grid(point, step):
    if type(step) not in (float, int) or not math.isfinite(step) or step <= 0:
        raise BoardError("布局栅格必须大于 0")
    return tuple(round(coordinate(v) / step) * step for v in point)


def transform_entity(entity, origin, destination, angle):
    result = deepcopy(entity)
    radians = math.radians(angle)
    c, s = math.cos(radians), math.sin(radians)

    def point(p):
        x, y = p[0] - origin[0], p[1] - origin[1]
        return coordinate(destination[0] + x * c - y * s), coordinate(
            destination[1] + x * s + y * c
        )

    result.x, result.y = point((entity.x, entity.y))
    result.points = [point(p) for p in entity.points]
    result.holes = [[point(p) for p in ring] for ring in entity.holes]
    result.rotation = (entity.rotation + angle) % 360
    return result


def route_points(start, end):
    """One 45-degree bend, not obstacle avoidance or a connectivity engine."""
    start, end = tuple(map(coordinate, start)), tuple(map(coordinate, end))
    dx, dy = end[0] - start[0], end[1] - start[1]
    if math.dist(start, end) < 1e-9:
        raise BoardError("走线起点与终点不能相同")
    distance = min(abs(dx), abs(dy))
    bend = (
        start[0] + math.copysign(distance, dx),
        start[1] + math.copysign(distance, dy),
    )
    return (
        [start, end]
        if distance < 1e-9 or math.dist(bend, end) < 1e-9
        else [start, bend, end]
    )
