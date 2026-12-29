"""Independent parsing regression tests: vendor calls/cache are explicitly barred."""

from pathlib import Path
import json
import subprocess
import hashlib

import pytest

from viewbrd import allegro
from viewbrd.allegro import convert_raw, load_allegro
from viewbrd.io import BoardError, load_board, save_board
from viewbrd.errors import ImportCancelled

ROOT = Path(__file__).resolve().parents[1]


def raw_board():
    component = {"type": 6, "w": 2, "h": 1, "x": 0, "y": 0, "z": 0, "shape": 0}
    empty = {**component, "type": 0}
    stack = {
        "type": 28,
        "key": 30,
        "next": 0,
        "name": 4,
        "fixed": 21,
        "stride": 4,
        "layer_count": 1,
        "start_layer": 0,
        "drill": 0,
        "slot": [0, 0],
        "plated": True,
        "components": [empty.copy() for _ in range(25)],
    }
    stack["components"][23] = component
    stack["components"][14] = component
    return {
        "schema": "viewbrd-allegro-raw-1",
        "units": 3,
        "divisor": 1,
        "magic": 0x140900,
        "strings": {"1": "U1", "2": "GND", "3": "1", "4": "PAD", "5": "PKG"},
        "layer_map": [
            {
                "class": 6,
                "entries": [
                    {"name": "TOP", "flags": 0},
                    {"name": "BOTTOM", "flags": 0},
                ],
            }
        ],
        "blocks": [
            {"type": 27, "key": 1, "next": 0, "name": 2, "assignment": 2},
            {"type": 4, "key": 2, "next": 0, "net": 1, "item": 50},
            {
                "type": 43,
                "key": 10,
                "next": 0,
                "name": 5,
                "instance": 12,
                "coords": [0, 0, 2, 2],
            },
            {"type": 7, "key": 11, "next": 0, "refdes": 1, "footprint": 12},
            {
                "type": 45,
                "key": 12,
                "next": 10,
                "ref": 11,
                "side": 0,
                "x": 10,
                "y": 20,
                "rotation": 90000,
                "graphics": 0,
                "pads": 50,
                "text": 0,
            },
            {
                "type": 13,
                "key": 20,
                "next": 0,
                "name": 3,
                "x": 2,
                "y": 0,
                "rotation": 0,
                "padstack": 30,
            },
            stack,
            {
                "type": 50,
                "key": 50,
                "next": 0,
                "assignment": 2,
                "pad": 20,
                "parent": 12,
                "pin": 0,
                "next_fp": 12,
                "coords": [0, 0, 0, 0],
            },
            {
                "type": 50,
                "key": 51,
                "next": 0,
                "assignment": 0,
                "pad": 20,
                "parent": 10,
                "pin": 0,
                "next_fp": 0,
                "coords": [0, 0, 0, 0],
            },
            {
                "type": 20,
                "key": 60,
                "next": 0,
                "layer": [1, 0xEA],
                "parent": 0,
                "segments": 61,
            },
            {
                "type": 21,
                "key": 61,
                "next": 62,
                "parent": 60,
                "start": [0, 0],
                "end": [30, 0],
                "width": 0.1,
            },
            {
                "type": 21,
                "key": 62,
                "next": 63,
                "parent": 60,
                "start": [30, 0],
                "end": [30, 40],
                "width": 0.1,
            },
            {
                "type": 21,
                "key": 63,
                "next": 64,
                "parent": 60,
                "start": [30, 40],
                "end": [0, 40],
                "width": 0.1,
            },
            {
                "type": 21,
                "key": 64,
                "next": 60,
                "parent": 60,
                "start": [0, 40],
                "end": [0, 0],
                "width": 0.1,
            },
        ],
    }


def test_local_pad_rotation_template_filter_and_masks():
    board = convert_raw(raw_board())
    pads = [o for o in board.objects if o.kind == "pad" and o.layer == "ETCH/TOP"]
    assert len(pads) == 1  # Library template is not an additional placed pad.
    pad = pads[0]
    assert (pad.x, pad.y) == pytest.approx((10, 22))
    assert pad.bounds() == pytest.approx((9.5, 21, 10.5, 23))
    assert pad.net == "GND" and pad.refdes == "U1" and pad.pin == "1"
    assert board.components[0].package == "PKG"
    assert board.bounds() == pytest.approx((0, 0, 30, 40))
    assert next(o for o in board.objects if o.layer == "MASK/TOP").drill == 0
    assert len(board.warnings) == 1


