import math
from pathlib import Path

import pytest

from viewbrd.domain.errors import BoardError
from viewbrd.importers.gerber import GERBER_EXTENSIONS, load_gerber, looks_like_gerber
from viewbrd.services.board_io import load_board


def inch_square(aperture="0.010000"):
    # 2.6 format, inches: a 1-inch (25.4 mm) square drawn as four tracks.
    return (
        "G04 synthetic square*\n"
        "%FSLAX26Y26*%\n%MOIN*%\n"
        f"%ADD10C,{aperture}*%\n%LPD*%\nD10*\n"
        "X0Y0D02*\n"
        "X1000000Y0D01*\n"
        "X1000000Y1000000D01*\n"
        "X0Y1000000D01*\n"
        "X0Y0D01*\n"
        "M02*\n"
    )


def test_inch_format_decodes_to_true_millimetres(tmp_path):
    path = tmp_path / "m1p"  # extension-less, like real artwork
    path.write_text(inch_square(), encoding="ascii")
    board = load_gerber(path)
    tracks = [o for o in board.objects if o.kind == "track"]
    assert len(tracks) == 4
    xs = [p[0] for t in tracks for p in t.points]
    ys = [p[1] for t in tracks for p in t.points]
    assert max(xs) == pytest.approx(25.4, abs=1e-6)
    assert max(ys) == pytest.approx(25.4, abs=1e-6)
    assert tracks[0].width == pytest.approx(0.254, abs=1e-6)


def test_mm_format_and_rect_flash(tmp_path):
    text = (
        "%FSLAX25Y25*%\n%MOMM*%\n"
        "%ADD10C,0.2*%\n%ADD11R,1.0X2.0*%\n%LPD*%\n"
        "D10*\nX0Y0D02*\nX1000000Y0D01*\n"
        "D11*\nX500000Y500000D03*\nM02*\n"
    )
    path = tmp_path / "board.gtl"
    path.write_text(text, encoding="ascii")
    board = load_gerber(path)
    track = next(o for o in board.objects if o.kind == "track")
    assert track.points[-1][0] == pytest.approx(10.0, abs=1e-6)
    pad = next(o for o in board.objects if o.kind == "pad")
    assert pad.width == pytest.approx(1.0) and pad.height == pytest.approx(2.0)
    assert pad.x == pytest.approx(5.0) and pad.y == pytest.approx(5.0)
    assert pad.shape == "rect"


def test_region_becomes_polygon(tmp_path):
    text = (
        "%FSLAX25Y25*%\n%MOMM*%\n%ADD10C,0.1*%\n%LPD*%\nD10*\n"
        "G36*\nX0Y0D02*\nX1000000Y0D01*\nX1000000Y1000000D01*\n"
        "X0Y1000000D01*\nX0Y0D01*\nG37*\nM02*\n"
    )
    path = tmp_path / "pour.gbr"
    path.write_text(text, encoding="ascii")
    board = load_gerber(path)
    polys = [o for o in board.objects if o.kind == "polygon"]
    assert len(polys) == 1
    a, b, c, d = polys[0].bounds()
    assert (c - a, d - b) == pytest.approx((10.0, 10.0), abs=1e-6)


def test_clear_polarity_subtracts_hole(tmp_path):
    text = (
        "%FSLAX25Y25*%\n%MOMM*%\n%ADD10C,0.1*%\n%ADD11C,2.0*%\n%LPD*%\nD10*\n"
        "G36*\nX0Y0D02*\nX1000000Y0D01*\nX1000000Y1000000D01*\n"
        "X0Y1000000D01*\nX0Y0D01*\nG37*\n"
        "%LPC*%\nD11*\nX500000Y500000D03*\n%LPD*%\nM02*\n"
    )
    path = tmp_path / "mask.gts"
    path.write_text(text, encoding="ascii")
    board = load_gerber(path)
    polys = [o for o in board.objects if o.kind == "polygon"]
    assert len(polys) == 1
    assert len(polys[0].holes) == 1  # the clear flash carved a hole


def test_arc_interpolation_produces_curve(tmp_path):
    # Quarter circle CCW from (10,0) to (0,10), centre at origin, radius 10 mm.
    text = (
        "%FSLAX25Y25*%\n%MOMM*%\n%ADD10C,0.2*%\n%LPD*%\nD10*\n"
        "G75*\nX1000000Y0D02*\nG03X0Y1000000I-1000000J0D01*\nM02*\n"
    )
    path = tmp_path / "arc.gbr"
    path.write_text(text, encoding="ascii")
    board = load_gerber(path)
    track = next(o for o in board.objects if o.kind == "track")
    assert len(track.points) > 3  # tessellated, not a straight chord
    for x, y in track.points:
        assert math.hypot(x, y) == pytest.approx(10.0, abs=0.05)


def test_missing_format_statement_rejected(tmp_path):
    path = tmp_path / "bad.gbr"
    path.write_text("%MOIN*%\n%ADD10C,0.1*%\nX0Y0D02*\nX100Y0D01*\nM02*\n", encoding="ascii")
    with pytest.raises(BoardError):
        load_gerber(path)


def test_content_sniff_and_routing(tmp_path):
    assert looks_like_gerber(b"%FSLAX26Y26*%\n%MOIN*%\n")
    assert not looks_like_gerber(b"\x00\x14\x09\x02binarybrd")
    path = tmp_path / "nth"  # no extension
    path.write_text(inch_square(), encoding="ascii")
    board = load_board(path)  # central dispatch must route to Gerber
    assert len(board.objects) == 4
    assert board.layers[0].id == "gerber"


def test_gerber_extensions_listed():
    assert ".gbr" in GERBER_EXTENSIONS and ".gtl" in GERBER_EXTENSIONS


# Real-board regression: only runs when the user's artwork is present.
REAL_FINISH = (
    Path(r"D:\Evan\EQ-DFM\26\S-860-000866")
    / "四会"
    / "S-860-000866-01 REV B（TDT-S027-20)WG"
    / "S-860-000866-01\xa0REV\xa0B（TDT-S027-20)WG"
    / "finish"
)


@pytest.mark.parametrize(
    "name,expected",
    [("nth", (169.0, 118.0)), ("m1p", (170.2, 119.2)), ("l1p", (170.2, 119.2))],
)
def test_real_artwork_true_size(name, expected):
    path = REAL_FINISH / name
    if not path.is_file():
        pytest.skip("real artwork not present on this machine")
    board = load_gerber(path)
    a, b, c, d = board.bounds()
    assert (c - a) == pytest.approx(expected[0], abs=1.5)
    assert (d - b) == pytest.approx(expected[1], abs=1.5)
