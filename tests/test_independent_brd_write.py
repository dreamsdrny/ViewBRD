"""Real binary parser/writer round trips. No Cadence or other EDA invocation.

Synthetic files exercise record layouts only, NOT external CAD acceptance.
"""

import hashlib
from copy import deepcopy
from pathlib import Path
import struct

import pytest

from viewbrd.design import DesignDocument
from viewbrd.domain.errors import BoardError, ImportCancelled
from viewbrd.editing import Editor
from viewbrd.editing.features import SetCopper, SetVia, SetCopperContour, SetOpening
from viewbrd.importers.allegro_geometry import convert_raw
from viewbrd.writers.allegro import parse_bytes, save_native_brd, BinaryEdits


def synthetic_brd(start=0, count=4, magic=0x00140902):
    """17.x database with original network, round padstack, via, static copper."""
    assert magic in (0x00140902, 0x00140500, 0x00141502)
    strings = {1: b"GND", 2: b"ROUND_STACK", 3: b"TOP", 4: b"I1", 5: b"I2", 6: b"BOTTOM"}
    header = bytearray(0x1200)
    struct.pack_into("<5I", header, 0, magic, 3, 1, 3, 9)
    struct.pack_into("<I", header, 20, 12)
    struct.pack_into("<II", header, 24, 0x000A0D0A, 0)
    for i in range(23):
        struct.pack_into("<II", header, 0x3c + i * 8, 101+i, 0)
    struct.pack_into("<II", header, 0x3c + 3 * 8, 104, 400)
    struct.pack_into("<II", header, 0x3c + 5 * 8, 106, 100)
    struct.pack_into("<II", header, 0x3c + 6 * 8, 107, 200)
    struct.pack_into("<I", header, 0x138, 500)
    header[0x180] = 3  # mm
    struct.pack_into("<I", header, 0x194, len(strings))
    struct.pack_into("<I", header, 0x26c, 1000)  # 0.001 mm coordinate unit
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
    net = struct.pack("<15I", 0x1b, 100, 106, 1, 0, 0, 0, 300, 0, 0, 0, 0, 0, 0, 0)
    stack = bytearray(192 + (21 + count * 4) * 36)
    struct.pack_into("<BBBBIII", stack, 0, 0x1c, 0, 0, start, 200, 107, 2)
    stack[28] = 0 if count == 4 else 0x10
    stack[30] = 0x20  # plated
    struct.pack_into("<H", stack, 44, count)
    struct.pack_into("<I", stack, 64, 300)
    for i in range(count):
        at = 192 + (21 + i * 4 + 2) * 36
        stack[at] = 2
        struct.pack_into("<ii", stack, at + 8, 600, 600)
    assignment = struct.pack("<5I", 4, 300, 100, 100, 301)
    if magic != 0x00140500:
        assignment += struct.pack("<I", 0)
    via = struct.pack("<8I2i6I4i", 0x00120033, 301, 300, 300, 0, 0, 0, 0,
                      5000, 5000, 0, 200, 0, 0, 0, 0, 4700, 4700, 5300, 5300)
    shape_assignment = struct.pack("<5I", 4, 302, 300, 100, 400)
    if magic != 0x00140500:
        shape_assignment += struct.pack("<I", 0)
    # Net assignment head includes both physical objects.
    net = bytearray(net)
    struct.pack_into("<I", net, 28, 302)
    shape = struct.pack("<19I", 0x00060028, 400, 302, 302, 32, 1, 0, 0, 0, 0, 401, 0, 0, 0, 0, 0, 0, 10000, 10000)
    segments = bytearray()
    pts = [(0, 0), (10000, 0), (10000, 10000), (0, 10000)]
    for i, (a, b) in enumerate(zip(pts, pts[1:] + pts[:1])):
        typ = 0x15 if a[1] == b[1] else 0x17
        segments.extend(struct.pack("<7I4i", typ, 401+i, 402+i if i < 3 else 400, 400, 32, 0, 0, *a, *b))
    return bytes(header + encoded_strings + layer + net + stack + assignment + via + shape_assignment + shape + segments)


def load_document(tmp_path, source=None):
    path = tmp_path / "input.brd"
    data = source if source is not None else synthetic_brd()
    path.write_bytes(data)
    raw = parse_bytes(data, tmp_path, "fixture")
    board = convert_raw(raw)
    return DesignDocument(board, source_path=str(path), source_sha256=hashlib.sha256(data).hexdigest()), raw, data


