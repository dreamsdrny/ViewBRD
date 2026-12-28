"""Bounded spatial jobs for large boards; tile context prevents false edge slivers."""

from collections import OrderedDict
import math

from shapely import STRtree, union_all
from shapely.errors import GEOSException
from shapely.geometry import box

from ..domain.errors import BoardError, ImportCancelled
from .geometry import delta_regions, empty_geometry, geometry, pieces, serialize_regions
from .model import Difference

TILE_MM = 10.0
MAX_TILES = 4096
MAX_TILE_VERTICES = 300_000
MAX_TILE_OBJECTS = 8000


def compare_regions(baseline, target, states_a, states_b, mapping, blocked_a, blocked_b, options, checkpoint, publish):
    groups, changed = {}, {}
    for side, board, states in (("a", baseline, states_a), ("b", target, states_b)):
        layer_kinds = {l.id: l.kind for l in board.layers}
        for i, obj in enumerate(board.objects):
            if i % 200 == 0:
                checkpoint()
            if obj.kind in ("component", "text") or obj.layer in (blocked_a if side == "a" else blocked_b):
                continue
            lid = mapping.get(obj.layer, "baseline-unmapped:" + obj.layer) if side == "a" else obj.layer
            kind = "copper" if layer_kinds[obj.layer] == "copper" and obj.kind in ("track", "pad", "via", "polygon") else obj.kind
            key = lid, kind
            groups.setdefault(key, {"a": [], "b": []})[side].append(i)
            if i in states:
                changed.setdefault(key, []).append(obj.bounds())
    differences, ignored = [], 0
    for key in sorted(changed):
        checkpoint()
        publish(f"几何分块：{key[0]} / {key[1]}…")
        tiles = set()
        overflow = False
        for bounds in changed[key]:
            x0, y0, x1, y1 = (math.floor(v / TILE_MM) for v in bounds)
            if (x1 - x0 + 1) * (y1 - y0 + 1) > MAX_TILES:
                overflow = True
                break
            tiles.update((x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1))
            if len(tiles) > MAX_TILES:
                overflow = True
                break
        if overflow:
            differences.append(Difference(f"region-limit-{key}", "unsupported", key[1], key[0],
                                          {"layer": key[0]}, {"layer": key[0]},
                                          note="区域跨度超过安全预算，保留对象级结果，不声明几何一致。"))
            continue
        jobs = []
        for side, board in (("a", baseline), ("b", target)):
            indices = groups[key][side]
            jobs.append((side, board, indices, STRtree([box(*board.objects[i].bounds()) for i in indices]), OrderedDict()))
        for tile_number, (x, y) in enumerate(sorted(tiles)):
            checkpoint()
            if tile_number % 10 == 0:
                publish(f"几何分块：{key[0]} · {tile_number + 1}/{len(tiles)}")
            tile = box(x * TILE_MM, y * TILE_MM, (x + 1) * TILE_MM, (y + 1) * TILE_MM)
            # Compare with a halo before cropping. Tolerance near tile edges sees
            # the adjacent context, instead of inventing artificial differences.
            context = tile.buffer(max(options.geometry_tolerance_mm * 2, 1e-8), join_style="mitre")
            values, source_indices = [], []
            try:
                for side, board, indices, tree, cache in jobs:
                    hits = [indices[int(j)] for j in tree.query(context)]
                    if len(hits) > MAX_TILE_OBJECTS:
                        raise BoardError("局部对象数超过安全预算")
                    local, vertices = [], 0
                    for index in hits:
                        checkpoint()
                        obj = board.objects[index]
                        vertices += len(obj.points) + sum(len(r) for r in obj.holes)
                        if vertices > MAX_TILE_VERTICES:
                            raise BoardError("局部顶点数超过安全预算；未丢弃或修补后宣称一致")
                        if index not in cache:
                            cache[index] = geometry(obj)
                            if len(cache) > 256:
                                cache.popitem(last=False)
                        local.append(cache[index].intersection(context))
                    values.append(union_all(local) if local else empty_geometry())
                    source_indices.append(tuple(i for i in hits if i in (states_a if side == "a" else states_b)))
                regions, count = delta_regions(*values, options.geometry_tolerance_mm)
                ignored += count
                cropped = []
                # Serialized pieces are cropped individually; bounded local jobs
                # never merge across the full board or infer net connectivity.
                from shapely.geometry import LineString, Polygon

                for region in regions:
                    g = Polygon(region["points"], region["holes"]) if region["type"] == "polygon" else LineString(region["points"])
                    for part in pieces(g.intersection(tile)):
                        cropped.extend(serialize_regions(part, region["status"]))
                if cropped:
                    differences.append(Difference(f"region-{key}-{x}-{y}", "region", key[1], f"{key[0]} · 区域 ({x},{y})",
                                                  {"layer": key[0]}, {"layer": key[0]}, ["occupied_geometry"],
                                                  *source_indices, tuple(tile.bounds), note="10 mm 空间分块；相邻分块可能属于同一处修改，区域条数不是物理对象数。基于导入二维几何。", regions=cropped))
            except ImportCancelled:
                raise
            except (BoardError, GEOSException, ValueError) as exc:
                differences.append(Difference(f"region-error-{key}-{x}-{y}", "unsupported", key[1], f"{key[0]} · 区域 ({x},{y})",
                                              {"layer": key[0]}, {"layer": key[0]}, bounds=tuple(tile.bounds), note=f"几何差分不可判定：{exc}"))
    return differences, ignored
