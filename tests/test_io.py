from dataclasses import asdict
import json

import pytest

from viewbrd.demo import demo_board
from viewbrd.io import (
    BoardError,
    CadenceExportRequired,
    board_from_dict,
    load_board,
    save_board,
)


def data():
    board = demo_board()
    return {
        "schema": "viewbrd-1",
        "units": "mm",
        "name": board.name,
        "layers": [asdict(l) for l in board.layers],
        "objects": [asdict(o) for o in board.objects],
    }


def test_roundtrip(tmp_path):
    file = tmp_path / "demo.pcb.json"
    board = demo_board()
    save_board(board, file)
    loaded = load_board(file)
    assert loaded.objects == board.objects
    assert loaded.layers == board.layers
    assert loaded.nets == board.nets
    assert loaded.bounds() == pytest.approx((0, 0, 100, 65))


def test_native_brd_never_fakes_parse(tmp_path):
    file = tmp_path / "board.brd"
    file.write_bytes(b"\x00\x01CADENCE\xff")
    with pytest.raises(CadenceExportRequired):
        load_board(file, native_brd=False)
    save_board(demo_board(), str(file) + ".pcb.json")
    board = load_board(file, native_brd=False)
    assert "旁路" in board.warnings[-1]
    assert "board.brd" in board.source


@pytest.mark.parametrize(
    "field,value",
    [
        ("x", float("nan")),
        ("width", -1),
        ("y", float("inf")),
        ("drill", "bad"),
        ("x", True),
        ("x", 1e8),
    ],
)
def test_invalid_geometry(field, value):
    d = data()
    d["objects"][0][field] = value
    with pytest.raises(BoardError):
        board_from_dict(d)


@pytest.mark.parametrize(
    "change",
    [
        "units",
        "schema",
        "layer",
        "duplicate_layer",
        "duplicate_object",
        "points",
        "holes",
        "color",
        "properties",
        "warnings",
        "kind",
    ],
)
def test_invalid_schema(change):
    d = data()
    if change in ("units", "schema"):
        d[change] = "bad"
    elif change == "layer":
        d["objects"][0]["layer"] = "absent"
    elif change == "duplicate_layer":
        d["layers"].append(d["layers"][0])
    elif change == "duplicate_object":
        d["objects"].append(d["objects"][0])
    elif change == "points":
        d["objects"][0]["points"] = [[1]]
    elif change == "holes":
        d["objects"][1]["holes"] = [[[1, 2]]]
    elif change == "color":
        d["layers"][0]["color"] = "#oops!!"
    elif change == "properties":
        d["objects"][0]["properties"] = 1
    elif change == "warnings":
        d["warnings"] = "oops"
    elif change == "kind":
        d["objects"][0]["kind"] = "unknown"
    with pytest.raises(BoardError):
        board_from_dict(d)


def test_bom_and_malformed(tmp_path):
    path = tmp_path / "board.json"
    path.write_text(json.dumps(data()), encoding="utf-8-sig")
    assert load_board(path).objects
    path.write_text("{oops", encoding="utf-8")
    with pytest.raises(BoardError):
        load_board(path)


def test_rotated_pad():
    from viewbrd.model import Entity

    pad = Entity("1", "pad", "top", x=5, y=7, width=4, height=2, rotation=90)
    assert pad.bounds() == pytest.approx((4, 5, 6, 9))


def test_oval_bounds():
    from viewbrd.model import Entity

    pad = Entity("1", "pad", "top", width=4, height=2, shape="oval")
    assert pad.bounds() == pytest.approx((-2, -1, 2, 1))


def test_export_cannot_overwrite_original_brd(tmp_path):
    path = tmp_path / "original.brd"
    path.write_bytes(b"original")
    with pytest.raises(BoardError):
        save_board(demo_board(), path)
    assert path.read_bytes() == b"original"


@pytest.mark.parametrize(
    "header", [b'<?xml version="1.0"?><eagle>', b"PCBNEW-BOARD Version 1"]
)
def test_other_brd_flavors_report_unsupported(tmp_path, header):
    path = tmp_path / "other.brd"
    path.write_bytes(header)
    with pytest.raises(BoardError, match="EAGLE") as result:
        load_board(path)
    assert not isinstance(result.value, CadenceExportRequired)


@pytest.mark.parametrize(
    "name,content,message",
    [
        ("empty.brd", b"", "文件为空"),
        ("broken.kicad_pcb", b"broken", "KiCad PCB"),
        ("broken.json", b"broken", "JSON"),
        ("other.dat", b"other", "不支持"),
    ],
)
def test_clear_format_errors(tmp_path, name, content, message):
    path = tmp_path / name
    path.write_bytes(content)
    with pytest.raises(BoardError, match=message):
        load_board(path)