@pytest.mark.parametrize("magic", [0x00140500, 0x00140902, 0x00141502])
def test_original_binary_reopens_and_map_matches_real_offsets(tmp_path, magic):
    doc, raw, source = load_document(tmp_path, synthetic_brd(magic=magic))
    assert len(doc.base_board().objects) == 5  # 4 layer via + copper
    assert len(raw["write_map"]) == 11
    for item in raw["write_map"]:
        assert source[item["offset"]] == item["type"]


def test_independent_copper_add_replace_holes_and_unmodified_bytes_preserved(tmp_path):
    doc, raw, source = load_document(tmp_path)
    editor = Editor(doc)
    copper = next(o for o in doc.base_board().objects if o.kind == "polygon")
    editor.execute(SetCopperContour(copper.id, ((0, 0), (12, 0), (12, 10), (0, 10)),
                                    (((2, 2), (3, 2), (3, 3), (2, 3)),)))
    editor.execute(SetCopper("ETCH/BOTTOM", "GND", 15, 15, width=2, height=2))
    target = tmp_path / "edited.brd"
    save_native_brd(editor.document, target)
    output = target.read_bytes()
    assert output[:20] == source[:20] and output != source and output[0] != ord('{')
    assert Path(doc.source_path).read_bytes() == source
    result = convert_raw(parse_bytes(output, tmp_path, "result"))
    copper_shapes = [o for o in result.objects if o.kind == "polygon"]
    assert len(copper_shapes) == 2 and any(len(o.holes) == 1 for o in copper_shapes)
    assert all(o.net == "GND" for o in copper_shapes)
    edits = BinaryEdits(source, raw)
    edits.copper_shape(editor.document.overrides[copper.id], copper.properties["source_key"])
    rebuilt = edits.finish()
    assert all(a == b for i, (a, b) in enumerate(zip(source, rebuilt)) if i not in edits.allowed)


@pytest.mark.parametrize("kind,start,count,first,last,expected", [
    ("through", 0, 4, "ETCH/TOP", "ETCH/BOTTOM", ["ETCH/TOP", "ETCH/I1", "ETCH/I2", "ETCH/BOTTOM"]),
    ("blind", 0, 2, "ETCH/TOP", "ETCH/I1", ["ETCH/TOP", "ETCH/I1"]),
    ("blind", 2, 2, "ETCH/I2", "ETCH/BOTTOM", ["ETCH/I2", "ETCH/BOTTOM"]),
    ("buried", 1, 2, "ETCH/I1", "ETCH/I2", ["ETCH/I1", "ETCH/I2"]),
])
def test_native_physical_holes_exact_existing_stack_layer_span(tmp_path, kind, start, count, first, last, expected):
    doc, raw, source = load_document(tmp_path, synthetic_brd(start, count))
    editor = Editor(doc)
    editor.execute(SetVia(7, 8, .6, .3, first, last, "GND", kind))
    target = tmp_path / "hole.brd"
    save_native_brd(editor.document, target)
    result = convert_raw(parse_bytes(target.read_bytes(), tmp_path, "saved"))
    holes = [o for o in result.objects if o.kind == "via" and abs(o.x-7) < 1e-6 and abs(o.y-8) < 1e-6]
    assert [o.layer for o in holes] == expected
    assert all(o.drill == pytest.approx(.3) for o in holes)
    assert Path(doc.source_path).read_bytes() == source


def test_missing_exact_padstack_refused_not_written_as_through_via(tmp_path):
    doc, raw, source = load_document(tmp_path)
    editor = Editor(doc)
    editor.execute(SetVia(7, 8, .6, .3, "ETCH/TOP", "ETCH/I1", "GND", "blind"))
    target = tmp_path / "existing.brd"
    target.write_bytes(b"existing-output")
    with pytest.raises(BoardError, match="padstack"):
        save_native_brd(editor.document, target)
    assert target.read_bytes() == b"existing-output" and Path(doc.source_path).read_bytes() == source


