"""Raw Allegro objects to vendor-independent PCB geometry (GPL adaptation)."""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict
import locale
import math

from ..domain.errors import BoardError, ImportCancelled
from .board_json import board_from_dict
from ..domain.model import Board, Entity, Layer
from .allegro_validation import validate_raw
from .allegro_primitives import segment_points, transform_point

ADAPTER_VERSION = 9
TAU = math.tau
CLASS_NAMES = {
    1: "BOARD GEOMETRY",
    2: "COMPONENT VALUE",
    3: "DEVICE TYPE",
    4: "DRAWING FORMAT",
    5: "DRC",
    6: "ETCH",
    7: "MANUFACTURING",
    8: "ANALYSIS",
    9: "PACKAGE GEOMETRY",
    10: "PACKAGE KEEPIN",
    11: "PACKAGE KEEPOUT",
    12: "PIN",
    13: "REF DES",
    14: "ROUTE KEEPIN",
    15: "ROUTE KEEPOUT",
    16: "TOLERANCE",
    17: "USER PART NUMBER",
    18: "VIA CLASS",
    19: "VIA KEEPOUT",
    20: "ANTI ETCH",
    21: "BOUNDARY",
    22: "CONSTRAINT REGION",
}
STATIC_LAYERS = {
    (1, 0xEA): "OUTLINE",
    (1, 0xFD): "DESIGN_OUTLINE",
    (1, 0xED): "SOLDERMASK_BOTTOM",
    (1, 0xEE): "SOLDERMASK_TOP",
    (1, 0xF0): "SILKSCREEN_BOTTOM",
    (1, 0xF1): "SILKSCREEN_TOP",
    (9, 0xEC): "PASTEMASK_BOTTOM",
    (9, 0xED): "PASTEMASK_TOP",
    (9, 0xF3): "SOLDERMASK_BOTTOM",
    (9, 0xF4): "SOLDERMASK_TOP",
    (9, 0xF6): "SILKSCREEN_BOTTOM",
    (9, 0xF7): "SILKSCREEN_TOP",
    (9, 0xF9): "PIN_NUMBER",
    (9, 0xFA): "PLACE_BOUND_BOTTOM",
    (9, 0xFB): "PLACE_BOUND_TOP",
    (9, 0xFC): "ASSEMBLY_BOTTOM",
    (9, 0xFD): "ASSEMBLY_TOP",
}
for cls in (2, 3, 13, 16, 17):
    for sub, name in [
        (0xF8, "DISPLAY_BOTTOM"),
        (0xF9, "DISPLAY_TOP"),
        (0xFA, "SILKSCREEN_BOTTOM"),
        (0xFB, "SILKSCREEN_TOP"),
        (0xFC, "ASSEMBLY_BOTTOM"),
        (0xFD, "ASSEMBLY_TOP"),
    ]:
        STATIC_LAYERS[cls, sub] = name


def decode_bytes(text):
    """The C++ bridge losslessly escapes bytes, not UTF-8 Unicode codepoints."""
    raw = text.encode("latin1")
    for encoding in dict.fromkeys(
        ("utf-8", locale.getpreferredencoding(False), "gb18030", "cp1252")
    ):
        try:
            return raw.decode(encoding).rstrip("\x00")
        except UnicodeError:
            pass
    return raw.decode("utf-8", errors="replace").rstrip("\x00")


