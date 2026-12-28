"""Deterministic semantic + localized vector revision comparison."""

from collections import Counter, defaultdict, deque
from dataclasses import replace
from copy import deepcopy
import math

from shapely import STRtree, union_all
from shapely.errors import GEOSException
from shapely.geometry import LineString, box

from ..domain.errors import BoardError, ImportCancelled
from .geometry import equivalent, geometry
from .model import ComparisonOptions, ComparisonResult, Difference
from .normalize import aligned_board, fingerprint, physical_records, suggest_layer_mapping, validate_mapping
from .regions import compare_regions


def record_bounds(record):
    boxes = [o.bounds() for o in record.entities]
    return min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)


def merged_bounds(*values):
    values = [v for v in values if v is not None]
    if not values:
        return None
    return min(v[0] for v in values), min(v[1] for v in values), max(v[2] for v in values), max(v[3] for v in values)


def describe(record):
    if record is None:
        return {}
    obj = record.entities[0]
    result = {"label": record.label, "kind": record.kind, "refdes": record.refdes, "pin": record.pin,
              "layers": sorted({o.layer for o in record.entities}), "nets": sorted({o.net for o in record.entities}),
              "x_mm": obj.x, "y_mm": obj.y, "rotation_deg": obj.rotation % 360,
              "package": obj.package, "text": obj.text, "bounds_mm": record_bounds(record),
              "instances": []}
    for o in record.entities:
        result["instances"].append({"object_id": o.id, "layer": o.layer, "net": o.net, "x_mm": o.x, "y_mm": o.y,
                                    "width_mm": o.width, "height_mm": o.height, "drill_mm": o.drill,
                                    "rotation_deg": o.rotation % 360, "package": o.package, "text": o.text,
                                    "shape": o.shape, "points_mm": o.points, "holes_mm": o.holes,
                                    "properties": {k: v for k, v in o.properties.items() if k in (
                                        "padstack", "plated", "side", "start_layer", "end_layer", "via_type", "justify", "mirrored")}})
    return result


def angle_distance(a, b):
    return abs((a - b + 180) % 360 - 180)


def has_multiplicity(records, geoms):
    """Adjacent line capsules overlap at joins: test centerlines, not their buffers."""
    if records and records[0].kind in ("track", "outline", "silk"):
        paths = [LineString(r.entities[0].points) for r in records]
        return sum(p.length for p in paths) > union_all(paths).length + 1e-9
    return sum(g.area for g in geoms) > union_all(geoms).area + 1e-9


def representation_equivalent(records, geoms, other, other_geom):
    if records and records[0].kind in ("track", "outline", "silk"):
        paths = union_all([LineString(r.entities[0].points) for r in records])
        return paths.equals(LineString(other.entities[0].points))
    return equivalent(union_all(geoms), other_geom, 0)