def test_mirrored_pad_keeps_physical_side():
    raw = raw_board()
    next(b for b in raw["blocks"] if b["key"] == 12)["side"] = 1
    board = convert_raw(raw)
    pad = next(o for o in board.objects if o.kind == "pad" and o.layer == "ETCH/BOTTOM")
    assert (pad.x, pad.y) == pytest.approx((10, 18))
    assert any(o.layer == "MASK/BOTTOM" for o in board.objects)


def test_cyclic_chain_fails_without_hanging():
    raw = raw_board()
    next(b for b in raw["blocks"] if b["key"] == 64)["next"] = 61
    with pytest.raises(BoardError, match="循环"):
        convert_raw(raw)


def test_unknown_units_and_zero_divisor_rejected():
    for key, value in [("units", 99), ("divisor", 0)]:
        raw = raw_board()
        raw[key] = value
        with pytest.raises(BoardError):
            convert_raw(raw)


def test_native_binary_error_never_uses_vendor_or_sidecar(tmp_path, monkeypatch):
    path = tmp_path / "中文损坏.brd"
    path.write_bytes(b"invalid-binary")
    save_board(
        __import__("viewbrd.demo", fromlist=["demo_board"]).demo_board(),
        str(path) + ".pcb.json",
    )
    monkeypatch.setattr(allegro, "cache_root", lambda: tmp_path / "standalone-cache")
    original = subprocess.Popen
    commands = []

    def guarded(command, *args, **kwargs):
        assert Path(command[0]).resolve() == allegro.parser_path().resolve()
        assert (
            "extracta" not in str(command).lower()
            and "kicad-cli" not in str(command).lower()
        )
        commands.append(command)
        return original(command, *args, **kwargs)

    monkeypatch.setattr(allegro.subprocess, "Popen", guarded)
    monkeypatch.delenv("CDSROOT", raising=False)
    monkeypatch.delenv("CDS_LIC_FILE", raising=False)
    monkeypatch.setenv("PATH", "")
    with pytest.raises(BoardError, match="独立 BRD 解析失败"):
        load_board(path)
    assert len(commands) == 1
    assert path.read_bytes() == b"invalid-binary"


def _minimal_scene():
    """A tiny valid native scene (one track) for cache-behaviour tests."""
    import struct

    header = json.dumps({
        "schema": "viewbrd-scene-1", "units": "mm", "name": "Allegro",
        "layers": [{"id": "ETCH/TOP", "name": "ETCH/TOP", "color": "#f47778",
                    "kind": "copper", "visible": True, "role": ""}],
        "nets": [], "notes": [], "negative_layers": [], "raw_blocks": 1,
        "parser_blocks_total": 1, "coordinate_resolution_mm": 0.001,
        "raw_by_type": {"0x05": 1},
    }).encode("utf-8")

    def s(text):
        data = text.encode("utf-8")
        return struct.pack("<I", len(data)) + data

    payload = bytearray()
    payload += struct.pack("<B", 2)          # track
    payload += struct.pack("<I", 0)          # layer index
    payload += struct.pack("<i", -1)         # no net
    payload += struct.pack("<B", 0)          # rect
    payload += struct.pack("<6d", 0, 0, 0.1, 0, 0, 0)
    payload += s("") + s("") + s("") + s("")
    payload += struct.pack("<I", 1)          # one property
    payload += s("source_key") + struct.pack("<B", 1) + struct.pack("<q", 1)
    payload += struct.pack("<I", 2) + struct.pack("<4d", 0, 0, 1, 0)
    payload += struct.pack("<I", 0)          # no holes
    out = bytearray(b"VBSCENE1")
    out += struct.pack("<I", 1)
    out += struct.pack("<I", len(header)) + header
    out += struct.pack("<I", 1)
    out += struct.pack("<I", len(payload)) + payload
    return bytes(out)