def test_rejects_dynamic_plane_unsupported_edit_source_change_and_original_target(tmp_path):
    doc, raw, source = load_document(tmp_path)
    editor = Editor(doc)
    editor.execute(SetOpening("top", 1, 1))
    with pytest.raises(BoardError, match="开窗"):
        save_native_brd(editor.document, tmp_path / "bad.brd")
    with pytest.raises(BoardError, match="覆盖原始"):
        save_native_brd(doc, doc.source_path)
    Path(doc.source_path).write_bytes(source + b"\0\0\0\0")
    with pytest.raises(BoardError, match="源板已变化"):
        save_native_brd(doc, tmp_path / "bad.brd")
    assert not (tmp_path / "bad.brd").exists()


def test_cancelled_writer_preserves_existing_output(tmp_path):
    doc, raw, source = load_document(tmp_path)
    target = tmp_path / "old.brd"
    target.write_bytes(b"old")
    with pytest.raises(ImportCancelled):
        save_native_brd(doc, target, cancelled=lambda: True)
    assert target.read_bytes() == b"old"


def test_no_vendor_process_invoked_by_independent_save(tmp_path, monkeypatch):
    import viewbrd.writers.allegro as writer

    doc, raw, source = load_document(tmp_path)
    editor = Editor(doc)
    editor.execute(SetVia(7, 8, .6, .3, "ETCH/TOP", "ETCH/BOTTOM", "GND", "through"))
    original = writer.subprocess.Popen
    calls = []
    def guarded(command, *args, **kwargs):
        assert Path(command[0]).resolve() == writer.parser_path().resolve()
        calls.append(command)
        return original(command, *args, **kwargs)
    monkeypatch.setattr(writer.subprocess, "Popen", guarded)
    save_native_brd(editor.document, tmp_path / "safe.brd")
    assert len(calls) == 2


def test_trailing_zero_padding_is_rejected_instead_of_appending_after_end_marker(tmp_path):
    doc, raw, source = load_document(tmp_path, synthetic_brd() + b"\0" * 16)
    editor = Editor(doc)
    editor.execute(SetCopper("ETCH/TOP", "GND", 15, 15, width=2, height=2))
    output = tmp_path / "padding.brd"
    with pytest.raises(BoardError, match="布局"):
        save_native_brd(editor.document, output)
    assert not output.exists()
    assert raw["write_map"][-1]["end"] == len(source) - 16


@pytest.mark.parametrize("flags", [0x101, 0x1001, 0x3001, 0])
def test_dynamic_or_unknown_copper_flag_refused(tmp_path, flags):
    doc, raw, source = load_document(tmp_path)
    shape = next(o for o in doc.base_board().objects if o.kind == "polygon")
    location = next(item for item in raw["write_map"] if item["key"] == shape.properties["source_key"])
    data = bytearray(source)
    struct.pack_into("<I", data, location["offset"] + 20, flags)
    Path(doc.source_path).write_bytes(data)
    raw = parse_bytes(data, tmp_path, "dynamic")
    doc = DesignDocument(convert_raw(raw), source_path=doc.source_path, source_sha256=hashlib.sha256(data).hexdigest())
    editor = Editor(doc)
    editor.execute(SetCopperContour(shape.id, ((0, 0), (12, 0), (12, 10), (0, 10))))
    with pytest.raises(BoardError, match="类型未知"):
        save_native_brd(editor.document, tmp_path / "dynamic.brd")


def test_output_verification_failure_preserves_existing_file(tmp_path, monkeypatch):
    import viewbrd.writers.allegro as writer

    doc, raw, source = load_document(tmp_path)
    editor = Editor(doc)
    editor.execute(SetCopper("ETCH/TOP", "GND", 15, 15, width=2, height=2))
    original = writer.parse_bytes
    def corrupted_verification(data, work, stem, cancelled=None):
        parsed = original(data, work, stem, cancelled)
        if stem == "verify":
            # Keep valid syntax but deliberately corrupt the emitted new shape.
            shape = max((b for b in parsed["blocks"] if b["type"] == 0x28), key=lambda b: b["key"])
            seg = next(b for b in parsed["blocks"] if b["key"] == shape["segments"])
            seg["start"][0] += 1000
        return parsed
    monkeypatch.setattr(writer, "parse_bytes", corrupted_verification)
    target = tmp_path / "old.brd"
    target.write_bytes(b"old-output")
    with pytest.raises(BoardError):
        save_native_brd(editor.document, target)
    assert target.read_bytes() == b"old-output"
    assert Path(doc.source_path).read_bytes() == source


