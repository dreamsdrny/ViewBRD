"""Extracta fixtures are synthetic; real vendor boards stay in their installation."""

import hashlib
from pathlib import Path
import threading

import pytest

from legacy import cadence_extracta as cadence
from legacy.cadence_extracta import (
    BoardError,
    ImportCancelled,
    convert_outputs,
    import_brd,
    read_records,
    segment_points,
    stitch,
)


def write_records(path, records, fields=None):
    fields = fields or list(dict.fromkeys(k for r in records for k in r))
    lines = ["A!" + "!".join(fields) + "!", "J!synthetic-test!"]
    lines += ["S!" + "!".join(str(r.get(k, "")) for k in fields) + "!" for r in records]
    path.write_text("\n".join(lines), encoding="utf-8")


def line(a, b, tag="5 1 0", typ="SHAPE", cls="ETCH", sub="TOP"):
    return {
        "CLASS": cls,
        "SUBCLASS": sub,
        "RECORD_TAG": tag,
        "GRAPHIC_DATA_NAME": "LINE",
        "GRAPHIC_DATA_NUMBER": "257",
        "GRAPHIC_DATA_1": str(a[0]),
        "GRAPHIC_DATA_2": str(a[1]),
        "GRAPHIC_DATA_3": str(b[0]),
        "GRAPHIC_DATA_4": str(b[1]),
        "GRAPHIC_DATA_5": "0",
        "GRAPHIC_DATA_10": typ,
        "NET_NAME": "GND",
    }


@pytest.fixture
def outputs(tmp_path):
    write_records(
        tmp_path / "board.txt",
        [{"BOARD_NAME": "demo.brd", "BOARD_UNITS": "millimeters"}],
    )
    write_records(
        tmp_path / "layers.txt",
        [
            {
                "LAYER_SORT": "1",
                "LAYER_SUBCLASS": "TOP",
                "LAYER_CONDUCTOR": "YES",
                "LAYER_ARTWORK": "POSITIVE",
            },
            {
                "LAYER_SORT": "2",
                "LAYER_SUBCLASS": "BOTTOM",
                "LAYER_CONDUCTOR": "YES",
                "LAYER_ARTWORK": "POSITIVE",
            },
        ],
    )
    write_records(
        tmp_path / "symbols.txt",
        [
            {
                "SYM_TYPE": "PACKAGE",
                "REFDES": "U1",
                "SYM_NAME": "SOIC8",
                "SYM_MIRROR": "NO",
                "SYM_ROTATE": "90",
                "SYM_X": "10",
                "SYM_Y": "10",
                "SYM_BOX_X1": "8",
                "SYM_BOX_Y1": "8",
                "SYM_BOX_X2": "12",
                "SYM_BOX_Y2": "12",
            }
        ],
    )
    write_records(
        tmp_path / "pins.txt",
        [
            {
                "CLASS": "PIN",
                "REFDES": "J1",
                "PIN_NUMBER": "1",
                "PIN_X": "5",
                "PIN_Y": "5",
                "DRILL_HOLE_NAME": "0.9",
                "DRILL_HOLE_X": "5",
                "DRILL_HOLE_Y": "5",
            }
        ],
    )
    write_records(
        tmp_path / "paddefs.txt",
        [{"PAD_NAME": "PTH", "LAYER": "~DRILL", "APADSHAPE1": "CIRCLE_DRILL"}],
    )
    exterior = [(0, 0), (20, 0), (20, 20), (0, 20), (0, 0)]
    hole = [(8, 8), (12, 8), (12, 12), (8, 12), (8, 8)]
    geometry = [
        line(a, b, f"5 {i + 1} 0")
        for i, (a, b) in enumerate(zip(exterior, exterior[1:]))
    ]
    geometry += [
        line(a, b, f"5 {i + 5} 1", "VOID")
        for i, (a, b) in enumerate(zip(hole, hole[1:]))
    ]
    geometry += [
        {
            "CLASS": "PIN",
            "SUBCLASS": "TOP",
            "RECORD_TAG": "8 1",
            "GRAPHIC_DATA_NAME": "CIRCLE",
            "GRAPHIC_DATA_NUMBER": "2",
            "GRAPHIC_DATA_1": "5",
            "GRAPHIC_DATA_2": "5",
            "GRAPHIC_DATA_3": "1.8",
            "GRAPHIC_DATA_4": "1.8",
            "REFDES": "J1",
            "PIN_NUMBER": "1",
            "PAD_STACK_NAME": "PTH",
            "NET_NAME": "GND",
            "PIN_X": "5",
            "PIN_Y": "5",
        },
        {
            "CLASS": "PIN",
            "SUBCLASS": "SOLDERMASK_TOP",
            "RECORD_TAG": "9 1",
            "GRAPHIC_DATA_NAME": "FIG_RECTANGLE",
            "GRAPHIC_DATA_NUMBER": "6",
            "GRAPHIC_DATA_1": "5",
            "GRAPHIC_DATA_2": "5",
            "GRAPHIC_DATA_3": "2.1",
            "GRAPHIC_DATA_4": "1.5",
            "REFDES": "J1",
            "PIN_NUMBER": "1",
            "PAD_STACK_NAME": "PTH",
            "NET_NAME": "GND",
            "PIN_X": "5",
            "PIN_Y": "5",
        },
        {
            "CLASS": "BOARD GEOMETRY",
            "SUBCLASS": "DESIGN_OUTLINE",
            "RECORD_TAG": "10 1",
            "GRAPHIC_DATA_NAME": "RECTANGLE",
            "GRAPHIC_DATA_NUMBER": "259",
            "GRAPHIC_DATA_1": "0",
            "GRAPHIC_DATA_2": "0",
            "GRAPHIC_DATA_3": "20",
            "GRAPHIC_DATA_4": "20",
            "GRAPHIC_DATA_5": "0",
        },
    ]
    write_records(tmp_path / "geometry.txt", geometry)
    return tmp_path


