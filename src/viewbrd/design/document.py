"""Editable placements over an immutable imported snapshot, addressed by stable IDs.

This is an imported-geometry layout model, not a complete native BRD database.
Existing tracks and fills deliberately do not follow moved components.
"""

from copy import deepcopy
from collections import Counter
from dataclasses import dataclass, replace
import math

from ..domain.errors import BoardError
from ..domain.model import Board, Entity
from .geometry import coordinate, transform_entity


@dataclass(frozen=True)
class Placement:
    id: str
    refdes: str
    x: float
    y: float
    rotation: float
    locked: bool = False


class DesignDocument:
    def __init__(
        self,
        board: Board,
        *,
        source_path="",
        source_sha256="",
        adapter="imported-geometry",
    ):
        self._base = deepcopy(board)
        self.source_path = source_path
        self.source_sha256 = source_sha256
        self.adapter = adapter
        components = board.components
        refs = [o.refdes for o in components]
        counts = Counter(refs)
        self.uneditable_components = [
            o.id for o in components if not o.refdes or counts[o.refdes] != 1
        ]
        ids = [o.id for o in board.objects]
        if len(ids) != len(set(ids)):
            raise BoardError("编辑对象 ID 重复")
        self.placements = {
            o.id: Placement(
                o.id,
                o.refdes,
                o.x,
                o.y,
                o.rotation,
                bool(o.properties.get("locked", False)),
            )
            for o in components
            if o.id not in self.uneditable_components
        }
        self._original = dict(self.placements)
        self._nets = frozenset(board.nets)
        self._entity_ids = frozenset(ids)
        refs_to_id = {p.refdes: p.id for p in self.placements.values()}
        self._owners = {
            o.id: refs_to_id[o.refdes]
            for o in board.objects
            if o.refdes in refs_to_id and o.kind in ("component", "pad", "silk", "text")
        }
        self.routes: dict[str, Entity] = {}
        self.shapes: dict[str, Entity] = {}
        self.overrides: dict[str, Entity] = {}
        self.vias = {}
        self._by_id = {o.id: o for o in self._base.objects}
        self.revision = 0

    def owner(self, entity_id):
        return self._owners.get(entity_id)

    def with_changes(
        self, placements=None, routes=None, shapes=None, overrides=None, vias=None
    ):
        result = object.__new__(DesignDocument)
        result.__dict__ = dict(self.__dict__)
        result.placements = dict(self.placements if placements is None else placements)
        result.routes = deepcopy(self.routes if routes is None else routes)
        result.shapes = deepcopy(self.shapes if shapes is None else shapes)
        result.overrides = deepcopy(self.overrides if overrides is None else overrides)
        result.vias = dict(self.vias if vias is None else vias)
        result.revision = self.revision + 1
        result.validate()
        return result

    def validate(self):
        from .features import check_polygon, Via, mask_layer

        if self.placements.keys() != self._original.keys():
            raise BoardError("布局元件集合与导入快照不一致")
        for key, pose in self.placements.items():
            original = self._original[key]
            if (
                pose.id != key
                or pose.refdes != original.refdes
                or type(pose.locked) is not bool
            ):
                raise BoardError("布局对象身份或锁定状态无效")
            coordinate(pose.x)
            coordinate(pose.y)
            if (
                type(pose.rotation) not in (float, int)
                or not math.isfinite(pose.rotation)
                or abs(pose.rotation) > 360_000
            ):
                raise BoardError("元件旋转角度无效")
        copper = {l.id for l in self._base.layers if l.kind == "copper"}
        negative = set(self._base.import_report.get("negative_layers", []))
        original_ids = self._entity_ids
        nets = self._nets
        if len(self.routes) > 100_000:
            raise BoardError("新增走线数量超过限制")
        for key, route in self.routes.items():
            if (
                key != route.id
                or key in original_ids
                or route.kind != "track"
                or route.layer not in copper
                or route.layer in negative
            ):
                raise BoardError("新增走线 ID、类型或铜层无效（负片层不能布线）")
            if not route.net or route.net not in nets:
                raise BoardError("新增走线必须属于已导入网络")
            if (
                not 0 < coordinate(route.width) <= 100
                or not 2 <= len(route.points) <= 10_000
            ):
                raise BoardError("新增走线宽度或顶点数无效")
            for point in route.points:
                if len(point) != 2:
                    raise BoardError("走线坐标无效")
                for value in point:
                    coordinate(value)
        if len(self.shapes) + len(self.overrides) + len(self.vias) > 100_000:
            raise BoardError("编辑图形和过孔数量超过限制")
        layers = {l.id: l for l in self.layers()}
        mask_ids = {mask_layer(self._base, side).id for side in ("top", "bottom")}
        if self.shapes.keys() & self.overrides.keys():
            raise BoardError("新增图形与替换图形 ID 冲突")
        if self.routes.keys() & (self.shapes.keys() | self.vias.keys()):
            raise BoardError("走线与新增铜区/过孔 ID 冲突")
        total_feature_vertices = sum(
            len(o.points) + sum(len(r) for r in o.holes)
            for o in (*self.shapes.values(), *self.overrides.values())
        )
        if total_feature_vertices > 5_000_000:
            raise BoardError("编辑图形总顶点数超过限制")
        for key, shape in {**self.shapes, **self.overrides}.items():
            if key != shape.id or shape.layer not in layers:
                raise BoardError("图形 ID 或图层无效")
            if key in self.overrides:
                original = self._by_id.get(key)
                if not original or (
                    original.kind,
                    original.layer,
                    original.refdes,
                    original.pin,
                    original.net,
                ) != (shape.kind, shape.layer, shape.refdes, shape.pin, shape.net):
                    raise BoardError("替换图形不可改变对象类型、图层或归属/网络")
            elif key in self._entity_ids or key in self.routes:
                raise BoardError("新增图形 ID 冲突")
            layer = layers[shape.layer]
            is_mask = shape.layer in mask_ids
            if not (
                (shape.kind == "pad" and is_mask and shape.drill == 0)
                or (
                    shape.kind == "polygon"
                    and layer.kind == "copper"
                    and layer.id not in negative
                )
            ):
                raise BoardError("只允许编辑表面阻焊开窗或正片铜区；负片铜区不能编辑")
            if shape.kind == "polygon" and shape.net and shape.net not in nets:
                raise BoardError("铜区网络不在导入网络中")
            check_polygon(shape.points, shape.holes)
            for value in (shape.x, shape.y, shape.width, shape.height, shape.rotation):
                coordinate(value)
            if shape.width < 0 or shape.height < 0:
                raise BoardError("图形尺寸不能为负")
        copper_layers = [l for l in self._base.layers if l.kind == "copper"]
        for key, via in self.vias.items():
            if (
                not isinstance(via, Via)
                or key != via.id
                or not isinstance(key, str)
                or not key
                or "@" in key
                or key in self._entity_ids
                or key in self.shapes
                or key in self.routes
            ):
                raise BoardError("过孔 ID 无效或冲突")
            if via.net not in nets:
                raise BoardError("过孔必须指定已有网络")
            via.layers(copper_layers)
            for entity in via.entities(copper_layers):
                if (
                    entity.id in self._entity_ids
                    or entity.id in self.shapes
                    or entity.id in self.routes
                ):
                    raise BoardError("过孔分层实例 ID 冲突")

    def layers(self):
        from .features import mask_layer

        layers = deepcopy(self._base.layers)
        ids = {l.id for l in layers}
        for side in ("top", "bottom"):
            layer = mask_layer(self._base, side)
            if layer.id not in ids and any(
                o.layer == layer.id for o in self.shapes.values()
            ):
                layers.append(layer)
                ids.add(layer.id)
        return layers

    def has_geometry_edits(self):
        return bool(self.routes or self.shapes or self.overrides or self.vias)

    def base_board(self):
        return deepcopy(self._base)

    def to_board(self):
        objects = []
        for obj in self._base.objects:
            obj = self.overrides.get(obj.id, obj)
            owner = self.owner(obj.id)
            if owner:
                before, after = self._original[owner], self.placements[owner]
                transformed = (
                    deepcopy(obj)
                    if (before.x, before.y, before.rotation)
                    == (after.x, after.y, after.rotation)
                    else transform_entity(
                        obj,
                        (before.x, before.y),
                        (after.x, after.y),
                        after.rotation - before.rotation,
                    )
                )
                if obj.kind == "component":
                    if after.locked != before.locked:
                        transformed.properties["locked"] = after.locked
                objects.append(transformed)
            else:
                objects.append(deepcopy(obj))
        objects.extend(deepcopy(list(self.routes.values())))
        objects.extend(deepcopy(list(self.shapes.values())))
        copper_layers = [l for l in self._base.layers if l.kind == "copper"]
        for via in self.vias.values():
            objects.extend(via.entities(copper_layers))
        board = deepcopy(self._base)
        board.objects = objects
        board.layers = self.layers()
        if len(objects) > 1_000_000:
            raise BoardError("编辑后的对象数超过模型限制")
        if self.moved() or self.has_geometry_edits():
            board.warnings.append(
                "布局编辑结果：原有走线/铜区未跟随、未重新连接或填铜；新增走线未验证间距，不能用于制造签核。"
            )
            board.import_report["layout_edited"] = True
            board.import_report["status"] = "limited"
            if self.shapes or self.overrides or self.vias:
                board.warnings.append(
                    "开窗/铜区为编辑轮廓，未自动计算避让、热焊盘或重新填铜；盲埋孔仅记录铜层跨度，未验证叠层工艺、连接和 DRC。"
                )
        return board

    def moved(self):
        return [
            p
            for key, p in self.placements.items()
            if replace(p, locked=False) != replace(self._original[key], locked=False)
        ]
