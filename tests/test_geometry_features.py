"""Mask size, copper holes and physical blind/buried via span regression tests."""

from dataclasses import asdict
import json

import pytest

from viewbrd.design import DesignDocument
from viewbrd.domain.model import Board, Entity, Layer
from viewbrd.domain.errors import BoardError
from viewbrd.design.features import check_polygon
from viewbrd.editing import Editor
from viewbrd.editing.commands import SetPlacement
from viewbrd.editing.features import (
    SetOpening,
    SetCopper,
    ResizeCopper,
    SetVia,
    DeleteFeature,
)
from viewbrd.adapters import default_registry
from viewbrd.importers.board_json import board_to_dict
from viewbrd.native import NativeRenderer


def document():
    return DesignDocument(
        Board(
            "features",
            [
                Layer("top", "Top", "#ff0000"),
                Layer("i1", "Inner 1", "#00ff00"),
                Layer("i2", "Inner 2", "#ffff00"),
                Layer("bottom", "Bottom", "#0000ff"),
            ],
            [
                Entity(
                    "body",
                    "component",
                    "top",
                    x=10,
                    y=10,
                    width=3,
                    height=3,
                    refdes="U1",
                ),
                Entity(
                    "pin",
                    "pad",
                    "top",
                    x=11,
                    y=10,
                    width=1,
                    net="GND",
                    refdes="U1",
                    pin="1",
                ),
                Entity(
                    "copper",
                    "polygon",
                    "top",
                    net="GND",
                    points=[(0, 0), (10, 0), (10, 10), (0, 10)],
                    holes=[[(2, 2), (4, 2), (4, 4), (2, 4)]],
                ),
            ],
        )
    )


def test_round_opening_radius_not_diameter_and_no_copper_or_drill():
    original = document()
    editor = Editor(original)
    editor.execute(SetOpening("top", 3, 5, radius=0.5))
    board = editor.document.to_board()
    obj = next(o for o in board.objects if o.id in editor.document.shapes)
    assert obj.bounds() == pytest.approx((2.5, 4.5, 3.5, 5.5))
    assert obj.width == 1 and obj.drill == 0 and not obj.net and obj.layer == "MASK/TOP"
    assert next(l for l in board.layers if l.id == obj.layer).kind == "mask"
    assert not any(l.id == "MASK/TOP" for l in original.to_board().layers)
    editor.undo()
    assert editor.document.to_board() == original.to_board()
    editor.redo()
    assert editor.document.to_board() == board


def test_custom_opening_and_invalid_self_crossing_rejected_atomically():
    editor = Editor(document())
    editor.execute(
        SetOpening("bottom", 0, 0, shape="polygon", points=((0, 0), (2, 0), (1, 3)))
    )
    assert next(iter(editor.document.shapes.values())).layer == "MASK/BOTTOM"
    before = editor.document
    for points in ([(0, 0), (2, 2), (0, 2), (2, 0)], [[0, 0], [1]], [1, 2, 3], []):
        with pytest.raises(BoardError):
            editor.execute(SetOpening("top", 0, 0, shape="polygon", points=points))
        assert editor.document is before


@pytest.mark.parametrize("radius", [0, -1, True, float("nan"), float("inf"), 10001])
def test_invalid_aperture_radius(radius):
    with pytest.raises(BoardError):
        Editor(document()).execute(SetOpening("top", 0, 0, radius=radius))


def test_replace_mask_aperture_tracks_owner_transform_and_undo():
    board = document().base_board()
    board.layers.append(Layer("F.Mask", "Front mask", "#ffffff", "technical"))
    board.objects.append(
        Entity(
            "mask",
            "pad",
            "F.Mask",
            x=11,
            y=10,
            width=1,
            refdes="U1",
            pin="1",
            net="GND",
        )
    )
    editor = Editor(DesignDocument(board))
    editor.execute(SetPlacement("body", 20, 30, 90))
    editor.execute(SetOpening("top", 20, 31, radius=0.5, target_id="mask"))
    current = next(o for o in editor.document.to_board().objects if o.id == "mask")
    assert current.bounds() == pytest.approx((19.5, 30.5, 20.5, 31.5))
    assert current.refdes == "U1" and current.pin == "1" and current.net == "GND"
    editor.execute(SetPlacement("body", 10, 10, 0))
    current = next(o for o in editor.document.to_board().objects if o.id == "mask")
    assert current.bounds() == pytest.approx((10.5, 9.5, 11.5, 10.5))
    with pytest.raises(BoardError):
        editor.execute(SetOpening("top", 0, 0, target_id="pin"))


