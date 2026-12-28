import re

import pytest

from viewbrd.demo import demo_board
from viewbrd.domain.errors import BoardError, ImportCancelled
from viewbrd.domain.model import Board, Entity, Layer
from viewbrd.services.connectivity import (
    PALETTE,
    build_connectivity,
    is_power_net,
    natural_key,
    write_connectivity_svg,
)


def make_board(pins, components=()):
    objects = [
        Entity(f"p{i}", "pad", "top", refdes=r, pin=p, net=net, width=1, height=1)
        for i, (r, p, net) in enumerate(pins)
    ]
    objects += [
        Entity(f"c{i}", "component", "top", refdes=r, package=pkg)
        for i, (r, pkg) in enumerate(components)
    ]
    return Board("test", [Layer("top", "TOP", "#ff0000")], objects)


SMALL = [
    ("U1", "1", "SIG_A"), ("U1", "2", "+3V3"),
    ("U1", "3", "SIG_B"), ("U1", "4", "GND"),
    ("R1", "1", "SIG_A"), ("R1", "2", "SIG_B"),
    ("C1", "1", "+3V3"), ("C1", "2", "GND"),
    ("J1", "1", "+3V3"), ("J1", "2", "GND"), ("J1", "3", ""),
]


def test_netlist_rebuild_dedupe_and_natural_order():
    board = make_board(SMALL + [("U1", "1", "SIG_A")],
                       [("U1", "QFP48"), ("R1", "0402"), ("C1", "0402"), ("J1", "HDR3")])
    conn = build_connectivity(board)
    assert conn.components == ["C1", "J1", "R1", "U1"]
    assert conn.pin_count == 11
    assert [p.number for p in conn.pins["U1"]] == ["1", "2", "3", "4"]
    assert {(p.refdes, p.number) for p in conn.nets["SIG_A"]} == {("U1", "1"), ("R1", "1")}
    assert conn.packages["U1"] == "QFP48"
    assert any("无网络" in w for w in conn.warnings)


def test_conflicting_pin_net_keeps_first_and_warns():
    board = make_board([("R9", "1", "NET_A"), ("R9", "1", "NET_B"), ("R9", "2", "NET_A")])
    conn = build_connectivity(board)
    assert conn.pins["R9"][0].net == "NET_A"
    assert any("不一致网络" in w for w in conn.warnings)


def test_svg_content_disclaimer_and_suffix_guard(tmp_path):
    conn = build_connectivity(make_board(SMALL, [("U1", "QFP48")]))
    path = tmp_path / "连接图.svg"
    stats = write_connectivity_svg(conn, path, source="test.brd")
    text = path.read_text(encoding="utf-8")
    assert stats == {"components": 4, "nets": 4, "pins": 11, "warnings": 1}
    for token in ("U1", "R1", "SIG_A", "SIG_B", "+3V3", "GND", "不是原原理图", "test.brd"):
        assert token in text
    assert text.startswith("<svg") and text.rstrip().endswith("</svg>")
    assert not list(tmp_path.glob("*.tmp"))
    with pytest.raises(BoardError):
        write_connectivity_svg(conn, tmp_path / "x.json")


def test_power_tags_hub_and_two_pin_wire_styles(tmp_path):
    conn = build_connectivity(make_board(SMALL))
    path = tmp_path / "c.svg"
    write_connectivity_svg(conn, path)
    text = path.read_text(encoding="utf-8")
    assert "2 引脚直连" in text  # SIG_A / SIG_B wires
    assert "同名标签相连" in text  # +3V3 / GND power tags
    assert is_power_net("+3V3") and is_power_net("AGND") and not is_power_net("I2C_SDA")


def test_empty_board_and_pinless_component_warning(tmp_path):
    with pytest.raises(BoardError):
        build_connectivity(make_board([]))
    board = make_board([("R1", "1", "N1"), ("R1", "2", "N1")], [("U2", "BGA")])
    conn = build_connectivity(board)
    assert any("U2" in w and "无已导入引脚" in w for w in conn.warnings)
    stats = write_connectivity_svg(conn, tmp_path / "c.svg")
    assert stats["components"] == 2


def test_cancel_stops_export(tmp_path):
    conn = build_connectivity(make_board(SMALL))
    with pytest.raises(ImportCancelled):
        write_connectivity_svg(conn, tmp_path / "c.svg", cancelled=lambda: True)
    assert not (tmp_path / "c.svg").exists()


def test_demo_board_roundtrip_and_natural_sort(tmp_path):
    conn = build_connectivity(demo_board())
    assert "U1" in conn.components and conn.nets
    path = tmp_path / "demo.svg"
    stats = write_connectivity_svg(conn, path, source="demo")
    assert stats["components"] == len(conn.components)
    assert path.stat().st_size > 1000
    assert sorted(["R10", "R2", "R1"], key=natural_key) == ["R1", "R2", "R10"]


def test_wires_never_cross_symbol_boxes(tmp_path):
    conn = build_connectivity(demo_board())
    path = tmp_path / "c.svg"
    write_connectivity_svg(conn, path)
    text = path.read_text(encoding="utf-8")
    boxes = [
        tuple(map(float, m))
        for m in re.findall(
            r'<rect x="([-\d.e]+)" y="([-\d.e]+)" width="([-\d.e]+)" '
            r'height="([-\d.e]+)" fill="#f4f8fb"',
            text,
        )
    ]
    assert len(boxes) == len(conn.components)
    wires = re.findall(r'<path d="(M[^"]+)" fill="none" stroke="(#[0-9a-f]{6})"', text)
    assert wires
    for d, color in wires:
        assert color in PALETTE
        pts = [tuple(map(float, m)) for m in re.findall(r"[ML]([-\d.e]+),([-\d.e]+)", d)]
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            for bx, by, bw, bh in boxes:
                if abs(y1 - y2) < 1e-9:
                    inside = by + 1e-6 < y1 < by + bh - 1e-6
                    overlap = min(x1, x2) < bx + bw - 1e-6 and max(x1, x2) > bx + 1e-6
                else:
                    inside = bx + 1e-6 < x1 < bx + bw - 1e-6
                    overlap = min(y1, y2) < by + bh - 1e-6 and max(y1, y2) > by + 1e-6
                assert not (inside and overlap), (d, (bx, by, bw, bh))