def test_conversion_real_fields_shapes_holes_films(outputs):
    board = convert_outputs(outputs)
    assert board.name == "demo"
    assert board.bounds() == pytest.approx((0, 0, 20, 20))
    pour = next(o for o in board.objects if o.kind == "polygon")
    assert len(pour.points) == 4 and len(pour.holes) == 1
    pad = next(o for o in board.objects if o.kind == "pad" and o.layer == "ETCH/TOP")
    assert pad.drill == 0.9
    mask = next(o for o in board.objects if o.layer == "MASK/TOP")
    assert mask.shape == "rect" and mask.width == 2.1 and mask.height == 1.5
    assert not mask.drill and not mask.holes  # Mask aperture is NOT a copper annulus.
    assert board.components[0].rotation == 90


def test_mil_conversion(outputs):
    write_records(
        outputs / "board.txt", [{"BOARD_NAME": "mil.brd", "BOARD_UNITS": "mils"}]
    )
    board = convert_outputs(outputs)
    assert board.bounds() == pytest.approx((0, 0, 0.508, 0.508))
    assert next(o for o in board.objects if o.kind == "pad").drill == pytest.approx(
        0.02286
    )


def test_missing_void_is_not_solid_copper(outputs):
    records = read_records(outputs / "geometry.txt")
    records = [r for r in records if r.get("RECORD_TAG") != "5 8 1"]
    write_records(outputs / "geometry.txt", records)
    board = convert_outputs(outputs)
    assert not any(o.kind == "polygon" for o in board.objects)
    assert any("省略" in w for w in board.warnings)


def test_arc_direction_and_full_circle():
    record = {
        "GRAPHIC_DATA_NAME": "ARC",
        **{
            f"GRAPHIC_DATA_{i}": str(v)
            for i, v in enumerate((1, 0, -1, 0, 0, 0, 1, 0.2, "COUNTERCLOCKWISE"), 1)
        },
    }
    pts, width = segment_points(record, 1)
    assert max(p[1] for p in pts) > 0.99 and width == 0.2
    record["GRAPHIC_DATA_9"] = "CLOCKWISE"
    pts, _ = segment_points(record, 1)
    assert min(p[1] for p in pts) < -0.99
    record["GRAPHIC_DATA_3"] = "1"
    pts, _ = segment_points(record, 1)
    assert len(pts) > 100 and pts[0] == pts[-1]


