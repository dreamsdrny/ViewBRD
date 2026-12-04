"""Read common KiCad 6–9 geometry; unsupported constructs are reported."""

from __future__ import annotations

import math
from pathlib import Path
import re

from ..domain.errors import BoardError
from ..domain.model import Board, Entity, Layer


def parse_sexpr(text: str) -> list:
    tokens = re.finditer(r'\(|\)|"(?:\\.|[^"\\])*"|[^\s()]+', text)
    stack, root = [], []
    current = root
    for match in tokens:
        token = match.group()
        if token == "(":
            child = []
            current.append(child)
            stack.append(current)
            if len(stack) > 128:
                raise BoardError("KiCad 嵌套层级过深")
            current = child
        elif token == ")":
            if not stack:
                raise BoardError("KiCad 括号不匹配")
            current = stack.pop()
        elif token.startswith('"'):
            current.append(re.sub(r'\\(["\\])', r"\1", token[1:-1]))
        else:
            if '"' in token:
                raise BoardError("KiCad 字符串引号不匹配")
            current.append(token)
    if stack or len(root) != 1 or not root[0] or root[0][0] != "kicad_pcb":
        raise BoardError("无效的 KiCad PCB 文件")
    return root[0]


def children(node, tag):
    return [item for item in node if isinstance(item, list) and item and item[0] == tag]


def child(node, tag, default=None):
    items = children(node, tag)
    return items[0][1:] if items else (default if default is not None else [])


def scalar(node, tag, default=""):
    values = child(node, tag)
    return values[0] if values else default


def xy(node, tag, default=(0, 0)):
    values = child(node, tag)
    return (float(values[0]), float(values[1])) if len(values) >= 2 else default


def arc_points(a, m, b):
    ax, ay = a
    mx, my = m
    bx, by = b
    d = 2 * (ax * (my - by) + mx * (by - ay) + bx * (ay - my))
    if abs(d) < 1e-12:
        return [a, m, b]
    aa, mm, bb = ax * ax + ay * ay, mx * mx + my * my, bx * bx + by * by
    cx = (aa * (my - by) + mm * (by - ay) + bb * (ay - my)) / d
    cy = (aa * (bx - mx) + mm * (ax - bx) + bb * (mx - ax)) / d
    start = math.atan2(ay - cy, ax - cx)
    mid = (math.atan2(my - cy, mx - cx) - start) % math.tau
    end = (math.atan2(by - cy, bx - cx) - start) % math.tau
    sweep = end if mid <= end else end - math.tau
    radius = math.hypot(ax - cx, ay - cy)
    count = max(8, min(2048, math.ceil(abs(sweep) * radius / 0.05)))
    return [
        (
            cx + radius * math.cos(start + sweep * i / count),
            cy + radius * math.sin(start + sweep * i / count),
        )
        for i in range(count + 1)
    ]


def load_kicad(path: Path) -> Board:
    try:
        root = parse_sexpr(path.read_text(encoding="utf-8-sig"))
        return _convert(root, path)
    except (ValueError, IndexError, TypeError, UnicodeError, OverflowError) as exc:
        if isinstance(exc, BoardError):
            raise
        raise BoardError(f"KiCad 解析失败：{exc}") from exc


