"""Whole-board auto connectivity diagram (SVG) rebuilt from imported pad nets.

Only refdes/pin/net on imported pads is used: box symbols with pins, direct
wires for two-pin nets, hub nodes for small multi-pin nets, and same-name net
tags for power/large nets. This is a connectivity view, NOT the original
schematic: logical symbols, pin electrical types, values and design intent do
not exist in the imported BRD subset and are never invented.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import tempfile

from ..domain.errors import BoardError, ImportCancelled
from ..domain.model import Board
from .comparison_svg import n, xml

PITCH = 7.0  # vertical spacing between pins on a symbol edge
STUB = 6.0  # pin stub length outside the box
GAP_X = 66.0  # horizontal routing gap between symbol columns
GAP_Y = 28.0
SIDE = 80.0  # side margin reserved for net tags
FONT = 3.4
SYMBOL_W = 96.0  # max symbol width; every column reserves this interior
CELL_PAD = 8.0
CW = SYMBOL_W + GAP_X  # column pitch; routing channels live in the gaps
COLS = 4

PALETTE = [
    "#0b6fb8", "#b3541e", "#048451", "#784cb5", "#c2255c", "#5b7a00",
    "#00838f", "#8d6e00", "#455a9e", "#a03434", "#2e7d5b", "#6d4c9f",
]
POWER_WORDS = ("GND", "VSS", "VCC", "VDD", "VEE", "VBAT", "VBUS", "VREF")
TAG_NET_PINS = 12  # nets with at least this many pins always use name tags
GROUP_ORDER = {"U": 0, "IC": 0, "Q": 1, "D": 2, "L": 3, "R": 4, "C": 5,
               "J": 6, "P": 6, "Y": 7, "X": 7, "T": 8, "F": 9, "SW": 10}


def natural_key(text):
    return [(0, int(t)) if t.isdigit() else (1, t.lower())
            for t in re.split(r"(\d+)", str(text)) if t]


def text_width(text, size=FONT):
    return sum(size if ord(ch) > 255 else size * 0.62 for ch in str(text))


def is_power_net(name):
    upper = name.upper()
    return upper.startswith("+") or any(w in upper for w in POWER_WORDS)


@dataclass
class Pin:
    refdes: str
    number: str
    net: str = ""


@dataclass
class Connectivity:
    components: list[str] = field(default_factory=list)
    packages: dict[str, str] = field(default_factory=dict)
    pins: dict[str, list[Pin]] = field(default_factory=dict)
    nets: dict[str, list[Pin]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    @property
    def pin_count(self):
        return sum(len(p) for p in self.pins.values())


def build_connectivity(board: Board) -> Connectivity:
    """Rebuild refdes.pin -> net from imported pads; dedupe, never guess."""
    conn = Connectivity()
    seen: dict[tuple[str, str], Pin] = {}
    conflicts = 0
    unnamed = 0
    no_net = 0
    for obj in board.objects:
        if obj.kind != "pad" or not obj.refdes:
            continue
        if not obj.pin:
            unnamed += 1
            continue
        key = (obj.refdes, obj.pin)
        if key in seen:
            old = seen[key]
            if obj.net and old.net and obj.net != old.net:
                conflicts += 1
            elif obj.net and not old.net:
                old.net = obj.net
            continue
        pin = Pin(obj.refdes, obj.pin, obj.net)
        seen[key] = pin
        if not obj.net:
            no_net += 1
    for comp in board.components:
        if comp.refdes:
            conn.packages.setdefault(comp.refdes, comp.package)
    refdes_set = set(conn.packages) | {r for r, _ in seen}
    conn.components = sorted(refdes_set, key=natural_key)
    for refdes in conn.components:
        conn.pins[refdes] = sorted(
            (p for (r, _), p in seen.items() if r == refdes),
            key=lambda p: natural_key(p.number),
        )
    for pin in seen.values():
        if pin.net:
            conn.nets.setdefault(pin.net, []).append(pin)
    for pins in conn.nets.values():
        pins.sort(key=lambda p: (natural_key(p.refdes), natural_key(p.number)))
    empty = [r for r in conn.components if not conn.pins[r]]
    if conflicts:
        conn.warnings.append(f"{conflicts} 个引脚出现不一致网络，保留首次读取值，请人工核对")
    if unnamed:
        conn.warnings.append(f"{unnamed} 个焊盘无引脚编号，未纳入连接图")
    if no_net:
        conn.warnings.append(f"{no_net} 个引脚无网络，按未连接显示")
    if empty:
        conn.warnings.append(f"{len(empty)} 个器件无已导入引脚：" + "、".join(empty[:8])
                             + ("等" if len(empty) > 8 else ""))
    if not seen:
        raise BoardError("没有可用的 位号/引脚/网络 焊盘数据，无法生成连接图。")
    return conn


@dataclass
class _Box:
    refdes: str
    x: float
    y: float
    w: float
    h: float
    left: list[Pin]
    right: list[Pin]


def _symbol_size(pins):
    half = (len(pins) + 1) // 2
    left, right = pins[:half], pins[half:]
    rows = max(len(left), len(right), 1)
    label = max((text_width(p.number) for p in pins), default=0)
    width = min(max(42.0, 22 + label * 2 + 8), 96)
    height = rows * PITCH + 16
    return left, right, width, height


def _layout(conn):
    """Grid layout: fixed columns/rows so routing channels never cross boxes.

    Returns boxes, group spans, row bands, per-component column/row indexes,
    used width and total height. Symbols stay inside their column interior;
    the gaps between columns/rows are reserved as wiring channels.
    """
    boxes: dict[str, _Box] = {}
    col_of: dict[str, int] = {}
    row_of: dict[str, int] = {}
    rows: list[list[float]] = []  # [y, height] per global row
    groups: dict[str, list[str]] = {}
    for refdes in conn.components:
        prefix = re.match(r"[A-Za-z]+", refdes)
        groups.setdefault(prefix.group(0).upper() if prefix else "#", []).append(refdes)
    ordered = sorted(groups, key=lambda g: (GROUP_ORDER.get(g, 99), natural_key(g)))
    y = 0.0
    spans = []  # (group, label_y, members)
    max_col = 0
    for group in ordered:
        label_y = y
        y += 14
        col = 0
        row_y = y
        row_h = 0.0
        row_index = len(rows)
        rows.append([row_y, 0.0])
        for refdes in groups[group]:
            left, right, w, h = _symbol_size(conn.pins[refdes])
            if col >= COLS:
                rows[row_index][1] = row_h
                row_y = row_y + row_h + GAP_Y
                row_h = 0.0
                col = 0
                row_index = len(rows)
                rows.append([row_y, 0.0])
            x = col * CW + CELL_PAD + (SYMBOL_W - w) / 2
            boxes[refdes] = _Box(refdes, x, row_y, w, h, left, right)
            col_of[refdes] = col
            row_of[refdes] = row_index
            max_col = max(max_col, col)
            col += 1
            row_h = max(row_h, h)
        rows[row_index][1] = row_h
        y = row_y + row_h + GAP_Y + 8
        spans.append((group, label_y, groups[group]))
    max_x = max_col * CW + CELL_PAD + SYMBOL_W
    return boxes, spans, rows, col_of, row_of, max_x, y


def _channel_x(col, side):
    """Vertical wiring channel in the gap left/right of a symbol column."""
    if side == "left":
        return col * CW - GAP_X / 2 + CELL_PAD
    return col * CW + CELL_PAD + SYMBOL_W + GAP_X / 2


def _channel_y(rows, row):
    """Horizontal wiring channel in the gap below a symbol row."""
    return rows[row][0] + rows[row][1] + GAP_Y / 2


def _pin_points(box):
    """(pin -> (edge_x, y, stub_x, y, side)) for both symbol edges."""
    points = {}
    for side, pins, edge, out in (
        ("left", box.left, box.x, box.x - STUB),
        ("right", box.right, box.x + box.w, box.x + box.w + STUB),
    ):
        for i, pin in enumerate(pins):
            py = box.y + 12 + i * PITCH
            points[pin.number] = (edge, py, out, py, side)
    return points


def _tag(conn, net, color, x, y, side):
    """Same-name net flag; identical names/colors are electrically one net."""
    label = net if len(net) <= 18 else net[:17] + "…"
    width = text_width(label) + 8
    tx = x - width if side == "left" else x
    return (
        f'<g><title>{xml(net)} · {len(conn.nets[net])} 引脚 · 同名标签相连</title>'
        f'<rect x="{n(tx)}" y="{n(y - 3.2)}" width="{n(width)}" height="{n(6.4)}" rx="1.6" '
        f'fill="#ffffff" stroke="{color}" stroke-width="0.6"/>'
        f'<text x="{n(tx + width / 2)}" y="{n(y + 1.2)}" text-anchor="middle" '
        f'font-size="{n(FONT)}" fill="{color}">{xml(label)}</text></g>'
    )


def write_connectivity_svg(conn: Connectivity, path, *, source="", cancelled=None, progress=None):
    """Render the connectivity diagram; only .svg output, atomic replace."""
    target = Path(path)
    if target.suffix.lower() != ".svg":
        raise BoardError("连接图只允许保存为 .svg，不覆盖 BRD/PCB 原文件。")
    check = cancelled or (lambda: False)
    publish = progress or (lambda text: None)
    boxes, spans, rows, col_of, row_of, max_x, total_y = _layout(conn)
    pin_xy = {r: _pin_points(b) for r, b in boxes.items()}
    net_colors = {net: PALETTE[i % len(PALETTE)]
                  for i, net in enumerate(sorted(conn.nets, key=natural_key))}
    width = max_x + SIDE * 2
    header_lines = 5 + min(len(conn.warnings), 6) + (1 if len(conn.warnings) > 6 else 0)
    header = header_lines * FONT * 1.7 + 10
    height = total_y + header + 20
    out = []
    out.append(
        f'<svg xmlns="http://www.w3.org/2000/svg" width="1600" '
        f'height="{n(max(900, min(6000, 1600 * height / width)))}" '
        f'viewBox="{n(-SIDE)} {n(-header)} {n(width)} {n(height)}">'
    )
    out.append(f"<title>{xml(source or 'PCB')} 全板连接图（自动生成）</title>")
    out.append(
        "<desc>由导入焊盘的位号/引脚/网络自动重建的连接关系图；两端网络直接连线，"
        "多端网络经节点汇接，电源/大网络用同名标签表示相连。不是原原理图，"
        "无逻辑符号、引脚电气类型与元件值；未导入对象不在图中，非制造认证。</desc>"
    )
    out.append(f'<rect x="{n(-SIDE)}" y="{n(-header)}" width="{n(width)}" height="{n(height)}" fill="#ffffff"/>')
    lines = [
        f"全板连接图（自动生成）：{source or '未命名板'}",
        f"{len(conn.components)} 器件 · {len(conn.nets)} 网络 · {conn.pin_count} 引脚；"
        "仅使用已导入焊盘的 位号/引脚/网络，过孔/走线不参与逻辑连接。",
        "图例：方框=器件（引脚号在框内）；直线=两端网络；圆点节点=多端网络汇接；"
        "白底彩框标签=电源/大网络，同名同色标签电气相连。",
        "说明：本图不是原原理图——无逻辑符号、引脚类型、元件值与设计意图；"
        "器件按位号分组网格排列，连线走列/行间隙通道，不跨越器件框，仅供连接关系核对。",
    ]
    lines += conn.warnings[:6]
    if len(conn.warnings) > 6:
        lines.append(f"……另有 {len(conn.warnings) - 6} 条警告未列出")
    out.append('<g font-family="Microsoft YaHei,Segoe UI,sans-serif" fill="#16354c">')
    for j, text in enumerate(lines):
        size = FONT * (1.25 if j == 0 else 1)
        out.append(f'<text x="0" y="{n(-header + FONT * (1.6 + j * 1.7))}" font-size="{n(size)}">{xml(text)}</text>')
    out.append("</g>")
    out.append('<g font-family="Microsoft YaHei,Segoe UI,sans-serif">')
    for group, label_y, members in spans:
        out.append(
            f'<text x="0" y="{n(label_y + 9)}" font-size="{n(FONT * 1.3)}" '
            f'font-weight="bold" fill="#455a64">{xml(group)} 组 · {len(members)} 器件</text>'
        )
    for count, (refdes, box) in enumerate(boxes.items()):
        if count % 200 == 0:
            if check():
                raise ImportCancelled("已取消连接图导出")
            publish(f"连接图：器件 {count}/{len(boxes)}")
        package = conn.packages.get(refdes, "")
        out.append(
            f'<g><title>{xml(refdes)} {xml(package)} · {len(conn.pins[refdes])} 引脚</title>'
            f'<rect x="{n(box.x)}" y="{n(box.y)}" width="{n(box.w)}" height="{n(box.h)}" '
            f'fill="#f4f8fb" stroke="#16354c" stroke-width="0.8" rx="1.5"/>'
            f'<text x="{n(box.x + box.w / 2)}" y="{n(box.y + 6.5)}" text-anchor="middle" '
            f'font-size="{n(FONT * 1.15)}" font-weight="bold" fill="#16354c">{xml(refdes)}</text>'
        )
        if package:
            out.append(
                f'<text x="{n(box.x + box.w / 2)}" y="{n(box.y + box.h - 2.5)}" text-anchor="middle" '
                f'font-size="{n(FONT * 0.8)}" fill="#607d8b">{xml(package)}</text>'
            )
        for number, (edge, py, out_x, _, side) in pin_xy[refdes].items():
            anchor = "start" if side == "left" else "end"
            lx = edge + 2 if side == "left" else edge - 2
            out.append(
                f'<line x1="{n(edge)}" y1="{n(py)}" x2="{n(out_x)}" y2="{n(py)}" stroke="#16354c" stroke-width="0.7"/>'
                f'<text x="{n(lx)}" y="{n(py + 1.2)}" text-anchor="{anchor}" font-size="{n(FONT * 0.9)}" fill="#16354c">{xml(number)}</text>'
            )
        out.append("</g>")
    tags = []
    for net, pins in sorted(conn.nets.items(), key=lambda kv: natural_key(kv[0])):
        if check():
            raise ImportCancelled("已取消连接图导出")
        color = net_colors[net]
        ends = []
        for p in pins:
            _, _, sx, sy, side = pin_xy[p.refdes][p.number]
            ends.append((sx, sy, side, col_of[p.refdes], row_of[p.refdes]))
        if is_power_net(net) or len(pins) >= TAG_NET_PINS or len(pins) == 1:
            for x, y, side, _, _ in ends:
                tags.append(_tag(conn, net, color, x, y, side))
            continue
        if len(pins) == 2:
            (ax, ay, aside, acol, arow), (bx, by, bside, bcol, _) = ends
            acx = _channel_x(acol, aside)
            bcx = _channel_x(bcol, bside)
            ry = _channel_y(rows, arow)
            out.append(
                f'<g><title>{xml(net)} · 2 引脚直连</title>'
                f'<path d="M{n(ax)},{n(ay)} L{n(acx)},{n(ay)} L{n(acx)},{n(ry)} '
                f'L{n(bcx)},{n(ry)} L{n(bcx)},{n(by)} L{n(bx)},{n(by)}" '
                f'fill="none" stroke="{color}" stroke-width="0.8"/>'
                f'<text x="{n((acx + bcx) / 2)}" y="{n(ry - 1.5)}" text-anchor="middle" font-size="{n(FONT * 0.9)}" '
                f'fill="{color}" stroke="#ffffff" stroke-width="1.1" paint-order="stroke">{xml(net)}</text></g>'
            )
            continue
        chx = sorted(_channel_x(c, s) for _, _, s, c, _ in ends)
        hry = sorted(_channel_y(rows, r) for _, _, _, _, r in ends)
        hx = chx[len(chx) // 2]
        hy = hry[len(hry) // 2]
        out.append(f'<g><title>{xml(net)} · {len(pins)} 引脚汇接节点</title>')
        for x, y, side, col, _ in ends:
            cx = _channel_x(col, side)
            out.append(
                f'<path d="M{n(x)},{n(y)} L{n(cx)},{n(y)} L{n(cx)},{n(hy)} L{n(hx)},{n(hy)}" '
                f'fill="none" stroke="{color}" stroke-width="0.7" opacity="0.85"/>'
            )
        out.append(
            f'<circle cx="{n(hx)}" cy="{n(hy)}" r="2.2" fill="{color}"/>'
            f'<text x="{n(hx)}" y="{n(hy - 3.5)}" text-anchor="middle" font-size="{n(FONT * 0.95)}" '
            f'fill="{color}" stroke="#ffffff" stroke-width="1.1" paint-order="stroke">{xml(net)}</text></g>'
        )
    out.extend(tags)
    out.append("</g></svg>\n")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=target.parent, delete=False, suffix=".tmp"
        ) as stream:
            temporary = Path(stream.name)
            stream.write("\n".join(out))
        os.replace(temporary, target)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()
    return {"components": len(conn.components), "nets": len(conn.nets),
            "pins": conn.pin_count, "warnings": len(conn.warnings)}