def build_warnings_report(notes, negative_layers, raw_blocks, parser_blocks_total,
                          raw_by_type, represented_source_blocks, coordinate_resolution_mm=None):
    """Shared warnings/import_report assembly for the Python and native paths."""
    warnings = [f"{note}：{count}" for note, count in sorted(notes.items())]
    warnings.append(
        "原生 BRD 独立解析：项目内集成 KiCad GPL 源码；不调用 Cadence、KiCad 程序或许可。圆弧约 0.025 mm 离散，文字替代字体；版本与复杂 padstack 需实板验证，不用于制造签核。"
    )
    report = {
        "origin": "standalone-allegro",
        "status": "limited",
        "source_precision": {
            "coordinate_resolution_mm": coordinate_resolution_mm,
            "rotation_resolution_deg": 0.001,
            "arc_nominal_step_mm": 0.025,
            "arc_max_segments": 8192,
            "round_pad_segments": 48,
            "curve_error_bound_mm": None,
            "note": "路径采样步长不是最大轮廓误差；未提供原设计精度认证。",
        },
        "raw_blocks": raw_blocks,
        "parser_blocks_total": parser_blocks_total,
        "raw_by_type": raw_by_type,
        "represented_source_blocks": represented_source_blocks,
        "negative_layers": negative_layers,
        "issues": [
            {
                "message": note,
                "count": count,
                "category": "omitted" if "省略" in note else "unsupported",
            }
            for note, count in sorted(notes.items())
        ],
        "limitations": [
            "原始块、实体和 padstack 层实例不是一对一；没有完整性百分比。",
            "圆弧按约 0.025 mm 路径步长离散；圆形焊盘为多边形近似。",
            "文字为替代字体，器件外形为包围盒近似。",
            "负片铜层未反相重建；槽孔方向/偏置、异形/flash padstack 需对照。",
            "当前结果仅为二维查看模型，不能用于制造签核。",
        ],
    }
    return warnings, report