def changed_fields(a, b, mapping, options):
    fields = []
    x, y = a.entities[0], b.entities[0]
    if {mapping.get(o.layer, "baseline:" + o.layer) for o in a.entities} != {o.layer for o in b.entities}:
        fields.append("layer")
    if {o.net for o in a.entities} != {o.net for o in b.entities}:
        fields.append("net")
    if a.kind in ("component", "pad", "via", "text"):
        if math.dist((x.x, x.y), (y.x, y.y)) > options.position_tolerance_mm:
            fields.append("position")
        if a.kind != "via" and angle_distance(x.rotation, y.rotation) > options.angle_tolerance_deg:
            fields.append("rotation")
    if a.kind == "component":
        if x.package != y.package:
            fields.append("package")
        if x.properties.get("side", mapping.get(x.layer, x.layer)) != y.properties.get("side", y.layer):
            fields.append("side")
        return fields
    if abs(x.drill - y.drill) > options.dimension_tolerance_mm:
        fields.append("drill")
    for key in ("padstack", "plated", "via_type", "justify", "mirrored"):
        if x.properties.get(key) != y.properties.get(key):
            fields.append(key)
    for key in ("start_layer", "end_layer"):
        if mapping.get(x.properties.get(key), x.properties.get(key)) != y.properties.get(key):
            fields.append(key)
    if a.kind == "text" and x.text != y.text:
        fields.append("text")
    # Match per-layer attributes, independent from source IDs and layer array order.
    aa = {mapping.get(o.layer, "baseline:" + o.layer): o for o in a.entities}
    bb = {o.layer: o for o in b.entities}
    if not aa.keys() & bb.keys():
        # Moving an object to a different layer must not hide concurrent shape
        # or size edits just because there is no common layer to iterate.
        for key in ("width", "height"):
            if abs(getattr(x, key) - getattr(y, key)) > options.dimension_tolerance_mm:
                fields.append(key)
        if a.kind != "text" and not equivalent(geometry(x), geometry(y), options.geometry_tolerance_mm):
            fields.append("geometry")
    for lid in aa.keys() & bb.keys():
        p, q = aa[lid], bb[lid]
        if p.net != q.net:
            fields.append("net")
        for key in ("drill",):
            if abs(getattr(p, key) - getattr(q, key)) > options.dimension_tolerance_mm:
                fields.append(key)
        if a.kind in ("track", "outline", "silk", "text", "pad", "via"):
            for key in (("height",) if a.kind == "text" else ("width", "height")):
                if abs(getattr(p, key) - getattr(q, key)) > options.dimension_tolerance_mm:
                    fields.append(key)
        for key in ("padstack", "plated", "via_type", "justify", "mirrored"):
            if p.properties.get(key) != q.properties.get(key):
                fields.append(key)
        for key in ("start_layer", "end_layer"):
            if mapping.get(p.properties.get(key), p.properties.get(key)) != q.properties.get(key):
                fields.append(key)
        if a.kind == "text":
            if p.text != q.text:
                fields.append("text")
        else:
            # Width is already independently tested; outline pen widths aren't board-edge geometry.
            if fingerprint(replace(a, entities=(p,)), {p.layer: lid}, True) != fingerprint(replace(b, entities=(q,)), {}, True):
                if not equivalent(geometry(p), geometry(q), options.geometry_tolerance_mm):
                    fields.append("geometry")
    return list(dict.fromkeys(fields))


def relative_child(record, target_component, base_component, mapping):
    """Compare child shape in its owner's frame, suppressing placement cascades."""
    p, q = target_component.entities[0], base_component.entities[0]
    # A no-op subtraction/addition can change the last floating-point bit.
    # Never manufacture fingerprint differences for unchanged placements.
    if (p.x, p.y, p.rotation % 360, p.properties.get("side", p.layer)) == (
        q.x, q.y, q.rotation % 360, q.properties.get("side", mapping.get(q.layer, q.layer))
    ):
        return record
    pa, qa = math.radians(-p.rotation), math.radians(q.rotation)
    pc, ps, qc, qs = math.cos(pa), math.sin(pa), math.cos(qa), math.sin(qa)
    mirror = p.properties.get("side", p.layer) != q.properties.get("side", mapping.get(q.layer, q.layer))

    def point(x, y):
        x, y = x - p.x, y - p.y
        x, y = pc * x - ps * y, ps * x + pc * y
        if mirror:
            x = -x
        return qc * x - qs * y + q.x, qs * x + qc * y + q.y

    objects = []
    for obj in record.entities:
        x, y = point(obj.x, obj.y)
        objects.append(replace(obj, x=x, y=y, rotation=(q.rotation + (-1 if mirror else 1) * (obj.rotation - p.rotation)) % 360,
                               points=[point(*v) for v in obj.points], holes=[[point(*v) for v in r] for r in obj.holes]))
    return replace(record, entities=tuple(objects))


