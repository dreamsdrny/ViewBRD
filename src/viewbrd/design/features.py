"""Mask apertures, positive copper boundaries and physical via layer spans (mm)."""

from dataclasses import dataclass
import math

from shapely.geometry import Polygon
from shapely.validation import explain_validity

from ..domain.errors import BoardError
from ..domain.model import Entity, Layer
from .geometry import coordinate


def mask_layer(board, side):
    if side not in ("top", "bottom"):
        raise BoardError("开窗表面必须为 top / bottom")
    for layer in board.layers:
        lid = layer.id.upper()
        if layer.kind == "mask" or lid.endswith(".MASK"):
            if (side == "top" and ("TOP" in lid or lid.startswith("F."))) or (
                side == "bottom" and ("BOTTOM" in lid or lid.startswith("B."))
            ):
                return layer
    key = "MASK/" + side.upper()
    if any(l.id == key for l in board.layers):
        raise BoardError("预设阻焊层 ID 已被其他图层占用，拒绝猜测开窗层")
    return Layer(key, "Soldermask " + side, "#63c7a6", "mask", True)


def check_polygon(points, holes=()):
    if not isinstance(points, (list, tuple)) or not isinstance(holes, (list, tuple)):
        raise BoardError("轮廓和孔洞必须是数组")
    if any(not isinstance(r, (list, tuple)) for r in holes):
        raise BoardError("孔洞轮廓必须是顶点数组")
    if (
        not 3 <= len(points) <= 10_000
        or sum(len(r) for r in holes) + len(points) > 50_000
    ):
        raise BoardError("轮廓需 3–10,000 个顶点，总顶点最多 50,000")
    for ring in (points, *holes):
        if len(ring) < 3:
            raise BoardError("孔洞轮廓至少需要 3 个顶点")
        for point in ring:
            if not isinstance(point, (list, tuple)) or len(point) != 2:
                raise BoardError("每个顶点必须为 [X, Y]")
            for value in point:
                coordinate(value)
    polygon = Polygon(points, holes)
    if polygon.is_empty or not polygon.is_valid or polygon.area <= 1e-12:
        raise BoardError("轮廓无效，不自动修补：" + explain_validity(polygon))


def shape_entity(
    oid, kind, layer, x, y, shape, radius=0.5, width=1, height=1, points=(), net=""
):
    x, y = coordinate(x), coordinate(y)
    if shape == "circle":
        radius = coordinate(radius)
        if not 0 < radius <= 10_000:
            raise BoardError("圆半径必须大于 0 且不超过 10,000 mm")
        width = height = 2 * radius
        points = [
            (
                x + radius * math.cos(i * math.tau / 128),
                y + radius * math.sin(i * math.tau / 128),
            )
            for i in range(128)
        ]
    elif shape == "rect":
        width, height = coordinate(width), coordinate(height)
        if not 0 < width <= 20_000 or not 0 < height <= 20_000:
            raise BoardError("宽和高必须大于 0 且不超过 20,000 mm")
        points = [
            (x - width / 2, y - height / 2),
            (x + width / 2, y - height / 2),
            (x + width / 2, y + height / 2),
            (x - width / 2, y + height / 2),
        ]
    elif shape == "polygon":
        check_polygon(points)
        points = [tuple(p) for p in points]
    else:
        raise BoardError("形状必须是 circle / rect / polygon")
    check_polygon(points)
    return Entity(
        oid,
        kind,
        layer,
        net=net,
        x=x,
        y=y,
        width=width,
        height=height,
        points=list(points),
        shape="circle" if shape == "circle" else "rect",
        properties={
            "created_by": "qiao-layout",
            "feature": "opening" if kind == "pad" else "copper",
            "geometry_shape": shape,
            "radius_mm": radius if shape == "circle" else 0,
            "unverified_geometry": True,
        },
    )


@dataclass(frozen=True)
class Via:
    id: str
    x: float
    y: float
    diameter: float
    drill: float
    start_layer: str
    end_layer: str
    net: str
    via_type: str = "blind"

    def layers(self, copper):
        ids = [l.id for l in copper]
        if self.start_layer not in ids or self.end_layer not in ids:
            raise BoardError("过孔起止层必须是实际铜层")
        start, end = ids.index(self.start_layer), ids.index(self.end_layer)
        if start >= end:
            raise BoardError("起始铜层必须在终止铜层之前，不能同层或倒序")
        touches_top, touches_bottom = start == 0, end == len(ids) - 1
        expected = (
            "through"
            if touches_top and touches_bottom
            else "blind"
            if touches_top or touches_bottom
            else "buried"
        )
        if self.via_type != expected:
            raise BoardError(
                "孔类型与层跨度不符：通孔需顶到底；盲孔仅一端外层；埋孔两端均内层"
            )
        coordinate(self.x)
        coordinate(self.y)
        diameter, drill = coordinate(self.diameter), coordinate(self.drill)
        if not 0 < drill < diameter <= 100:
            raise BoardError("孔径必须 > 0 且小于焊盘直径，直径上限 100 mm")
        return ids[start : end + 1]

    def entities(self, copper):
        return [
            Entity(
                f"{self.id}@{lid}",
                "via",
                lid,
                net=self.net,
                x=self.x,
                y=self.y,
                width=self.diameter,
                height=self.diameter,
                drill=self.drill,
                shape="circle",
                properties={
                    "via_id": self.id,
                    "via_type": self.via_type,
                    "start_layer": self.start_layer,
                    "end_layer": self.end_layer,
                    "created_by": "qiao-layout",
                    "unverified_geometry": True,
                },
            )
            for lid in self.layers(copper)
        ]