def test_edit_source_signature_mismatch_rejected(tmp_path):
    doc, raw, source = load_document(tmp_path)
    doc._base.objects[0].x += 1
    editor = Editor(doc)
    editor.execute(SetVia(7, 8, .6, .3, "ETCH/TOP", "ETCH/BOTTOM", "GND", "through"))
    with pytest.raises(BoardError, match="基准几何"):
        save_native_brd(editor.document, tmp_path / "mismatch.brd")


def test_new_stack_not_guessed_when_round_dimensions_equal_but_thermal_differs(tmp_path):
    doc, raw, source = load_document(tmp_path)
    extra = deepcopy(next(b for b in raw["blocks"] if b["type"] == 0x1c))
    extra["key"] = 499
    extra["components"][0]["w"] = 100
    raw["blocks"].append(extra)
    edits = BinaryEdits(source, raw)
    from viewbrd.design.features import Via

    with pytest.raises(BoardError, match="不能任意选择"):
        edits.matching_stack(Via("new", 7, 8, .6, .3, "ETCH/TOP", "ETCH/BOTTOM", "GND", "through"))


@pytest.mark.parametrize("magic", [0x00140500, 0x00140902, 0x00141502])
def test_version_specific_assignment_length_preserved_for_copper_and_hole(tmp_path, magic):
    doc, raw, source = load_document(tmp_path, synthetic_brd(magic=magic))
    editor = Editor(doc)
    editor.execute(SetCopper("ETCH/TOP", "GND", 15, 15, width=2, height=2))
    editor.execute(SetVia(7, 8, .6, .3, "ETCH/TOP", "ETCH/BOTTOM", "GND", "through"))
    target = tmp_path / "new.brd"
    save_native_brd(editor.document, target)
    saved = parse_bytes(target.read_bytes(), tmp_path, "versioned")
    assert saved["magic"] == magic
    assert len([b for b in saved["blocks"] if b["type"] == 0x33]) == 2
    expected_size = 20 if magic == 0x00140500 else 24
    assert all(b["end"] - b["offset"] == expected_size for b in saved["write_map"] if b["type"] == 4)


def test_roundtrip_cancel_before_publish_and_changed_source_leave_outputs_untouched(tmp_path):
    doc, raw, source = load_document(tmp_path)
    editor = Editor(doc)
    editor.execute(SetCopper("ETCH/TOP", "GND", 15, 15, width=2, height=2))
    out = tmp_path / "existing.brd"
    out.write_bytes(b"old")
    state = {"cancel": False}
    def progress(message):
        if "重新解析" in message:
            state["cancel"] = True
    with pytest.raises(ImportCancelled):
        save_native_brd(editor.document, out, progress=progress, cancelled=lambda: state["cancel"])
    assert out.read_bytes() == b"old"
    assert Path(doc.source_path).read_bytes() == source
    assert not list(tmp_path.glob("native-save-*"))


def test_reopen_saved_file_then_modify_its_static_copper(tmp_path):
    doc, raw, source = load_document(tmp_path)
    editor = Editor(doc)
    editor.execute(SetCopper("ETCH/BOTTOM", "GND", 15, 15, width=2, height=2))
    target = tmp_path / "first.brd"
    save_native_brd(editor.document, target)
    first = target.read_bytes()
    first_raw = parse_bytes(first, tmp_path, "first")
    new_doc = DesignDocument(convert_raw(first_raw), source_path=str(target), source_sha256=hashlib.sha256(first).hexdigest())
    new_shape = next(o for o in new_doc.base_board().objects if o.kind == "polygon" and o.layer == "ETCH/BOTTOM")
    second_editor = Editor(new_doc)
    second_editor.execute(SetCopperContour(new_shape.id, ((14, 14), (18, 14), (18, 18), (14, 18)),
                                           (((15, 15), (16, 15), (16, 16), (15, 16)),)))
    output = tmp_path / "second.brd"
    save_native_brd(second_editor.document, output)
    readback = convert_raw(parse_bytes(output.read_bytes(), tmp_path, "second"))
    changed = next(o for o in readback.objects if o.layer == "ETCH/BOTTOM" and o.kind == "polygon")
    assert changed.bounds() == (14, 14, 18, 18) and len(changed.holes) == 1
    assert target.read_bytes() == first and Path(doc.source_path).read_bytes() == source
