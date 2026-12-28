"""Track-width statistics and same-layer copper spacing queries.

Both queries operate on the imported 2D model with approximate occupied
geometry: they are inspection helpers, never design rules, DRC or
manufacturing clearance sign-off.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from shapely import BufferCapStyle, BufferJoinStyle, STRtree
from shapely.geometry import LineString, Polygon
from shapely.ops import nearest_points

from ..domain.errors import BoardError, ImportCancelled
from ..domain.model import Board, Entity, Point

MIL_MM = 0.0254
# Widths are grouped at 0.1 um, below fabrication resolution, to merge float noise.
WIDTH_GROUP_DIGITS = 4
SPACING_KINDS = ("track", "pad", "via", "polygon")
MAX_VERTICES = 200_000
MAX_SPACING_OBJECTS = 50_000
MAX_PAIR_BUDGET = 2_000_000
# Lighter than the D-tool measurement resolution; disclosed in the report notes.
BUFFER_QUAD_SEGS = 16


@dataclass(frozen=True)
class WidthRow:
    layer_id: str
    layer_name: str
    width_mm: float
    count: int
    total_mm: float


@dataclass(frozen=True)
class SpacingHit:
    first_index: int
    second_index: int
    first_net: str
    second_net: str
    distance_mm: float
    first_point: Point
    second_point: Point


@dataclass(frozen=True)
class SpacingReport:
    hits: list[SpacingHit]
    scanned: int
    skipped: int
    notes: tuple[str, ...]


def track_length_mm(obj: Entity) -> float:
    return sum(math.dist(p, q) for p, q in zip(obj.points, obj.points[1:]))


def width_table(board: Board) -> list[WidthRow]:
    """Distinct track widths per layer with segment count and total length."""
    names = {layer.id: layer.name for layer in board.layers}
    order = {layer.id: index for index, layer in enumerate(board.layers)}
    stats: dict[tuple[str, float], list] = {}
    for obj in board.objects:
        if obj.kind != "track" or not math.isfinite(obj.width) or obj.width < 0:
            continue
        length = track_length_mm(obj)
        if not math.isfinite(length):
            continue
        entry = stats.setdefault((obj.layer, round(obj.width, WIDTH_GROUP_DIGITS)), [0, 0.0])
        entry[0] += 1
        entry[1] += length
    rows = [
        WidthRow(layer, names.get(layer, layer), width, count, total)
        for (layer, width), (count, total) in stats.items()
    ]
    rows.sort(key=lambda r: (order.get(r.layer_id, len(order)), -r.total_mm, r.width_mm))
    return rows


def find_width_matches(
    board: Board, layer_id: str, width_mm: float, tolerance_mm: float
) -> list[int]:
    """Object indices of tracks matching a width within a tolerance."""
    if not math.isfinite(width_mm) or width_mm < 0:
        raise BoardError("线宽查询的目标值无效")
    if not math.isfinite(tolerance_mm) or tolerance_mm < 0:
        raise BoardError("线宽查询的公差无效")
    if layer_id and layer_id not in {layer.id for layer in board.layers}:
        raise BoardError("线宽查询的图层无效")
    tolerance = max(tolerance_mm, 1e-9)
    return [
        index
        for index, obj in enumerate(board.objects)
        if obj.kind == "track"
        and (not layer_id or obj.layer == layer_id)
        and math.isfinite(obj.width)
        and abs(obj.width - width_mm) <= tolerance
    ]


def _layer_kinds(board: Board) -> dict[str, str]:
    return {layer.id: layer.kind for layer in board.layers}


def _negative_layers(board: Board) -> set[str]:
    negative = set(board.import_report.get("negative_layers", []))
    for layer in board.layers:
        if any(
            ("负片铜层" in warning and layer.id.split("/")[-1] in warning)
            for warning in board.warnings
        ):
            negative.add(layer.id)
    return negative


def _occupied_geometry(obj: Entity):
    """Bulk variant of services.measurement.occupied_geometry.

    Tracks are buffered at a lower resolution and pads/vias keep their
    solid outline without drill subtraction; both differences are
    disclosed in the report notes.
    """
    if obj.properties.get("measurement_blocked"):
        raise BoardError(str(obj.properties["measurement_blocked"]))
    if (
        not math.isfinite(obj.width)
        or obj.width < 0
        or not math.isfinite(obj.drill)
        or obj.drill < 0
    ):
        raise BoardError("查询对象尺寸无效")
    if obj.kind == "track":
        points = obj.points
        if len(points) < 2 or not all(math.isfinite(v) for p in points for v in p):
            raise BoardError("走线路径缺少有效坐标")
        if len(points) > MAX_VERTICES:
            raise BoardError("单对象查询顶点过多")
        geometry = LineString(points)
        if obj.width > 0:
            geometry = geometry.buffer(
                obj.width / 2,
                quad_segs=BUFFER_QUAD_SEGS,
                cap_style=BufferCapStyle.round,
                join_style=BufferJoinStyle.round,
            )
        return geometry
    points = obj.contour()
    if len(points) + sum(len(ring) for ring in obj.holes) > MAX_VERTICES:
        raise BoardError("单对象查询顶点过多")
    if len(points) < 3 or not all(math.isfinite(v) for p in points for v in p):
        raise BoardError("查询对象轮廓缺少有效坐标")
    return Polygon(points, obj.holes)


def _pair_nets_ok(net_i: str, net_j: str, net_a: str, net_b: str, same_net: bool) -> bool:
    if net_i == net_j and not same_net:
        return False
    if net_a and net_b:
        return {net_i, net_j} == {net_a, net_b}
    if net_a:
        return net_a in (net_i, net_j)
    if net_b:
        return net_b in (net_i, net_j)
    return True


def _witness_points(a, b, distance: float) -> tuple[Point, Point]:
    if distance <= 1e-9:
        overlap = a.intersection(b)
        if not overlap.is_empty:
            point = overlap.representative_point()
            return (point.x, point.y), (point.x, point.y)
    first, second = nearest_points(a, b)
    return (first.x, first.y), (second.x, second.y)


def spacing_pairs(
    board: Board,
    layer_id: str = "",
    *,
    target_mm: float,
    tolerance_mm: float = 0.0,
    mode: str = "match",
    kinds: tuple[str, ...] = ("track",),
    net_a: str = "",
    net_b: str = "",
    same_net: bool = False,
    limit: int = 200,
    progress=None,
    cancelled=None,
) -> SpacingReport:
    """Same-layer copper pairs whose edge distance matches the query.

    mode "match": |distance - target| <= tolerance.
    mode "max": distance <= target (all pairs closer than the value).
    """
    if mode not in ("match", "max"):
        raise ValueError(f"Unsupported spacing mode: {mode}")
    if not math.isfinite(target_mm) or target_mm < 0:
        raise BoardError("线距查询的目标值无效")
    if not math.isfinite(tolerance_mm) or tolerance_mm < 0:
        raise BoardError("线距查询的公差无效")
    kinds = tuple(kinds)
    if not kinds or any(kind not in SPACING_KINDS for kind in kinds):
        raise BoardError("线距查询的对象类型无效")
    if not isinstance(limit, int) or limit < 1:
        raise BoardError("线距查询的结果上限无效")
    if net_a and net_b and net_a == net_b:
        same_net = True

    check = cancelled or (lambda: False)
    emit = progress or (lambda done, total, phase: None)

    layer_kinds = _layer_kinds(board)
    if layer_id:
        if layer_id not in layer_kinds:
            raise BoardError("线距查询的图层无效")
        if layer_kinds[layer_id] != "copper":
            raise BoardError("线距查询只支持铜层")
    negative = _negative_layers(board)
    copper_ids = [layer.id for layer in board.layers if layer.kind == "copper"]
    if layer_id in negative or (not layer_id and any(lid in negative for lid in copper_ids)):
        raise BoardError(
            "选中负片铜层尚未反相重建，不能给出可靠铜边距离；请换用已解析正片层。"
        )
    if any("负片" in warning for warning in board.warnings) and not negative:
        raise BoardError("导入说明包含负片铜层限制，拒绝不确定的铜边线距查询。")

    candidates = [
        index
        for index, obj in enumerate(board.objects)
        if obj.kind in kinds
        and (
            (obj.layer == layer_id)
            if layer_id
            else (layer_kinds.get(obj.layer) == "copper")
        )
    ]
    if not candidates:
        return SpacingReport([], 0, 0, ("所选范围没有可查询的铜对象。",))
    if len(candidates) > MAX_SPACING_OBJECTS:
        raise BoardError(
            f"查询对象数量过多（{len(candidates):,}），请缩小图层或对象类型范围。"
        )

    kept: list[int] = []
    geometries = []
    skipped = 0
    zero_width = False
    for step, index in enumerate(candidates):
        if check():
            raise ImportCancelled("已取消线距查询")
        if step % 500 == 0:
            emit(step, len(candidates), "geometry")
        obj = board.objects[index]
        try:
            geometry = _occupied_geometry(obj)
        except BoardError:
            skipped += 1
            continue
        if geometry.is_empty or not geometry.is_valid:
            skipped += 1
            continue
        if obj.kind == "track" and obj.width <= 0:
            zero_width = True
        kept.append(index)
        geometries.append(geometry)

    nets = [board.objects[index].net for index in kept]
    tree = STRtree(geometries)
    radius = target_mm + tolerance_mm if mode == "match" else target_mm
    hits: list[SpacingHit] = []
    budget = 0
    for step, geometry in enumerate(geometries):
        if check():
            raise ImportCancelled("已取消线距查询")
        if step % 200 == 0:
            emit(step, len(geometries), "pairs")
        query = geometry.buffer(radius) if radius > 0 else geometry
        if query.is_empty:
            continue
        for other in tree.query(query):
            j = int(other)
            if j <= step:
                continue
            if not _pair_nets_ok(nets[step], nets[j], net_a, net_b, same_net):
                continue
            budget += 1
            if budget > MAX_PAIR_BUDGET:
                raise BoardError("候选对象对过多，请减小目标间距或缩小查询范围。")
            distance = float(geometry.distance(geometries[j]))
            matched = (
                abs(distance - target_mm) <= tolerance_mm + 1e-12
                if mode == "match"
                else distance <= target_mm + 1e-12
            )
            if not matched:
                continue
            first_point, second_point = _witness_points(geometry, geometries[j], distance)
            hits.append(
                SpacingHit(
                    kept[step], kept[j], nets[step], nets[j], distance, first_point, second_point
                )
            )

    hits.sort(key=lambda hit: (hit.distance_mm, hit.first_index, hit.second_index))
    total_hits = len(hits)
    del hits[limit:]
    notes = [
        "基于当前导入二维几何的近似查询，非 DRC/DFM，也不是原设计规则数值。",
        "圆/圆弧按离散多边形近似，缓冲分辨率低于 D 键边缘测量。",
        "焊盘/过孔按外轮廓计算，未扣除孔内空洞，与 D 键结果可能略有差异。",
        "查询覆盖所选层的全部铜对象，与当前图层显示开关无关。",
    ]
    if zero_width:
        notes.append("包含零宽走线：其距离按中心线计算。")
    if skipped:
        notes.append(f"跳过 {skipped} 个几何无效或受限对象，结果可能不含它们。")
    if total_hits > len(hits):
        notes.append(f"匹配 {total_hits:,} 对，仅返回距离最小的前 {len(hits):,} 对。")
    return SpacingReport(hits, len(kept), skipped, tuple(notes))
