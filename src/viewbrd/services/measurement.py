"""Shortest distance between displayed 2D occupied geometries, never DRC.

Shapely/GEOS handles holes, containment and closest points. Curves from importers
remain tessellated; results refer to the imported model, not the original design.
"""

from dataclasses import dataclass
import math

from shapely import BufferCapStyle, BufferJoinStyle, shortest_line
from shapely.geometry import LineString, Point as SPoint, Polygon
from shapely.validation import explain_validity

from ..domain.errors import BoardError
from ..domain.model import Board, Entity, Point

SUPPORTED = {"track", "pad", "via", "polygon", "outline"}
MAX_VERTICES = 200_000


@dataclass(frozen=True)
class EdgeMeasurement:
    first_id: str
    second_id: str
    first_layer: str
    second_layer: str
    first_net: str
    second_net: str
    distance_mm: float
    first_point: Point
    second_point: Point
    notes: tuple[str, ...]
    method: str = "displayed-2d-geometry"


def occupied_geometry(obj: Entity):
    if obj.properties.get("measurement_blocked"):
        raise BoardError(str(obj.properties["measurement_blocked"]))
    if (
        not math.isfinite(obj.width)
        or obj.width < 0
        or not math.isfinite(obj.drill)
        or obj.drill < 0
    ):
        raise BoardError("测量对象尺寸无效")
    if obj.kind not in SUPPORTED:
        raise BoardError(
            "边缘测量只支持走线、焊盘、过孔、铜皮和板框；器件包围盒/文字不是真实铜边。"
        )
    points = obj.contour()
    if len(points) + sum(len(r) for r in obj.holes) > MAX_VERTICES:
        raise BoardError("单对象测量顶点过多，请选择局部路径；避免超大几何阻塞处理。")
    if any(not math.isfinite(v) for p in points for v in p):
        raise BoardError("测量对象存在非有限坐标")
    if obj.kind in ("track", "outline"):
        if len(points) < 2:
            raise BoardError("测量路径缺少坐标")
        geometry = LineString(points)
        # Board edge is the centerline, not the visible outline pen thickness.
        if obj.kind == "track" and obj.width > 0:
            geometry = geometry.buffer(
                obj.width / 2,
                quad_segs=32,
                cap_style=BufferCapStyle.round,
                join_style=BufferJoinStyle.round,
            )
    else:
        if len(points) < 3:
            raise BoardError("测量轮廓缺少坐标")
        geometry = Polygon(points, obj.holes)
        if not geometry.is_valid:
            raise BoardError(
                "轮廓或孔洞无效，拒绝自动修补后给出假距离："
                + explain_validity(geometry)
            )
        if obj.drill > 0 and obj.kind in ("pad", "via"):
            hole = SPoint(obj.x, obj.y).buffer(obj.drill / 2, quad_segs=64)
            geometry = geometry.difference(hole)
    if geometry.is_empty or not geometry.is_valid:
        raise BoardError("测量对象为空或几何无效")
    return geometry


class MeasurementEngine:
    """Per-board cache; keyed by stable object index, independent from visibility."""

    def __init__(self, board: Board):
        self.board = board
        self.cache = {}
        self.layer_kinds = {l.id: l.kind for l in board.layers}
        self.negative_layers = set(board.import_report.get("negative_layers", []))
        # Older JSON exports may carry only textual negative-plane warnings.
        for layer in board.layers:
            if any(
                ("负片铜层" in warning and layer.id.split("/")[-1] in warning)
                for warning in board.warnings
            ):
                self.negative_layers.add(layer.id)

    def measure(self, first_index: int, second_index: int) -> EdgeMeasurement:
        if first_index == second_index:
            raise BoardError("请选择两个不同对象")
        objects = self.board.objects
        if not (0 <= first_index < len(objects) and 0 <= second_index < len(objects)):
            raise BoardError("测量对象索引无效")
        first, second = objects[first_index], objects[second_index]
        # Negative planes are not reconstructed occupied copper in this viewer.
        if first.layer in self.negative_layers or second.layer in self.negative_layers:
            raise BoardError(
                "选中负片铜层尚未反相重建，不能给出可靠铜边距离；请换用已解析正片层。"
            )
        if any(
            self.layer_kinds.get(o.layer) == "copper"
            and any("负片" in warning for warning in self.board.warnings)
            and not self.negative_layers
            for o in (first, second)
        ):
            raise BoardError("导入说明包含未定位图层的负片限制，拒绝不确定的铜边测量。")
        for index in (first_index, second_index):
            if index not in self.cache:
                self.cache[index] = occupied_geometry(objects[index])
        a, b = self.cache[first_index], self.cache[second_index]
        distance = float(a.distance(b))
        if a.intersects(b):
            p = a.intersection(b).representative_point()
            p1 = p2 = (p.x, p.y)
        else:
            connection = shortest_line(a, b)
            p1, p2 = (tuple(p) for p in connection.coords)
        notes = [
            "基于当前导入二维几何，非 DRC/DFM、非原设计精度保证。",
            "圆弧/圆形/圆角及线段缓冲是离散近似；显示小数位不代表精度。",
        ]
        if first.layer != second.layer:
            notes.append("不同图层：这是 XY 投影距离，不代表层间物理间距。")
        if any(
            self.layer_kinds.get(o.layer) in ("mask", "paste") for o in (first, second)
        ):
            notes.append("选择包含阻焊/钢网开窗；不是铜到铜距离。")
        if any(o.kind == "outline" for o in (first, second)):
            notes.append(
                "板边按选中路径中心线测量，不判断是否处于板内，不搜索其他板边/挖槽。"
            )
        if distance <= 1e-9:
            notes.append("几何接触/重叠/包含：距离为 0，不返回负间隙或侵入深度。")
        if self.board.warnings:
            notes.append("此板存在导入说明，请核对质量报告中的缺失项。")
        return EdgeMeasurement(
            first.id,
            second.id,
            first.layer,
            second.layer,
            first.net,
            second.net,
            distance,
            p1,
            p2,
            tuple(notes),
        )