def convert_raw(raw, cancelled=None) -> Board:
    validate_raw(raw)
    check = cancelled or (lambda: False)
    divisor = raw["divisor"]
    if divisor <= 0:
        raise BoardError("BRD 单位除数无效")
    scale = {1: 0.0254, 2: 25.4, 3: 1, 4: 10, 5: 0.001}.get(raw["units"])
    if scale is None:
        raise BoardError("未知 BRD 单位")
    scale /= divisor
    blocks = {b["key"]: b for b in raw["blocks"]}
    strings = {int(k): decode_bytes(v) for k, v in raw["strings"].items()}
    layer_lists = {
        int(l["class"]): [{**e, "name": decode_bytes(e["name"])} for e in l["entries"]]
        for l in raw["layer_map"]
    }
    copper = layer_lists.get(6, [])
    if not copper:
        raise BoardError("BRD 缺少铜层列表")
    objects, layers = [], []
    layer_ids = {}
    notes = Counter()
    for block in blocks.values():
        if block["type"] == 0x36 and block.get("definition_code") == 0x11:
            notes["0x36/0x11 定义表内容未解析，可能包含未显示的配置"] += 1
    negative_layers = []
    names = {
        key: strings.get(b.get("name", 0), "")
        for key, b in blocks.items()
        if b["type"] == 0x1B
    }
    assignments = {
        key: names.get(b.get("net"), "") for key, b in blocks.items() if b["type"] == 4
    }
    assigned_items = {
        b.get("item"): names.get(b.get("net"), "")
        for b in blocks.values()
        if b["type"] == 4
    }
    palette = ["#f47778", "#c6a961", "#a38fe8", "#64cdb0", "#60a5ed"]

    def ensure(lid, kind="technical", visible=False, color="#a0b6c8"):
        if lid not in layer_ids:
            value = Layer(lid, lid, color, kind, visible)
            layers.append(value)
            layer_ids[lid] = value
        return lid

    for i, entry in enumerate(copper):
        ensure(
            "ETCH/" + entry["name"],
            "copper",
            i in (0, len(copper) - 1),
            palette[-1] if i == len(copper) - 1 and i else palette[i % len(palette)],
        )
        # Verified upstream layer property bit (LAYER_PROP_PLANE).
        if entry.get("flags", 0) & 0x100:
            layer_ids["ETCH/" + entry["name"]].role = "plane"
            negative_layers.append("ETCH/" + entry["name"])
            notes[f"负片铜层 {entry['name']} 未反相重建，不用于电气间距判定"] += 1

    def lid(pair):
        cls, sub = pair
        if cls in (6, 12, 18) and sub < len(copper):
            return "ETCH/" + copper[sub]["name"]
        name = STATIC_LAYERS.get((cls, sub))
        if name is None:
            entries = layer_lists.get(cls, [])
            name = entries[sub]["name"] if sub < len(entries) else f"SUBCLASS_{sub:02X}"
        if "SOLDERMASK" in name:
            return ensure("MASK/" + ("BOTTOM" if "BOTTOM" in name else "TOP"), "mask")
        if "PASTEMASK" in name or "SOLDERPASTE" in name:
            return ensure("PASTE/" + ("BOTTOM" if "BOTTOM" in name else "TOP"), "paste")
        name = CLASS_NAMES.get(cls, f"CLASS_{cls:02X}") + "/" + name
        outline = cls == 1 and sub in (0xEA, 0xFD)
        silk = "SILKSCREEN" in name
        return ensure(
            name,
            "outline" if outline else "silk" if silk else "technical",
            outline or (silk and "TOP" in name and cls in (1, 9, 13)),
            "#e9d7a3" if outline else "#c1d2de",
        )

    def add(kind, layer, **kwargs):
        value = Entity(f"brd-{len(objects) + 1}", kind, layer, **kwargs)
        objects.append(value)
        return value

    def walk(first, terminator=0, next_field="next"):
        seen = set()
        key = first
        while key and key != terminator:
            if key in seen:
                raise BoardError(f"BRD 对象链循环：0x{key:x}")
            seen.add(key)
            item = blocks.get(key)
            if item is None:
                break  # Upstream linked-list tail keys are not object keys.
            yield item
            key = item.get(next_field, 0)

    def segment(item):
        return segment_points(item, scale)

    def contour(first, owner, closed=True):
        points = []
        for item in walk(first, owner):
            if item["type"] not in (1, 0x15, 0x16, 0x17):
                break
            part = segment(item)
            if points:
                if math.dist(points[-1], part[-1]) < math.dist(points[-1], part[0]):
                    part.reverse()
                if math.dist(points[-1], part[0]) > 0.003:
                    raise BoardError("BRD 不连续轮廓")
                points.extend(part[1:])
            else:
                points = part
        if closed:
            if len(points) < 4 or math.dist(points[0], points[-1]) > 0.003:
                raise BoardError("BRD 未闭合铜皮轮廓")
            points[-1] = points[0]
            return points[:-1]
        return points

    def shape_geometry(item):
        pts = contour(item["segments"], item["key"])
        holes = []
        first_hole = item.get("holes", 0)
        if first_hole and first_hole != item["key"] and first_hole not in blocks:
            raise BoardError("BRD 铜皮孔洞引用缺失")
        for hole in walk(first_hole, item["key"]):
            if hole["type"] != 0x34:
                raise BoardError("BRD 铜皮孔洞引用类型无效")
            holes.append(contour(hole["segments"], hole["key"]))
            nxt = hole.get("next", 0)
            if nxt and nxt != item["key"] and nxt not in blocks:
                raise BoardError("BRD 铜皮孔洞链缺失")
        return pts, holes

    def transform(point, origin, rotation, mirror=False):
        return transform_point(point, origin, rotation, mirror)

    package_by_fp = {}
    for definition in blocks.values():
        if definition["type"] != 0x2B:
            continue
        for instance in walk(definition["instance"], definition["key"]):
            if instance["type"] != 0x2D:
                break
            package_by_fp[instance["key"]] = strings.get(definition["name"], "")
    fp_by_key = {b["key"]: b for b in blocks.values() if b["type"] == 0x2D}
    font_defs = [
        f for b in blocks.values() if b["type"] == 0x36 for f in b.get("fonts", [])
    ]
    ref_by_fp = {
        key: strings.get(blocks.get(b.get("ref", 0), {}).get("refdes", 0), "")
        for key, b in fp_by_key.items()
    }
    component_geometry = {}
    # Explicit instance text chains provide ownership; never guess from text value.
    text_owners = {}
    for fp_key, footprint in fp_by_key.items():
        for text_item in walk(footprint.get("text", 0), fp_key):
            if text_item["type"] != 0x30:
                break
            text_owners[text_item["key"]] = ref_by_fp.get(fp_key, "")

    def slot_shape(comp, origin, rotation, mirrored=False):
        typ = comp["type"]
        w, h = abs(comp["w"]) * scale, abs(comp["h"]) * scale
        if typ == 0:
            return None
        if typ in (5,):
            h = w
        if w <= 0 or h <= 0:
            if typ != 0x16:
                return None
        points = []
        holes = []
        if typ == 0x16:
            target = blocks.get(comp["shape"])
            if not target or target["type"] != 0x28:
                notes["异形焊盘缺少轮廓，已省略"] += 1
                return None
            try:
                points, holes = shape_geometry(target)
            except BoardError:
                notes["异形焊盘轮廓无效，已省略"] += 1
                return None
        elif typ in (2, 5, 6, 11, 12):
            template = Entity(
                "local",
                "pad",
                "local",
                width=w,
                height=h,
                shape="circle" if typ == 2 else "oval" if typ in (11, 12) else "rect",
            )
            points = template.contour()
        elif typ in (3, 7, 10, 15, 16, 18, 30):
            count = {
                3: 8,
                7: 4,
                10: 5,
                15: 6,
                16: 6,
                18: 3,
                30: max(3, min(64, comp.get("z", 6))),
            }[typ]
            phase = math.pi / 8 if typ == 3 else math.pi / 2 if typ in (16, 18) else 0
            base = [
                (math.cos(phase + i * TAU / count), math.sin(phase + i * TAU / count))
                for i in range(count)
            ]
            mx, my = max(abs(p[0]) for p in base), max(abs(p[1]) for p in base)
            points = [(x * w / (2 * mx), y * h / (2 * my)) for x, y in base]
        elif typ in (27, 28):
            radius = min(abs(comp.get("z", 0)) * scale, w / 2, h / 2)
            if typ == 27:
                for cx, cy, start in [
                    (w / 2 - radius, h / 2 - radius, 0),
                    (-w / 2 + radius, h / 2 - radius, 90),
                    (-w / 2 + radius, -h / 2 + radius, 180),
                    (w / 2 - radius, -h / 2 + radius, 270),
                ]:
                    points.extend(
                        (
                            cx + radius * math.cos(math.radians(start + i * 90 / 12)),
                            cy + radius * math.sin(math.radians(start + i * 90 / 12)),
                        )
                        for i in range(13)
                    )
            else:
                points = [
                    (-w / 2 + radius, -h / 2),
                    (w / 2 - radius, -h / 2),
                    (w / 2, -h / 2 + radius),
                    (w / 2, h / 2 - radius),
                    (w / 2 - radius, h / 2),
                    (-w / 2 + radius, h / 2),
                    (-w / 2, h / 2 - radius),
                    (-w / 2, -h / 2 + radius),
                ]
        else:
            notes[f"未支持 padstack 图形 0x{typ:02x}，已省略"] += 1
            return None
        offset = (comp["x"] * scale, comp["y"] * scale)
        convert = lambda p: transform(
            (p[0] + offset[0], p[1] + offset[1]), origin, rotation, mirrored
        )
        return (
            [convert(p) for p in points],
            [[convert(p) for p in ring] for ring in holes],
            w,
            h,
        )

    def pads(stack, origin, angle, mirror, ref, pin, net, kind, object_key):
        start = stack["start_layer"]
        count = stack["layer_count"]
        comps = stack["components"]
        slot = stack.get("slot", [0, 0])
        drill = stack["drill"] * scale
        measurement_blocked = ""
        if slot[1] > 0:
            notes["槽孔方向/偏置仍需实板验证，孔洞暂不显示"] += 1
            measurement_blocked = (
                "该 padstack 含未显示槽孔，拒绝基于不完整孔洞几何测量。"
            )
            drill = 0
        for i in range(count):
            index = stack["fixed"] + i * stack["stride"] + 2
            if index >= len(comps):
                raise BoardError("BRD padstack 表越界")
            board_layer = start + i
            # Padstack layer indices are footprint-local. Mirror all copper
            # slots, including the common one-layer top-defined SMD stack.
            if mirror:
                board_layer = len(copper) - 1 - board_layer
            if not 0 <= board_layer < len(copper):
                notes["padstack 铜层索引超范围，已省略"] += 1
                continue
            geometry = slot_shape(comps[index], origin, angle, mirror)
            if not geometry:
                continue
            pts, holes, w, h = geometry
            pad = add(
                kind,
                "ETCH/" + copper[board_layer]["name"],
                x=origin[0],
                y=origin[1],
                width=w,
                height=h,
                rotation=angle,
                points=pts,
                holes=holes,
                net=net,
                refdes=ref,
                pin=pin,
                drill=drill,
                properties={
                    "padstack": strings.get(stack["name"], ""),
                    "source_key": object_key,
                    "physical_kind": kind,
                    "start_layer": "ETCH/" + copper[len(copper) - start - count if mirror else start]["name"]
                    if 0 <= start and start + count <= len(copper) and count > 0 else "",
                    "end_layer": "ETCH/" + copper[len(copper) - 1 - start if mirror else start + count - 1]["name"]
                    if 0 <= start and start + count <= len(copper) and count > 0 else "",
                    "plated": stack["plated"],
                    "measurement_blocked": measurement_blocked,
                },
            )
            if ref:
                component_geometry.setdefault(ref, []).append(pad.bounds())
        slots = (
            [
                (14, "MASK/TOP"),
                (15, "MASK/BOTTOM"),
                (16, "PASTE/TOP"),
                (17, "PASTE/BOTTOM"),
            ]
            if stack["fixed"] >= 21
            else [(1, "MASK/TOP"), (5, "MASK/BOTTOM"), (6, "PASTE/TOP")]
        )
        for index, film in slots:
            if index >= len(comps):
                continue
            if mirror:
                film = (
                    film.replace("TOP", "swap")
                    .replace("BOTTOM", "TOP")
                    .replace("swap", "BOTTOM")
                )
            geometry = slot_shape(comps[index], origin, angle, mirror)
            if not geometry:
                continue
            pts, holes, w, h = geometry
            add(
                "pad",
                ensure(film, "mask" if film.startswith("MASK") else "paste"),
                points=pts,
                holes=holes,
                x=origin[0],
                y=origin[1],
                width=w,
                height=h,
                rotation=angle,
                net=net,
                refdes=ref,
                pin=pin,
                properties={
                    "padstack": strings.get(stack["name"], ""),
                    "source_key": object_key,
                    "physical_kind": kind,
                },
            )

    for index, item in enumerate(blocks.values()):
        if index % 300 == 0 and check():
            raise ImportCancelled("已取消几何适配")
        typ = item["type"]
        key = item["key"]
        if typ == 0x32:
            pad = blocks.get(item["pad"])
            fp = fp_by_key.get(item["parent"])
            if not fp and blocks.get(item["parent"], {}).get("type") == 0x2B:
                continue  # Library template, not a placed instance.
            if not pad or not fp:
                notes["放置焊盘缺少父对象，已省略"] += 1
                continue
            stack = blocks.get(pad["padstack"])
            if not stack:
                notes["焊盘缺少 padstack，已省略"] += 1
                continue
            origin = (fp["x"] * scale, fp["y"] * scale)
            angle = fp["rotation"] / 1000
            mirror = bool(fp["side"])
            position = transform(
                (pad["x"] * scale, pad["y"] * scale), origin, angle, mirror
            )
            # Mirrored local pad rotation is negated before the footprint rotation.
            rotation = angle + (-1 if mirror else 1) * pad["rotation"] / 1000
            pads(
                stack,
                position,
                rotation,
                mirror,
                ref_by_fp.get(fp["key"], ""),
                strings.get(pad["name"], ""),
                assignments.get(item["assignment"], ""),
                "pad",
                key,
            )
        elif typ == 0x33:
            stack = blocks.get(item["padstack"])
            if stack:
                pads(
                    stack,
                    (item["x"] * scale, item["y"] * scale),
                    0,
                    False,
                    "",
                    "",
                    assignments.get(item["assignment"], ""),
                    "via",
                    key,
                )
        elif typ in (5, 0x14):
            if typ == 0x14 and blocks.get(item.get("parent"), {}).get("type") == 0x2B:
                continue
            layer = lid(item["layer"])
            ref = ref_by_fp.get(item.get("parent"), "")
            for seg in walk(item["segments"], key):
                if seg["type"] not in (1, 0x15, 0x16, 0x17):
                    break
                pts = segment(seg)
                obj = add(
                    "track"
                    if typ == 5
                    else "outline"
                    if layer_ids[layer].kind == "outline"
                    else "silk",
                    layer,
                    points=pts,
                    width=seg["width"] * scale,
                    net=assignments.get(item.get("assignment"), ""),
                    refdes=ref,
                    properties={"source_key": seg["key"]},
                )
                if ref:
                    component_geometry.setdefault(ref, []).append(obj.bounds())
        elif typ in (0xE, 0x24):
            if blocks.get(item.get("parent"), {}).get("type") == 0x2B:
                continue
            layer = lid(item["layer"])
            a, b, c, d = [v * scale for v in item["coords"]]
            pts = [(a, b), (c, b), (c, d), (a, d)]
            if item.get("rotation"):
                pts = [
                    transform((p[0] - a, p[1] - b), (a, b), item["rotation"] / 1000)
                    for p in pts
                ]
            add(
                "outline" if layer_ids[layer].kind == "outline" else "silk",
                layer,
                points=pts + [pts[0]],
                width=0.08,
                properties={"source_key": key},
            )
        elif typ == 0x28:
            if blocks.get(item.get("parent"), {}).get("type") == 0x2B:
                continue
            layer = lid(item["layer"])
            try:
                pts, holes = shape_geometry(item)
            except BoardError:
                notes["铜皮或形状未闭合，已整体省略（不会填成实铜）"] += 1
                continue
            net = assigned_items.get(key, "")
            table = blocks.get(item.get("table", 0), {})
            array = blocks.get((table.get("ptrs") or [0])[0], {})
            if array.get("type") == 0x37:
                for pointer in array.get("ptrs", []):
                    if pointer in names:
                        net = names[pointer]
                        break
            if item["layer"][0] == 21:  # Design boundary is NOT actual filled copper.
                add(
                    "silk",
                    layer,
                    points=pts + [pts[0]],
                    width=0.06,
                    net=net,
                    properties={"source_key": key, "kind": "design boundary only"},
                )
            elif layer_ids[layer].kind == "outline":
                add(
                    "outline",
                    layer,
                    points=pts + [pts[0]],
                    width=0.08,
                    properties={"source_key": key},
                )
            else:
                add(
                    "polygon",
                    layer,
                    points=pts,
                    holes=holes,
                    net=net,
                    properties={"source_key": key},
                )
        elif typ == 0x30:
            graphic = blocks.get(item["graphic"], {})
            if graphic.get("type") != 0x31:
                continue
            font = (
                font_defs[item["font"] - 1]
                if 0 < item["font"] <= len(font_defs)
                else {"h": 0.8 / scale}
            )
            add(
                "text",
                lid(item["layer"]),
                x=item["x"] * scale,
                y=item["y"] * scale,
                height=font["h"] * scale,
                text=decode_bytes(graphic["value"]),
                refdes=text_owners.get(key, ""),
                rotation=item["rotation"] / 1000,
                properties={
                    "justify": {0: "LEFT", 1: "RIGHT", 2: "CENTER"}.get(
                        item["align"], "LEFT"
                    ),
                    "mirrored": item["mirror"] in (1, 3),
                    "source_key": key,
                },
            )

    for key, fp in fp_by_key.items():
        ref = ref_by_fp.get(key, "")
        if not ref:
            continue
        boxes = component_geometry.get(ref, [])
        x, y = fp["x"] * scale, fp["y"] * scale
        a, b, c, d = (
            (
                min(v[0] for v in boxes),
                min(v[1] for v in boxes),
                max(v[2] for v in boxes),
                max(v[3] for v in boxes),
            )
            if boxes
            else (x - 0.5, y - 0.5, x + 0.5, y + 0.5)
        )
        layer = ensure(
            "COMPONENT/" + ("BOTTOM" if fp["side"] else "TOP"),
            "component",
            not fp["side"],
            "#c8d8e4",
        )
        add(
            "component",
            layer,
            x=x,
            y=y,
            width=max(c - a, 0.001),
            height=max(d - b, 0.001),
            rotation=fp["rotation"] / 1000,
            points=[(a, b), (c, b), (c, d), (a, d)],
            refdes=ref,
            package=package_by_fp.get(key, ""),
            properties={
                "source_key": key,
                "side": "BOTTOM" if fp["side"] else "TOP",
                "body": "parsed child geometry bounding box",
            },
        )
    warnings, report = build_warnings_report(
        notes, negative_layers, len(raw["blocks"]), raw.get("parsed_blocks_total"),
        dict(Counter(f"0x{b['type']:02x}" for b in raw["blocks"])),
        len({o.properties.get("source_key") for o in objects if o.properties.get("source_key")}),
        scale,
    )
    return board_from_dict(
        {
            "schema": "viewbrd-1",
            "units": "mm",
            "name": "Allegro",
            "layers": [asdict(l) for l in layers],
            "objects": [asdict(o) for o in objects],
            "warnings": warnings,
            "import_report": report,
        }
    )