def test_copper_resize_preserves_and_scales_holes_undo_exact():
    original = document()
    editor = Editor(original)
    editor.execute(ResizeCopper("copper", 20, 5))
    obj = next(o for o in editor.document.to_board().objects if o.id == "copper")
    assert obj.bounds() == pytest.approx((-5, 2.5, 15, 7.5))
    assert obj.holes[0][0] == pytest.approx((-1, 3.5))
    assert obj.net == "GND" and len(obj.holes) == 1
    check_polygon(obj.points, obj.holes)
    editor.undo()
    assert editor.document.to_board() == original.to_board()
    with pytest.raises(BoardError, match="孔洞"):
        editor.execute(SetCopper("top", "GND", 5, 5, target_id="copper"))


def test_create_replace_delete_custom_copper_and_negative_refusal():
    editor = Editor(document())
    editor.execute(
        SetCopper("i1", "GND", 0, 0, shape="polygon", points=((0, 0), (3, 0), (2, 2)))
    )
    key = next(iter(editor.document.shapes))
    editor.execute(
        SetCopper("i1", "GND", 2, 2, shape="rect", width=4, height=2, target_id=key)
    )
    assert editor.document.shapes[key].bounds() == (0, 1, 4, 3)
    editor.execute(DeleteFeature(key))
    assert not editor.document.shapes
    editor.undo()
    assert key in editor.document.shapes
    bad = document()
    bad._base.import_report["negative_layers"] = ["top"]
    with pytest.raises(BoardError, match="负片"):
        Editor(bad).execute(ResizeCopper("copper", 2, 3))


@pytest.mark.parametrize(
    "kind,start,end,layers",
    [
        ("blind", "top", "i1", ["top", "i1"]),
        ("blind", "i2", "bottom", ["i2", "bottom"]),
        ("buried", "i1", "i2", ["i1", "i2"]),
        ("through", "top", "bottom", ["top", "i1", "i2", "bottom"]),
    ],
)
def test_physical_via_expands_only_real_layer_span(kind, start, end, layers):
    editor = Editor(document())
    editor.execute(SetVia(15, 15, 0.6, 0.3, start, end, "GND", kind))
    key = next(iter(editor.document.vias))
    instances = [
        o
        for o in editor.document.to_board().objects
        if o.properties.get("via_id") == key
    ]
    assert [o.layer for o in instances] == layers
    assert len({o.id for o in instances}) == len(layers)
    assert all(o.drill == 0.3 and o.properties["via_type"] == kind for o in instances)
    assert not any(l.kind == "mask" for l in editor.document.to_board().layers)
    renderer = NativeRenderer()
    try:
        board = editor.document.to_board()
        renderer.set_board(board)
        for layer in board.layers:
            renderer.set_layer(layer.id, False)
        for layer in board.layers:
            renderer.set_layer(layer.id, True)
            hits = renderer.pick_many(15.22, 15, 0.001)
            assert bool(hits) == (layer.id in layers)
            renderer.set_layer(layer.id, False)
        assert not renderer.pick_many(15, 15, 0.001)  # drill center is empty
    finally:
        renderer.close()


@pytest.mark.parametrize(
    "kind,start,end",
    [
        ("blind", "top", "bottom"),
        ("buried", "top", "i1"),
        ("buried", "i1", "bottom"),
        ("blind", "i1", "i2"),
        ("through", "top", "i1"),
        ("blind", "i1", "i1"),
        ("buried", "i2", "i1"),
        ("blind", "absent", "i1"),
    ],
)
def test_invalid_via_type_span_rejected(kind, start, end):
    with pytest.raises(BoardError):
        Editor(document()).execute(SetVia(0, 0, 0.6, 0.3, start, end, "GND", kind))


@pytest.mark.parametrize(
    "diameter,drill",
    [(0.3, 0.3), (0.2, 0.3), (0.6, 0), (0.6, -1), (True, 0.3), (0.6, float("nan"))],
)
def test_invalid_drill_and_annulus_rejected(diameter, drill):
    with pytest.raises(BoardError):
        Editor(document()).execute(SetVia(0, 0, diameter, drill, "top", "i1", "GND"))


