from pathlib import Path

import pytest

from viewbrd.io import BoardError, load_board
from viewbrd.kicad import arc_points, parse_sexpr

ROOT = Path(__file__).resolve().parents[1]


def test_kicad_import():
    board = load_board(ROOT / "examples" / "minimal.kicad_pcb")
    assert board.nets == ["+3V3", "GND"]
    assert {c.refdes for c in board.components} == {"J1", "R1"}
    assert len([o for o in board.objects if o.kind == "via"]) == 4
    pad = next(
        o
        for o in board.objects
        if o.refdes == "J1" and o.pin == "2" and o.layer == "F.Cu"
    )
    assert (pad.x, pad.y) == pytest.approx((12.54, -10))
    assert pad.rotation == 90
    tracks = [o for o in board.objects if o.kind == "track"]
    assert len(tracks) == 3
    assert any(len(track.points) > 10 for track in tracks)
    assert any(o.kind == "polygon" for o in board.objects)
    assert board.warnings


def test_arc_geometry():
    points = arc_points((0, 0), (1, 1), (2, 0))
    assert points[0] == pytest.approx((0, 0))
    assert points[-1] == pytest.approx((2, 0))
    assert max(p[1] for p in points) == pytest.approx(1, abs=0.002)
    assert arc_points((0, 0), (1, 0), (2, 0)) == [(0, 0), (1, 0), (2, 0)]


def test_backslash_is_not_unicode_escape():
    node = parse_sexpr('(kicad_pcb (property "a" "C:\\\\Temp\\\\你好"))')
    assert node[1][2] == "C:\\Temp\\你好"


@pytest.mark.parametrize(
    "text", ["(kicad_pcb", "(kicad_pcb))", "(board)", "(kicad_pcb)(kicad_pcb)"]
)
def test_bad_sexpr(text):
    with pytest.raises(BoardError):
        parse_sexpr(text)


def test_unrendered_slotted_pad_refuses_edge_measurement(tmp_path):
    from viewbrd.services.measurement import occupied_geometry

    path = tmp_path / "slot.kicad_pcb"
    path.write_text(
        """(kicad_pcb
      (layers (0 "F.Cu" signal))
      (footprint "SLOT" (layer "F.Cu") (at 0 0)
        (property "Reference" "J1")
        (pad "1" thru_hole oval (at 0 0) (size 4 2)
          (drill oval 2 1) (layers "F.Cu"))))""",
        encoding="utf-8",
    )
    board = load_board(path)
    pad = next(o for o in board.objects if o.kind == "pad")
    assert pad.drill == 0
    with pytest.raises(BoardError, match="槽孔"):
        occupied_geometry(pad)
