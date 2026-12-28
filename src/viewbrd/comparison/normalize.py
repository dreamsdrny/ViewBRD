"""Layer mapping, physical instance grouping and exact geometric fingerprints."""

from collections import defaultdict
from dataclasses import replace
import hashlib
import json

from ..domain.errors import BoardError
from .model import Record


def suggest_layer_mapping(before, after):
    """Only unambiguous names/types. Never guess by array position."""
    result, used = {}, set()
    for layer in before.layers:
        candidates = [l for l in after.layers if l.kind == layer.kind and l.id == layer.id]
        if not candidates:
            candidates = [l for l in after.layers if l.kind == layer.kind and l.name == layer.name]
        if len(candidates) == 1 and candidates[0].id not in used:
            result[layer.id] = candidates[0].id
            used.add(candidates[0].id)
    return result


def validate_mapping(before, after, mapping):
    a, b = {l.id: l for l in before.layers}, {l.id: l for l in after.layers}
    if len(set(mapping.values())) != len(mapping):
        raise BoardError("图层映射必须一对一，不能合并多个源图层")
    for x, y in mapping.items():
        if x not in a or y not in b or a[x].kind != b[y].kind:
            raise BoardError(f"无效图层映射或图层类型不同：{x} → {y}")


def aligned_board(board, alignment):
    if not (alignment.dx or alignment.dy or alignment.angle):
        return board
    objects = []
    for obj in board.objects:
        x, y = alignment.point(obj.x, obj.y)
        objects.append(replace(
            obj, x=x, y=y,
            rotation=(obj.rotation + alignment.angle) % 360,
            points=[alignment.point(*p) for p in obj.points],
            holes=[[alignment.point(*p) for p in ring] for ring in obj.holes],
        ))
    return replace(board, objects=objects)


def physical_records(board):
    """Source keys are used ONLY inside one input to reunite per-layer instances."""
    via_sources = {o.properties.get("source_key") for o in board.objects if o.kind == "via"}
    via_sources.discard(None)
    groups = defaultdict(list)
    for index, obj in enumerate(board.objects):
        source = obj.properties.get("source_key")
        kind = obj.kind
        if obj.properties.get("physical_kind") == "via" or (source is not None and source in via_sources and kind == "pad"):
            kind = "via"
        if kind in ("via", "pad"):
            identity = obj.properties.get("via_id") if kind == "via" else None
            identity = identity or source
            # No provenance: merge only distinct layer instances at the same placement.
            if identity is None:
                identity = (obj.refdes, obj.pin, obj.x, obj.y, obj.drill, obj.properties.get("padstack", ""))
            key = (kind, identity, obj.refdes, obj.pin)
            # Preserve same-layer duplicates without collapsing their multiplicity.
            slot = 0
            while any(board.objects[i].layer == obj.layer for i in groups[(*key, slot)]):
                slot += 1
            groups[(*key, slot)].append(index)
        else:
            groups[(kind, index)].append(index)
    return [Record(f"{key[0]}-{n}", key[0], tuple(indices), tuple(board.objects[i] for i in indices),
                   board.objects[indices[0]].refdes, board.objects[indices[0]].pin)
            for n, (key, indices) in enumerate(groups.items())]


def canonical_path(points, closed=False):
    pts = tuple((0.0 if x == 0 else x, 0.0 if y == 0 else y) for x, y in points)
    if closed and len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    if not closed:
        return min(pts, pts[::-1])
    if not pts:
        return pts
    # Minimal cyclic rotation (Booth), linear even on large repeated polygons.
    def rotate(seq):
        doubled, i, j, k, n = seq + seq, 0, 1, 0, len(seq)
        while i < n and j < n and k < n:
            a, b = doubled[i + k], doubled[j + k]
            if a == b:
                k += 1
                continue
            if a > b:
                i = i + k + 1
                if i <= j:
                    i = j + 1
            else:
                j = j + k + 1
                if j <= i:
                    j = i + 1
            k = 0
        start = min(i, j)
        return doubled[start:start + n]
    return min(rotate(pts), rotate(pts[::-1]))


def entity_signature(obj, layer, geometry_only=False):
    closed = obj.kind in ("pad", "via", "polygon", "component") or (obj.points and obj.points[0] == obj.points[-1])
    if obj.kind == "component":
        geometry = (obj.x, obj.y, obj.rotation % 360, obj.package, obj.properties.get("side", obj.layer))
    elif obj.kind == "text":
        geometry = (obj.x, obj.y, obj.rotation % 360, obj.height, obj.text,
                    obj.properties.get("justify", "LEFT"), obj.properties.get("mirrored", False))
    else:
        geometry = (canonical_path(obj.contour(), closed), tuple(sorted(canonical_path(r, True) for r in obj.holes)),
                    obj.width if obj.kind in ("track", "silk", "outline") else 0, obj.drill)
    # The exact fast path must include every attribute tested by changed_fields;
    # otherwise identical copper geometry can hide a via type/nominal size edit.
    semantic = () if geometry_only else (
        obj.net, obj.package, obj.properties.get("padstack", ""), obj.properties.get("plated"),
        obj.properties.get("start_layer", ""), obj.properties.get("end_layer", ""), obj.properties.get("via_type"),
        obj.width if obj.kind in ("track", "outline", "silk", "pad", "via") else None,
        obj.height if obj.kind in ("track", "outline", "silk", "pad", "via", "text") else None,
        obj.rotation % 360 if obj.kind in ("pad", "text") else None,
        (obj.x, obj.y) if obj.kind in ("pad", "via") else None,
        obj.properties.get("justify"), obj.properties.get("mirrored"),
    )
    return layer, geometry, semantic


def fingerprint(record, layer_ids, geometry_only=False):
    # No rounding: exact hash is only the fast path; tolerances are checked later.
    values = sorted((entity_signature(o, layer_ids.get(o.layer, o.layer), geometry_only) for o in record.entities), key=repr)
    return hashlib.sha256(json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode()).digest()
