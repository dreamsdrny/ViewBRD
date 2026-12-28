"""Vector geometry helpers. No silent topology repair, snapping or quantization."""

from shapely import normalize, union_all
from shapely.errors import GEOSException
from shapely.geometry import LineString, Point, Polygon

from ..domain.errors import BoardError
from ..services.measurement import occupied_geometry


def geometry(obj):
    if obj.kind == "text":
        return Point(obj.x, obj.y)
    if obj.kind == "component":
        return Point(obj.x, obj.y)
    if obj.kind == "silk":
        return LineString(obj.points).buffer(obj.width / 2) if obj.width else LineString(obj.points)
    return occupied_geometry(obj)


def record_geometry(record):
    return union_all([geometry(o) for o in record.entities])


def equivalent(a, b, tolerance):
    if a.equals(b):
        return True
    if not tolerance:
        return False
    # Mutual containment in tolerance envelopes, not merely equal area or rounding.
    return a.covered_by(b.buffer(tolerance)) and b.covered_by(a.buffer(tolerance))


def pieces(value):
    if value.is_empty:
        return
    if hasattr(value, "geoms"):
        for item in value.geoms:
            yield from pieces(item)
    else:
        yield value


def serialize_regions(value, status):
    result = []
    for item in pieces(normalize(value)):
        if item.geom_type == "Polygon":
            result.append({"status": status, "type": "polygon", "points": list(item.exterior.coords),
                           "holes": [list(r.coords) for r in item.interiors], "area_mm2": item.area})
        elif item.geom_type in ("LineString", "LinearRing"):
            result.append({"status": status, "type": "line", "points": list(item.coords),
                           "holes": [], "length_mm": item.length})
    return result


def delta_regions(before, after, tolerance):
    """Return exact residual geometry, suppressing only wholly tolerance-sized pieces."""
    try:
        added, deleted = after.difference(before), before.difference(after)
        ignored = 0
        output = []
        for value, other, status in ((added, before, "added"), (deleted, after, "deleted")):
            for item in pieces(value):
                if tolerance and not other.is_empty and item.covered_by(other.buffer(tolerance)):
                    ignored += 1
                    continue
                output.extend(serialize_regions(item, status))
        return output, ignored
    except GEOSException as exc:
        raise BoardError(f"局部几何运算失败（未自动修补）：{exc}") from exc


def empty_geometry():
    return Polygon()