def test_via_modify_delete_group_and_project_roundtrip(tmp_path):
    editor = Editor(document())
    editor.execute(SetOpening("top", 1, 2, radius=0.5))
    editor.execute(ResizeCopper("copper", 20, 5))
    editor.execute(SetVia(15, 15, 0.6, 0.3, "top", "i1", "GND"))
    key = next(iter(editor.document.vias))
    editor.execute(SetVia(16, 17, 0.8, 0.4, "i1", "i2", "GND", "buried", key))
    path = tmp_path / "功能.evpcb"
    registry = default_registry()
    registry.save("evan-project", editor.document, path)
    restored = registry.load(path)
    assert restored.to_board() == editor.document.to_board()
    assert restored.vias == editor.document.vias
    assert restored.overrides == editor.document.overrides
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["schema"] == "evan-layout-2"
    changes = tmp_path / "features.changes.json"
    registry.save("change-set", restored, changes)
    assert (
        json.loads(changes.read_text(encoding="utf-8"))["vias"][0]["via_type"]
        == "buried"
    )
    editor.execute(DeleteFeature(key))
    assert not editor.document.vias
    editor.undo()
    assert key in editor.document.vias


def test_old_v08_project_readable(tmp_path):
    doc = document()
    data = {
        "schema": "evan-layout-1",
        "units": "mm",
        "base": board_to_dict(doc.base_board()),
        "placements": [asdict(p) for p in doc.placements.values()],
        "routes": [],
    }
    path = tmp_path / "old.evpcb"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert default_registry().load(path).to_board() == doc.to_board()


def test_new_schema_corruption_and_future_version_rejected(tmp_path):
    editor = Editor(document())
    editor.execute(SetVia(0, 0, 0.6, 0.3, "top", "i1", "GND"))
    path = tmp_path / "bad.evpcb"
    registry = default_registry()
    registry.save("evan-project", editor.document, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["vias"][0]["end_layer"] = "bottom"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(BoardError):
        registry.load(path)
    data["schema"] = "evan-layout-999"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(BoardError):
        registry.load(path)


def test_reset_original_copper_and_undo_and_invalid_holes():
    editor = Editor(document())
    original = editor.document.to_board()
    editor.execute(ResizeCopper("copper", 8, 7))
    changed = editor.document.to_board()
    editor.execute(DeleteFeature("copper"))
    assert editor.document.to_board() == original
    editor.undo()
    assert editor.document.to_board() == changed
    with pytest.raises(BoardError):
        check_polygon([(0, 0), (1, 0), (1, 1)], [[(3, 3), (4, 3), (3, 4)]])


def test_feature_prepare_failure_and_no_op_do_not_touch_history():
    editor = Editor(document())

    def fail(doc):
        raise RuntimeError("native upload failed")

    with pytest.raises(RuntimeError):
        editor.execute(SetOpening("top", 1, 1), fail)
    assert not editor.dirty and not editor.document.shapes
    editor.execute(SetVia(1, 1, 0.6, 0.3, "top", "i1", "GND"))
    key = next(iter(editor.document.vias))
    revision = editor.document.revision
    assert (
        editor.execute(SetVia(1, 1, 0.6, 0.3, "top", "i1", "GND", target_id=key))
        is None
    )
    assert editor.document.revision == revision


def test_v2_missing_feature_records_are_not_silently_lost(tmp_path):
    path = tmp_path / "missing.evpcb"
    registry = default_registry()
    registry.save("evan-project", document(), path)
    data = json.loads(path.read_text(encoding="utf-8"))
    del data["vias"]
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(BoardError, match="缺少"):
        registry.load(path)


def test_same_id_feature_collisions_rejected(tmp_path):
    editor = Editor(document())
    editor.execute(SetOpening("top", 0, 0))
    key = next(iter(editor.document.shapes))
    from viewbrd.design.features import Via

    with pytest.raises(BoardError, match="冲突"):
        editor.document.with_changes(
            vias={key: Via(key, 1, 1, 0.6, 0.3, "top", "i1", "GND")}
        )
    path = tmp_path / "duplicate.evpcb"
    registry = default_registry()
    registry.save("evan-project", editor.document, path)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["shapes"].append(data["shapes"][0])
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(BoardError):
        registry.load(path)