def test_cache_uses_only_own_parser_hash(tmp_path, monkeypatch):
    source = tmp_path / "中文输入.brd"
    source.write_bytes(b"opaque-fixture")
    monkeypatch.setattr(allegro, "cache_root", lambda: tmp_path / "cache")
    calls = []

    class Process:
        returncode = 0

        def __init__(self, command, **kwargs):
            assert Path(command[0]).resolve() == allegro.parser_path().resolve()
            assert kwargs["stdin"].read() == source.read_bytes()
            calls.append(command)
            kwargs["stdout"].write(_minimal_scene())

        def poll(self):
            return 0

    monkeypatch.setattr(allegro.subprocess, "Popen", Process)
    board = load_allegro(source)
    assert board.name == source.stem and len(calls) == 1
    assert "Cadence" in board.source and "无" in board.source
    load_allegro(source)
    assert len(calls) == 1
    source.write_bytes(b"changed-fixture")
    load_allegro(source)
    assert len(calls) == 2
    load_allegro(source, refresh=True)
    assert len(calls) == 3


def test_cancel_before_launch_does_not_run_process(tmp_path, monkeypatch):
    path = tmp_path / "cancel.brd"
    path.write_bytes(b"data")
    monkeypatch.setattr(
        allegro.subprocess, "Popen", lambda *a, **k: pytest.fail("process must not run")
    )
    with pytest.raises(ImportCancelled):
        load_allegro(path, cancelled=lambda: True)


def test_upstream_source_license_and_hashes_preserved():
    folder = ROOT / "third_party/kicad_allegro"
    manifest = json.loads((folder / "UPSTREAM.json").read_text())
    assert manifest["revision"] == "4f2695149356f0b451602e613ff7ff40aa041d0f"
    for item in manifest["files"]:
        assert (
            hashlib.sha256((folder / item["local"]).read_bytes()).hexdigest()
            == item["sha256"]
        )
    assert "GNU GENERAL PUBLIC LICENSE" in (ROOT / "LICENSE").read_text()
    assert "Copyright Quilter" in (folder / "convert/allegro_parser.cpp").read_text()


def test_live_application_has_no_extracta_discovery():
    for path in (ROOT / "src/viewbrd").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "find_extracta" not in text
        assert "from .cadence" not in text
        assert "CDSROOT" not in text


def test_missing_void_reference_never_creates_solid_copper():
    raw = raw_board()
    raw["blocks"].append(
        {
            "type": 40,
            "key": 70,
            "next": 0,
            "layer": [6, 0],
            "parent": 0,
            "segments": 61,
            "holes": 999999,
            "table": 0,
        }
    )
    next(b for b in raw["blocks"] if b["key"] == 64)["next"] = 70
    board = convert_raw(raw)
    assert not any(o.kind == "polygon" for o in board.objects)
    assert any("省略" in w for w in board.warnings)


def test_round_pad_hole_from_physical_drill_not_display_symbol():
    raw = raw_board()
    stack = next(b for b in raw["blocks"] if b["key"] == 30)
    stack["drill"] = 0.5
    board = convert_raw(raw)
    pad = next(o for o in board.objects if o.layer == "ETCH/TOP" and o.kind == "pad")
    assert pad.drill == 0.5
    assert not next(o for o in board.objects if o.layer == "MASK/TOP").drill


def test_instance_text_chain_preserves_explicit_component_ownership():
    raw = raw_board()
    next(b for b in raw["blocks"] if b["key"] == 12)["text"] = 80
    raw["blocks"].extend(
        [
            {
                "type": 0x30,
                "key": 80,
                "next": 12,
                "graphic": 81,
                "layer": [13, 0xFB],
                "font": 0,
                "x": 10,
                "y": 22,
                "rotation": 0,
                "align": 0,
                "mirror": 0,
            },
            {"type": 0x31, "key": 81, "next": 0, "value": "U1"},
        ]
    )
    board = convert_raw(raw)
    text = next(o for o in board.objects if o.kind == "text")
    assert text.refdes == "U1"