def _convert(root, path):
    colors = ["#f26b6b", "#d6ab53", "#9c87ed", "#4abfa0", "#579bea"]
    layers = []
    for item in child(root, "layers"):
        if not isinstance(item, list) or len(item) < 3:
            continue
        name = item[1]
        kind = (
            "copper"
            if name.endswith(".Cu")
            else "outline"
            if name == "Edge.Cuts"
            else "technical"
        )
        color = (
            "#e5d6a2"
            if name == "Edge.Cuts"
            else "#b3c3d3"
            if "SilkS" in name
            else colors[len(layers) % len(colors)]
        )
        if name == "F.Cu":
            color = colors[0]
        if name == "B.Cu":
            color = colors[-1]
        layers.append(
            Layer(
                name,
                name,
                color,
                kind,
                kind != "technical" or "SilkS" in name,
                "plane" if kind == "copper" and item[2] == "power" else "",
            )
        )
    layer_ids = {layer.id for layer in layers}
    if not layers:
        raise BoardError("KiCad 文件缺少图层表")
    nets = {entry[1]: entry[2] for entry in children(root, "net") if len(entry) > 2}
    objects, warnings = [], set()

    def add(kind, layer, **kwargs):
        if layer not in layer_ids:
            return
        objects.append(Entity(f"ki-{len(objects) + 1}", kind, layer, **kwargs))

    def transform(point, origin=(0, 0), angle=0):
        # KiCad uses Y-down and clockwise-positive orientation in the file.
        rad = math.radians(angle)
        x = origin[0] + point[0] * math.cos(rad) + point[1] * math.sin(rad)
        y = origin[1] - point[0] * math.sin(rad) + point[1] * math.cos(rad)
        return x, -y

    def graphics(node, prefix="gr", origin=(0, 0), angle=0):
        for tag in ("line", "rect", "poly", "circle", "arc", "text"):
            for item in children(node, f"{prefix}_{tag}"):
                layer = scalar(item, "layer")
                if tag == "text":
                    at = transform(xy(item, "at"), origin, angle)
                    text = (
                        item[1] if prefix == "gr" else item[2] if len(item) > 2 else ""
                    )
                    if text and text != "%R":
                        add("text", layer, x=at[0], y=at[1], text=text)
                    continue
                pts = []
                if tag == "line":
                    pts = [xy(item, "start"), xy(item, "end")]
                elif tag == "rect":
                    a, b = xy(item, "start"), xy(item, "end")
                    pts = [a, (b[0], a[1]), b, (a[0], b[1]), a]
                elif tag == "poly":
                    pts = [
                        (float(p[1]), float(p[2]))
                        for p in children(child(item, "pts"), "xy")
                    ]
                    if pts:
                        pts.append(pts[0])
                elif tag == "circle":
                    c, e = xy(item, "center"), xy(item, "end")
                    r = math.dist(c, e)
                    pts = [
                        (
                            c[0] + r * math.cos(i * math.tau / 96),
                            c[1] + r * math.sin(i * math.tau / 96),
                        )
                        for i in range(97)
                    ]
                elif tag == "arc":
                    if not child(item, "mid"):
                        warnings.add("旧格式圆弧未导入")
                        continue
                    pts = arc_points(
                        xy(item, "start"), xy(item, "mid"), xy(item, "end")
                    )
                if len(pts) >= 2:
                    width = float(
                        scalar(
                            child(item, "stroke"), "width", scalar(item, "width", ".12")
                        )
                    )
                    add(
                        "outline" if layer == "Edge.Cuts" else "silk",
                        layer,
                        points=[transform(p, origin, angle) for p in pts],
                        width=width,
                    )

    graphics(root)
    for item in children(root, "segment") + children(root, "arc"):
        layer = scalar(item, "layer")
        pts = (
            [xy(item, "start"), xy(item, "end")]
            if item[0] == "segment"
            else arc_points(xy(item, "start"), xy(item, "mid"), xy(item, "end"))
        )
        add(
            "track",
            layer,
            points=[transform(p) for p in pts],
            width=float(scalar(item, "width", ".2")),
            net=nets.get(scalar(item, "net"), ""),
        )
    for item in children(root, "via"):
        x, y = transform(xy(item, "at"))
        spans = child(item, "layers")
        copper = [l.id for l in layers if l.kind == "copper"]
        if len(spans) == 2 and all(s in copper for s in spans):
            a, b = sorted((copper.index(spans[0]), copper.index(spans[1])))
            spans = copper[a : b + 1]
        for layer in spans:
            add(
                "via",
                layer,
                x=x,
                y=y,
                width=float(scalar(item, "size", ".6")),
                drill=float(scalar(item, "drill", ".3")),
                shape="circle",
                net=nets.get(scalar(item, "net"), ""),
            )
    for footprint in children(root, "footprint") + children(root, "module"):
        origin = xy(footprint, "at")
        at = child(footprint, "at")
        angle = float(at[2]) if len(at) > 2 else 0
        layer = scalar(footprint, "layer", "F.Cu")
        ref = next(
            (
                p[2]
                for p in children(footprint, "property")
                if len(p) > 2 and p[1] == "Reference"
            ),
            "",
        )
        if not ref:
            ref = next(
                (
                    p[2]
                    for p in children(footprint, "fp_text")
                    if len(p) > 2 and p[1] == "reference"
                ),
                "?",
            )
        graphics(footprint, "fp", origin, angle)
        component_pads = []
        for pad in children(footprint, "pad"):
            if len(pad) < 4:
                continue
            pad_at = child(pad, "at", ["0", "0"])
            x, y = transform((float(pad_at[0]), float(pad_at[1])), origin, angle)
            # KiCad pad angles are absolute orientations, not footprint-relative.
            rotation = float(pad_at[2]) if len(pad_at) > 2 else angle
            size = xy(pad, "size", (1, 1))
            drill_values = child(pad, "drill")
            drill = (
                float(drill_values[0])
                if drill_values and drill_values[0] != "oval"
                else 0
            )
            if drill_values and drill_values[0] == "oval":
                warnings.add("槽孔暂不显示孔洞，仅显示焊盘")
            shape = {
                "circle": "circle",
                "oval": "oval",
                "rect": "rect",
                "roundrect": "rect",
            }.get(pad[3])
            if shape is None:
                warnings.add(f"未导入 {pad[3]} 自定义焊盘")
                continue
            if pad[3] == "roundrect":
                warnings.add("圆角矩形焊盘暂按矩形显示")
            pad_layers = child(pad, "layers")
            expanded = []
            for requested in pad_layers:
                expanded.extend(
                    l.id
                    for l in layers
                    if l.id == requested
                    or (requested.startswith("*.") and l.id.endswith(requested[1:]))
                    or (requested == "F&B.Cu" and l.id in ("F.Cu", "B.Cu"))
                )
            net_data = child(pad, "net")
            net = (
                net_data[1]
                if len(net_data) > 1
                else nets.get(net_data[0], "")
                if net_data
                else ""
            )
            for lid in dict.fromkeys(expanded):
                before = len(objects)
                add(
                    "pad",
                    lid,
                    x=x,
                    y=y,
                    width=size[0],
                    height=size[1],
                    rotation=rotation,
                    drill=drill,
                    shape=shape,
                    net=net,
                    refdes=ref,
                    pin=pad[1],
                    properties={
                        "measurement_blocked": "该焊盘含未显示槽孔，不能基于不完整孔洞几何测量。"
                        if drill_values and drill_values[0] == "oval"
                        else ""
                    },
                )
                if len(objects) > before and lid.endswith(".Cu"):
                    component_pads.append(objects[-1])
        # Component selection uses a clearly marked approximation, not a package solid.
        boxes = [p.bounds() for p in component_pads]
        if boxes:
            minx, miny = min(b[0] for b in boxes) - 0.4, min(b[1] for b in boxes) - 0.4
            maxx, maxy = max(b[2] for b in boxes) + 0.4, max(b[3] for b in boxes) + 0.4
            add(
                "component",
                layer,
                x=origin[0],
                y=-origin[1],
                rotation=angle,
                width=maxx - minx,
                height=maxy - miny,
                refdes=ref,
                package=footprint[1],
                points=[(minx, miny), (maxx, miny), (maxx, maxy), (minx, maxy)],
                properties={"body": "焊盘包围盒近似"},
            )
    for zone in children(root, "zone"):
        net = scalar(zone, "net_name", nets.get(scalar(zone, "net"), ""))
        default_layer = scalar(zone, "layer")
        filled = children(zone, "filled_polygon")
        if not filled:
            warnings.add("未填充的 Zone 不显示铜；请在 KiCad 中填充后保存")
        for polygon in filled:
            pts = [
                (float(p[1]), float(p[2]))
                for p in children(child(polygon, "pts"), "xy")
            ]
            if len(pts) >= 3:
                add(
                    "polygon",
                    scalar(polygon, "layer", default_layer),
                    points=[transform(p) for p in pts],
                    net=net,
                )
    warnings.add(
        "KiCad 导入为查看子集：未处理阻焊/钢网扩张、热焊盘细节、3D 模型及所有自定义图形；不用于制造判定。"
    )
    # Run the common validator as well, preventing invalid geometry from reaching C++.
    from .board_json import board_from_dict
    from dataclasses import asdict

    board = board_from_dict(
        {
            "schema": "viewbrd-1",
            "units": "mm",
            "name": path.stem,
            "layers": [asdict(l) for l in layers],
            "objects": [asdict(o) for o in objects],
            "warnings": sorted(warnings),
            "import_report": {
                "origin": "kicad-subset",
                "status": "limited",
                "limitations": sorted(warnings),
            },
        }
    )
    board.source = str(path)
    return board