def test_stitch_reversed_and_disconnected():
    assert stitch(
        [[(0, 0), (1, 0)], [(1, 1), (1, 0)], [(1, 1), (0, 1)], [(0, 0), (0, 1)]]
    ) == [[(0, 0), (1, 0), (1, 1), (0, 1)]]
    with pytest.raises(BoardError):
        stitch([[(0, 0), (1, 0)]])


def test_corrupted_fields_rejected(tmp_path):
    path = tmp_path / "broken.txt"
    path.write_text("A!A!B!\nS!one!two!three!", encoding="utf-8")
    with pytest.raises(BoardError, match="字段数"):
        read_records(path)


def test_import_cache_content_hash_and_source_unchanged(outputs, tmp_path, monkeypatch):
    source = tmp_path / "原始测试.brd"
    source.write_bytes(b"original-binary")
    original = hashlib.sha256(source.read_bytes()).hexdigest()
    tool = tmp_path / "extracta.exe"
    tool.write_bytes(b"fake")
    monkeypatch.setattr(cadence, "cache_root", lambda: tmp_path / "cache")
    calls = []

    class Process:
        returncode = 0

        def __init__(self, command, **kwargs):
            calls.append(command)
            for target in command[5:]:
                p = Path(target)
                p.write_bytes((outputs / p.name).read_bytes())

        def poll(self):
            return 0

    monkeypatch.setattr(cadence.subprocess, "Popen", Process)
    board = import_brd(source, str(tool))
    assert board.name == source.stem and len(calls) == 1
    assert hashlib.sha256(source.read_bytes()).hexdigest() == original
    import_brd(source, str(tool))
    assert len(calls) == 1
    source.write_bytes(b"different")
    import_brd(source, str(tool))
    assert len(calls) == 2
    import_brd(source, str(tool), refresh=True)
    assert len(calls) == 3


def test_import_cancel_and_missing_tool(tmp_path):
    path = tmp_path / "board.brd"
    path.write_bytes(b"data")
    with pytest.raises(BoardError, match="未找到"):
        import_brd(path, "missing.exe")
    tool = tmp_path / "extracta.exe"
    tool.write_bytes(b"fake")
    with pytest.raises(ImportCancelled):
        import_brd(path, str(tool), cancelled=lambda: True)


def test_process_cancel_kills_only_our_child(outputs, tmp_path, monkeypatch):
    source = tmp_path / "board.brd"
    source.write_bytes(b"board")
    tool = tmp_path / "extracta.exe"
    tool.write_bytes(b"tool")
    monkeypatch.setattr(cadence, "cache_root", lambda: tmp_path / "cache")
    started = threading.Event()
    state = {"killed": False, "waited": False}

    class Process:
        def __init__(self, *args, **kwargs):
            started.set()

        def poll(self):
            return 1 if state["killed"] else None

        def kill(self):
            state["killed"] = True

        def wait(self):
            state["waited"] = True

    monkeypatch.setattr(cadence.subprocess, "Popen", Process)
    with pytest.raises(ImportCancelled):
        import_brd(source, str(tool), cancelled=started.is_set)
    assert state == {"killed": True, "waited": True}
    assert source.read_bytes() == b"board"


def test_process_error_keeps_actionable_log(tmp_path, monkeypatch):
    source = tmp_path / "board.brd"
    source.write_bytes(b"board")
    tool = tmp_path / "extracta.exe"
    tool.write_bytes(b"tool")
    monkeypatch.setattr(cadence, "cache_root", lambda: tmp_path / "cache")

    class Process:
        returncode = 3

        def __init__(self, *args, **kwargs):
            kwargs["stdout"].write(b"license checkout failed")

        def poll(self):
            return 3

    monkeypatch.setattr(cadence.subprocess, "Popen", Process)
    with pytest.raises(BoardError, match="license checkout failed"):
        import_brd(source, str(tool))
