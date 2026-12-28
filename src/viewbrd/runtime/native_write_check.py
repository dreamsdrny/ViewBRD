"""Synthetic standalone writer acceptance. Never vendor data or external EDA."""

import hashlib
import json
from pathlib import Path
import struct
import tempfile


def synthetic_brd(start=0, count=4, magic=0x00140902):
    """Minimal 17.x object records used for parser/writer selftests, not CAD output."""
    strings = {1: b"GND", 2: b"ROUND_STACK", 3: b"TOP", 4: b"I1", 5: b"I2", 6: b"BOTTOM"}
    header = bytearray(0x1200)
    struct.pack_into("<5I", header, 0, magic, 3, 1, 3, 9)
    struct.pack_into("<I", header, 20, 11)
    struct.pack_into("<II", header, 24, 0x000A0D0A, 0)
    for i in range(23):
        struct.pack_into("<II", header, 0x3c + i * 8, 101+i, 0)
    struct.pack_into("<II", header, 0x3c + 3 * 8, 104, 400)
    struct.pack_into("<II", header, 0x3c + 5 * 8, 106, 100)
    struct.pack_into("<II", header, 0x3c + 6 * 8, 107, 200)
    struct.pack_into("<I", header, 0x138, 500)
    header[0x180] = 3
    struct.pack_into("<I", header, 0x194, len(strings))
    struct.pack_into("<I", header, 0x26c, 1000)
    struct.pack_into("<I", header, 0x428 + 6 * 8 + 4, 150)
    encoded_strings = bytearray()
    for key, value in strings.items():
        encoded_strings.extend(struct.pack("<I", key) + value + b"\0")
        while len(encoded_strings) % 4:
            encoded_strings.append(0)
    layer = bytearray(struct.pack("<BBH", 0x2a, 0, 4))
    if magic != 0x00140500:
        layer.extend(struct.pack("<I", 0))
    for key in (3, 4, 5, 6):
        layer.extend(struct.pack("<III", key, 0, 0))
    layer.extend(struct.pack("<I", 150))
    net = struct.pack("<15I", 0x1b, 100, 106, 1, 0, 0, 0, 302, 0, 0, 0, 0, 0, 0, 0)
    stack = bytearray(192 + (21 + count * 4) * 36)
    struct.pack_into("<BBBBIII", stack, 0, 0x1c, 0, 0, start, 200, 107, 2)
    stack[28] = 0 if count == 4 else 0x10
    stack[30] = 0x20
    struct.pack_into("<H", stack, 44, count)
    struct.pack_into("<I", stack, 64, 300)
    for i in range(count):
        at = 192 + (21 + i * 4 + 2) * 36
        stack[at] = 2
        struct.pack_into("<ii", stack, at + 8, 600, 600)
    assignment = struct.pack("<5I", 4, 300, 100, 100, 301)
    shape_assignment = struct.pack("<5I", 4, 302, 300, 100, 400)
    if magic != 0x00140500:
        assignment += struct.pack("<I", 0)
        shape_assignment += struct.pack("<I", 0)
    via = struct.pack("<8I2i6I4i", 0x00120033, 301, 300, 300, 0, 0, 0, 0,
                      5000, 5000, 0, 200, 0, 0, 0, 0, 4700, 4700, 5300, 5300)
    shape = struct.pack("<19I", 0x00060028, 400, 302, 302, 32, 1, 0, 0, 0, 0, 401, 0, 0, 0, 0, 0, 0, 10000, 10000)
    segments = bytearray()
    points = [(0, 0), (10000, 0), (10000, 10000), (0, 10000)]
    for i, (a, b) in enumerate(zip(points, points[1:] + points[:1])):
        segments.extend(struct.pack("<7I4i", 0x15 if a[1] == b[1] else 0x17, 401+i, 402+i if i < 3 else 400, 400, 32, 0, 0, *a, *b))
    return bytes(header + encoded_strings + layer + net + stack + assignment + via + shape_assignment + shape + segments)


def run_native_write_check(filename):
    from ..design import DesignDocument
    from ..editing import Editor
    from ..editing.features import SetCopper, SetVia
    from ..importers.allegro_geometry import convert_raw
    from ..writers.allegro import parse_bytes, save_native_brd

    target = Path(filename)
    target.parent.mkdir(parents=True, exist_ok=True)
    results = []
    with tempfile.TemporaryDirectory(prefix="write-check-", dir=target.parent) as folder:
        work = Path(folder)
        for kind, start, count, first, last in (("through", 0, 4, "ETCH/TOP", "ETCH/BOTTOM"),
                                               ("blind", 0, 2, "ETCH/TOP", "ETCH/I1"),
                                               ("buried", 1, 2, "ETCH/I1", "ETCH/I2")):
            source = synthetic_brd(start, count)
            path = work / "source.brd"
            path.write_bytes(source)
            raw = parse_bytes(source, work, "original")
            doc = DesignDocument(convert_raw(raw), source_path=str(path), source_sha256=hashlib.sha256(source).hexdigest())
            editor = Editor(doc)
            editor.execute(SetCopper("ETCH/TOP", "GND", 15, 15, width=2, height=2))
            editor.execute(SetVia(7, 8, .6, .3, first, last, "GND", kind))
            saved = work / (kind + ".brd")
            save_native_brd(editor.document, saved)
            board = convert_raw(parse_bytes(saved.read_bytes(), work, "readback"))
            added = [o for o in board.objects if o.kind == "via" and o.x == 7 and o.y == 8]
            if len(added) != count or path.read_bytes() != source:
                raise RuntimeError("Standalone native selftest layer span/source mismatch")
            results.append({"kind": kind, "layers": [o.layer for o in added], "own_parser_reopen": True})
    target.write_text(json.dumps({"passed": True, "synthetic_only": True, "vendor_called": False,
                                  "external_cad_compatibility_verified": False, "cases": results}, indent=2), encoding="utf-8")
    return 0