def compare_boards(baseline, target, options=None, *, progress=None, cancelled=None, sources=None):
    options = options or ComparisonOptions()
    options.validate()
    check = cancelled or (lambda: False)
    publish = progress or (lambda message: None)

    def checkpoint():
        if check():
            raise ImportCancelled("已取消版本核对")

    checkpoint()
    original_target = target
    mapping = dict(suggest_layer_mapping(baseline, target) if options.layer_mapping is None else options.layer_mapping)
    validate_mapping(baseline, target, mapping)
    # The result owns its mapping/provenance. Later edits to caller dictionaries
    # must not retrospectively change an already computed Excel report.
    options = replace(options, layer_mapping=dict(mapping))
    sources = deepcopy(sources) if sources is not None else {}
    before_layer_ids = {l.id: mapping.get(l.id, "baseline-unmapped:" + l.id) for l in baseline.layers}
    target = aligned_board(target, options.alignment)
    before, after = physical_records(baseline), physical_records(target)
    original_after = {r.key: r for r in after}
    differences, bs, ts, ignored = [], {}, {}, Counter()
    limitations = ["仅核对已导入的二维设计子集；未发现差异不代表原 BRD 完全一致。",
                   "显示颜色、可见性、内部对象 ID 不参与比较；隐藏层仍参与。",
                   "完整逻辑网表、叠层厚度/材料、约束、未导入属性不在当前比较范围；网络归属不等于物理连通验证。"]
    if not options.region_diff:
        limitations.append("本次未启用几何区域差分，仅输出对象级变化。")
    for name, board in (("基准", baseline), ("目标", target)):
        limitations.extend(f"{name}：{text}" for text in board.import_report.get("limitations", []))
        limitations.extend(f"{name}：{text}" for text in board.warnings)
    negative_a = set(baseline.import_report.get("negative_layers", []))
    negative_b = set(target.import_report.get("negative_layers", []))
    for board, negative in ((baseline, negative_a), (target, negative_b)):
        # Older explicit JSON may only carry textual provenance warnings.
        for layer in board.layers:
            if layer.kind == "copper" and any("负片铜层" in w and layer.id.split("/")[-1] in w for w in board.warnings):
                negative.add(layer.id)
    blocked = negative_a | {a for a, b in mapping.items() if b in negative_b}
    blocked_targets = negative_b | {mapping[a] for a in blocked if a in mapping}

    def add(status, kind, label, a=None, b=None, fields=(), note="", parent="", regions=None):
        actual = original_after.get(b.key, b) if b else None
        entry = Difference(f"diff-{len(differences) + 1}", status, kind, label,
                           describe(a), describe(actual), list(fields), a.indices if a else (), actual.indices if actual else (),
                           merged_bounds(record_bounds(a) if a else None, record_bounds(actual) if actual else None),
                           parent, note, regions or [])
        if actual and (options.alignment.dx or options.alignment.dy or options.alignment.angle):
            entry.after["original_coordinates"] = [
                {"object_id": original_target.objects[i].id, "x_mm": original_target.objects[i].x,
                 "y_mm": original_target.objects[i].y, "rotation_deg": original_target.objects[i].rotation}
                for i in actual.indices
            ]
        if a and actual and kind in ("component", "pad", "via", "text"):
            p, q = a.entities[0], actual.entities[0]
            entry.after["delta_from_baseline"] = {
                "dx_mm": q.x - p.x, "dy_mm": q.y - p.y,
                "rotation_deg": (q.rotation - p.rotation + 180) % 360 - 180,
            }
        differences.append(entry)
        for record, states in ((a, bs), (actual, ts)):
            if record:
                for index in record.indices:
                    states[index] = status
        return entry

    publish("核对图层映射、层序及导入质量…")
    la, lb = {l.id: l for l in baseline.layers}, {l.id: l for l in target.layers}
    cu_a, cu_b = [l.id for l in baseline.layers if l.kind == "copper"], [l.id for l in target.layers if l.kind == "copper"]
    order_a = [mapping[l] for l in cu_a if l in mapping]
    order_b = [l for l in cu_b if l in mapping.values()]
    if order_a != order_b:
        differences.append(Difference("layer-order", "modified", "layer", "铜层顺序变化", {"order": cu_a}, {"order": cu_b}, ["order"]))
    for lid, layer in la.items():
        mapped = mapping.get(lid)
        if mapped is None:
            differences.append(Difference(f"layer-a-{lid}", "unresolved", "layer", lid, {"layer": lid}, {}, note="未映射基准图层；可能删除或改名，请确认映射。"))
        elif (layer.name, layer.role) != (lb[mapped].name, lb[mapped].role):
            differences.append(Difference(f"layer-m-{lid}", "modified", "layer", lid, {"name": layer.name, "role": layer.role},
                                          {"name": lb[mapped].name, "role": lb[mapped].role}, ["name/role"]))
    for lid in sorted(lb.keys() - set(mapping.values())):
        differences.append(Difference(f"layer-b-{lid}", "unresolved", "layer", lid, {}, {"layer": lid}, note="未映射目标图层；可能新增或改名，请确认映射。"))
    if blocked or negative_b:
        limitations.append("负片平面层未重建真实铜面；仅比较已解析对象/参数，禁止把其区域结果当作真实铜面增删。")
        for lid in sorted(blocked | negative_b):
            differences.append(Difference(f"negative-{lid}", "unsupported", "layer", lid, note="负片平面层：真实铜面差分不可判定。"))

    # Index semantic owners before any proximity matching.
    refs_a, refs_b = defaultdict(list), defaultdict(list)
    for records, refs in ((before, refs_a), (after, refs_b)):
        for r in records:
            if r.kind == "component":
                refs[r.refdes].append(r)
    parents, owner_pairs = {}, {}
    used_a, used_b = set(), set()
    publish("核对元件、物理焊盘及过孔…")
    for ref in sorted(refs_a.keys() | refs_b.keys()):
        checkpoint()
        aa, bb = refs_a[ref], refs_b[ref]
        if not ref or len(aa) > 1 or len(bb) > 1:
            for a in aa:
                add("unresolved", "component", ref or "空位号", a=a, note="空/重复位号不能唯一匹配。")
                used_a.add(a.key)
            for b in bb:
                add("unresolved", "component", ref or "空位号", b=b, note="空/重复位号不能唯一匹配。")
                used_b.add(b.key)
            continue
        a, b = (aa[0] if aa else None), (bb[0] if bb else None)
        if a:
            used_a.add(a.key)
        if b:
            used_b.add(b.key)
        fields = changed_fields(a, b, mapping, options) if a and b else []
        if fields or not (a and b):
            entry = add("modified" if a and b else "deleted" if a else "added", "component", ref, a, b, fields)
            parents[ref] = entry.id
        if a and b:
            owner_pairs[ref] = (a, b)
            if not fields and fingerprint(a, before_layer_ids) != fingerprint(b, {}):
                ignored["object_pairs_within_tolerance"] += 1
    # Normalize target children only for semantic matching; outputs/rendering retain world coordinates.
    comparison_after = []
    inherited = set()
    for r in after:
        if r.refdes in owner_pairs and r.kind in ("pad", "silk", "text"):
            a, b = owner_pairs[r.refdes]
            r = relative_child(r, b, a, mapping)
            p, q = a.entities[0], b.entities[0]
            if r.refdes in parents and ((p.x, p.y, p.rotation % 360) != (q.x, q.y, q.rotation % 360)
                                        or p.properties.get("side", mapping.get(p.layer, p.layer)) != q.properties.get("side", q.layer)):
                inherited.add(r.key)
        comparison_after.append(r)
    after = comparison_after

    def pair(a, b):
        checkpoint()
        used_a.add(a.key)
        used_b.add(b.key)
        try:
            fields = changed_fields(a, b, mapping, options)
        except (BoardError, GEOSException, ValueError) as exc:
            add("unsupported", a.kind, a.label, a, b, note=str(exc), parent=parents.get(a.refdes, ""))
            return
        if fields:
            add("modified", a.kind, a.label, a, b, fields, parent=parents.get(a.refdes, ""))
        elif b.key in inherited:
            add("modified", a.kind, a.label, a, b, ["owner_placement"], "随所属元件移动/旋转/翻面；局部形状未变。", parents.get(a.refdes, ""))
        elif fingerprint(a, before_layer_ids) != fingerprint(b, {}):
            ignored["object_pairs_within_tolerance"] += 1

    # Pins are semantic identity even when layer/net changes. Never trust cross-file source keys.
    pins_a, pins_b = defaultdict(list), defaultdict(list)
    for records, pins, used in ((before, pins_a, used_a), (after, pins_b, used_b)):
        for r in records:
            if r.key not in used and r.kind == "pad" and r.refdes and r.pin:
                pins[(r.refdes, r.pin)].append(r)
    for key in sorted(pins_a.keys() | pins_b.keys()):
        aa, bb = pins_a[key], pins_b[key]
        if len(aa) == len(bb) == 1 and len(refs_a[key[0]]) <= 1 and len(refs_b[key[0]]) <= 1:
            pair(aa[0], bb[0])
        elif len(aa) > 1 or len(bb) > 1 or len(refs_a[key[0]]) > 1 or len(refs_b[key[0]]) > 1:
            for records, used, side in ((aa, used_a, "a"), (bb, used_b, "b")):
                for r in records:
                    used.add(r.key)
                    add("unresolved", "pad", r.label, a=r if side == "a" else None, b=r if side == "b" else None,
                        note="位号/引脚重复，不能唯一匹配。", parent=parents.get(r.refdes, ""))

    publish("指纹匹配与共线路径归一化…")
    exact = defaultdict(deque)
    for r in after:
        if r.key not in used_b:
            exact[(r.kind, r.refdes, r.pin, fingerprint(r, {}))].append(r)
    for n, r in enumerate(before):
        if n % 200 == 0:
            checkpoint()
        if r.key not in used_a:
            bucket = exact[(r.kind, r.refdes, r.pin, fingerprint(r, before_layer_ids))]
            if bucket:
                b = bucket.popleft()
                used_a.add(r.key)
                used_b.add(b.key)
                if b.key in inherited:
                    add("modified", r.kind, r.label, r, b, ["owner_placement"], "随所属元件变化；局部图形未变。", parents.get(r.refdes, ""))

    # Representation-only split/merge: compare connected local groups with identical semantics.
    group_a, group_b = defaultdict(list), defaultdict(list)
    for records, groups, used, layers in ((before, group_a, used_a, before_layer_ids), (after, group_b, used_b, {})):
        for r in records:
            if r.key not in used and r.kind in ("track", "outline", "silk", "polygon"):
                o = r.entities[0]
                lid = layers.get(o.layer, o.layer)
                groups[(r.kind, lid, o.net, r.refdes, o.width if r.kind != "polygon" else 0)].append(r)
    for key in sorted(group_a.keys() & group_b.keys()):
        aa, bb = group_a[key], group_b[key]
        # Avoid whole-board unions: work in touching components, preserving duplicate multiplicity.
        try:
            geoms_b = [geometry(r.entities[0]) for r in bb]
            tree = STRtree(geoms_b)
            for a in aa:
                checkpoint()
                if a.key in used_a:
                    continue
                ga = geometry(a.entities[0])
                hits = [int(i) for i in tree.query(ga, predicate="intersects") if bb[int(i)].key not in used_b]
                if len(hits) > 1 and len(hits) <= 200 and representation_equivalent([bb[i] for i in hits], [geoms_b[i] for i in hits], a, ga):
                    # A duplicate overlapping representation is a design/object multiplicity change, not a split.
                    if has_multiplicity([bb[i] for i in hits], [geoms_b[i] for i in hits]):
                        continue
                    used_a.add(a.key)
                    used_b.update(bb[i].key for i in hits)
                    ignored["equivalent_split_merge_groups"] += 1
            # Reverse direction handles merged paths and repartitioned polygons.
            geoms_a = [geometry(r.entities[0]) for r in aa]
            tree_a = STRtree(geoms_a)
            for i, b in enumerate(bb):
                checkpoint()
                if b.key in used_b:
                    continue
                gb = geoms_b[i]
                hits = [int(j) for j in tree_a.query(gb, predicate="intersects") if aa[int(j)].key not in used_a]
                if len(hits) > 1 and len(hits) <= 200 and representation_equivalent([aa[j] for j in hits], [geoms_a[j] for j in hits], b, gb):
                    if has_multiplicity([aa[j] for j in hits], [geoms_a[j] for j in hits]):
                        continue
                    used_b.add(b.key)
                    used_a.update(aa[j].key for j in hits)
                    ignored["equivalent_split_merge_groups"] += 1
        except ImportCancelled:
            raise
        except (BoardError, GEOSException, ValueError):
            pass  # Per-record handling below records unsupported geometry explicitly.

    # A unique geometry-only match identifies net/layer changes even in dense
    # via arrays. Both directions must be unique, not just the nearest candidate.
    for omit_layers in (False, True):
        fa, fb = defaultdict(list), defaultdict(list)
        for records, groups, used, layers in ((before, fa, used_a, before_layer_ids), (after, fb, used_b, {})):
            for r in records:
                if r.key not in used:
                    ids = {o.layer: "*" for o in r.entities} if omit_layers else layers
                    groups[(r.kind, r.refdes, r.pin, fingerprint(r, ids, True))].append(r)
        for identity in sorted(fa.keys() & fb.keys(), key=repr):
            if len(fa[identity]) == len(fb[identity]) == 1:
                pair(fa[identity][0], fb[identity][0])

    publish("局部候选匹配（歧义保留待确认）…")
    # Hole diameter/span changes in dense arrays still have a unique placement;
    # requiring identical outlines here would turn them into proximity ambiguity.
    placement_a, placement_b = defaultdict(list), defaultdict(list)
    for records, groups, used in ((before, placement_a, used_a), (after, placement_b, used_b)):
        for r in records:
            if r.kind == "via" and r.key not in used:
                obj = r.entities[0]
                groups[(obj.x, obj.y)].append(r)
    for key in sorted(placement_a.keys() & placement_b.keys()):
        if len(placement_a[key]) == len(placement_b[key]) == 1:
            pair(placement_a[key][0], placement_b[key][0])
    # Spatial boxes, not all-pairs. Semantic owner is hard only when explicitly known.
    buckets_a, buckets_b = defaultdict(list), defaultdict(list)
    for records, buckets, used in ((before, buckets_a, used_a), (after, buckets_b, used_b)):
        for r in records:
            if r.key not in used:
                buckets[(r.kind, r.refdes, r.pin)].append(r)
    for key in sorted(buckets_a.keys() | buckets_b.keys()):
        aa, bb = buckets_a[key], buckets_b[key]
        candidates_a, candidates_b = defaultdict(list), defaultdict(list)
        if aa and bb:
            boxes_b = [box(*record_bounds(r)) for r in bb]
            tree = STRtree(boxes_b)
            for i, a in enumerate(aa):
                checkpoint()
                bounds = record_bounds(a)
                radius = options.match_radius_mm
                for raw_j in tree.query(box(bounds[0] - radius, bounds[1] - radius, bounds[2] + radius, bounds[3] + radius)):
                    j = int(raw_j)
                    b = bb[j]
                    # Same exact geometry can still have changed layer/network.
                    pa, pb = a.entities[0], b.entities[0]
                    if a.kind in ("via", "pad", "text") and math.dist((pa.x, pa.y), (pb.x, pb.y)) > radius:
                        continue
                    candidates_a[i].append(j)
                    candidates_b[j].append(i)
        ambiguous_a, ambiguous_b = set(), set()
        for i, js in candidates_a.items():
            if len(js) == 1 and len(candidates_b[js[0]]) == 1:
                pair(aa[i], bb[js[0]])
            else:
                ambiguous_a.add(i)
                ambiguous_b.update(js)
        for side, records, used, ambiguous in (("a", aa, used_a, ambiguous_a), ("b", bb, used_b, ambiguous_b)):
            for i, r in enumerate(records):
                if r.key in used:
                    continue
                status = "unresolved" if i in ambiguous else "deleted" if side == "a" else "added"
                note = "多个局部候选，未强行选择最近对象。" if i in ambiguous else "无唯一对应对象；可能增删或移出匹配半径。"
                add(status, r.kind, r.label, a=r if side == "a" else None, b=r if side == "b" else None,
                    note=note, parent=parents.get(r.refdes, ""))
                used.add(r.key)

    if options.region_diff:
        publish("计算局部新增/删除几何区域…")
        regions, count = compare_regions(baseline, target, bs, ts, mapping, blocked, blocked_targets, options, checkpoint, publish)
        differences.extend(regions)
        ignored["geometry_pieces_within_tolerance"] += count
    checkpoint()
    return ComparisonResult(baseline, target, options, mapping, differences, bs, ts,
                            list(dict.fromkeys(limitations)), sources or {}, dict(ignored))
