"""Undoable geometry feature commands; no UI or file IO."""

from copy import deepcopy
from dataclasses import dataclass
from uuid import uuid4

from ..domain.errors import BoardError
from ..design.features import mask_layer, shape_entity, Via, check_polygon
from ..design.geometry import coordinate, transform_entity


def store_shape(document, entity, target_id):
    if target_id:
        original = document._by_id.get(target_id) or document.shapes.get(target_id)
        if original is None:
            raise BoardError("选中图形不存在")
        entity.id = target_id
        entity.net, entity.refdes, entity.pin = (
            original.net,
            original.refdes,
            original.pin,
        )
        entity.properties = {**original.properties, **entity.properties}
        if target_id in document._by_id:
            owner = document.owner(target_id)
            if owner:
                pose, base = document.placements[owner], document._original[owner]
                if pose.locked:
                    raise BoardError("元件已锁定，不能修改其开窗")
                entity = transform_entity(
                    entity,
                    (pose.x, pose.y),
                    (base.x, base.y),
                    base.rotation - pose.rotation,
                )
            return document.with_changes(
                overrides={**document.overrides, target_id: entity}
            )
    return document.with_changes(shapes={**document.shapes, entity.id: entity})


@dataclass(frozen=True)
class SetOpening:
    side: str
    x: float
    y: float
    shape: str = "circle"
    radius: float = 0.5
    width: float = 1
    height: float = 1
    points: tuple = ()
    target_id: str = ""
    label: str = "新增/修改表面开窗"

    def apply(self, document):
        layer = mask_layer(document._base, self.side)
        if self.target_id:
            original = document._by_id.get(self.target_id) or document.shapes.get(
                self.target_id
            )
            if not original or original.kind != "pad" or original.layer != layer.id:
                raise BoardError("请选择对应表面的阻焊开窗对象，不能直接修改铜焊盘")
            if original.holes:
                raise BoardError("选中开窗含孔洞，暂不允许直接替换丢失孔洞")
        entity = shape_entity(
            "opening-" + uuid4().hex,
            "pad",
            layer.id,
            self.x,
            self.y,
            self.shape,
            self.radius,
            self.width,
            self.height,
            self.points,
        )
        return store_shape(document, entity, self.target_id)


@dataclass(frozen=True)
class SetCopper:
    layer: str
    net: str
    x: float
    y: float
    shape: str = "rect"
    radius: float = 0.5
    width: float = 5
    height: float = 5
    points: tuple = ()
    target_id: str = ""
    label: str = "新增/修改正片铜区边界"

    def apply(self, document):
        if self.target_id:
            obj = document._by_id.get(self.target_id) or document.shapes.get(
                self.target_id
            )
            if not obj or obj.kind != "polygon" or obj.layer != self.layer:
                raise BoardError("请选择目标铜层上的铜区")
            if obj.holes:
                raise BoardError(
                    "选中铜区包含孔洞；请使用宽高缩放以保留孔洞，不能替换外轮廓丢失孔洞"
                )
        entity = shape_entity(
            "copper-" + uuid4().hex,
            "polygon",
            self.layer,
            self.x,
            self.y,
            self.shape,
            self.radius,
            self.width,
            self.height,
            self.points,
            self.net,
        )
        return store_shape(document, entity, self.target_id)


@dataclass(frozen=True)
class ResizeCopper:
    target_id: str
    width: float
    height: float
    label: str = "缩放铜区（保留孔洞）"

    def apply(self, document):
        original = (
            document.overrides.get(self.target_id)
            or document._by_id.get(self.target_id)
            or document.shapes.get(self.target_id)
        )
        if not original or original.kind != "polygon":
            raise BoardError("请选择正片铜区")
        width, height = coordinate(self.width), coordinate(self.height)
        a, b, c, d = original.bounds()
        if min(width, height, c - a, d - b) <= 0 or max(width, height) > 20_000:
            raise BoardError("铜区宽高无效")
        cx, cy = (a + c) / 2, (b + d) / 2

        def scale(point):
            return (
                cx + (point[0] - cx) * width / (c - a),
                cy + (point[1] - cy) * height / (d - b),
            )

        obj = deepcopy(original)
        obj.points = [scale(p) for p in original.points]
        obj.holes = [[scale(p) for p in ring] for ring in original.holes]
        obj.width, obj.height = width, height
        obj.properties = {
            **obj.properties,
            "unverified_geometry": True,
            "geometry_shape": "polygon",
        }
        check_polygon(obj.points, obj.holes)
        return store_shape(document, obj, self.target_id)


@dataclass(frozen=True)
class SetVia:
    x: float
    y: float
    diameter: float
    drill: float
    start_layer: str
    end_layer: str
    net: str
    via_type: str = "blind"
    target_id: str = ""
    label: str = "新增/修改盲埋孔"

    def apply(self, document):
        if self.target_id and self.target_id not in document.vias:
            raise BoardError("只能修改本程序新增的物理过孔，不猜测原板 padstack")
        key = self.target_id or "via-" + uuid4().hex
        via = Via(
            key,
            self.x,
            self.y,
            self.diameter,
            self.drill,
            self.start_layer,
            self.end_layer,
            self.net,
            self.via_type,
        )
        return document.with_changes(vias={**document.vias, key: via})


@dataclass(frozen=True)
class DeleteFeature:
    target_id: str
    label: str = "删除新增图形/过孔或恢复原始轮廓"

    def apply(self, document):
        for field in ("shapes", "vias", "overrides"):
            values = getattr(document, field)
            if self.target_id in values:
                remaining = dict(values)
                del remaining[self.target_id]
                return document.with_changes(**{field: remaining})
        raise BoardError("请选择新增开窗/铜区/过孔，或已修改的原始轮廓")
