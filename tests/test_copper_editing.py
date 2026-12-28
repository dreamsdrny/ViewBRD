"""Copper boolean/contour editing with real voids, undo and project persistence."""

from copy import deepcopy

import pytest
from shapely.geometry import Polygon

from test_geometry_features import document
from viewbrd.adapters import default_registry
from viewbrd.domain.errors import BoardError
from viewbrd.editing import Editor
from viewbrd.editing.features import BooleanCopper, SetCopperContour, ResizeCopper


def copper(editor):
    return next(o for o in editor.document.to_board().objects if o.id == "copper")


def test_cover_union_fills_selected_hole_without_losing_other_geometry():
    editor = Editor(document())
    initial = editor.document.to_board()
    editor.execute(BooleanCopper("copper", ((2, 2), (4, 2), (4, 4), (2, 4))))
    assert Polygon(copper(editor).points, copper(editor).holes).area == pytest.approx(100)
    assert not copper(editor).holes and copper(editor).net == "GND"
    editor.undo()
    assert editor.document.to_board() == initial
    editor.redo()
    assert not copper(editor).holes


def test_subtract_creates_new_void_and_preserves_original_hole():
    editor = Editor(document())
    editor.execute(BooleanCopper("copper", ((6, 6), (8, 6), (8, 8), (6, 8)), operation="difference"))
    obj = copper(editor)
    assert len(obj.holes) == 2
    assert Polygon(obj.points, obj.holes).area == pytest.approx(92)


def test_intersection_clips_to_target_with_holes_preserved():
    editor = Editor(document())
    editor.execute(BooleanCopper("copper", ((0, 0), (5, 0), (5, 10), (0, 10)), operation="intersection"))
    obj = copper(editor)
    assert obj.bounds() == (0, 0, 5, 10)
    assert len(obj.holes) == 1


@pytest.mark.parametrize("points,operation", [
    (((20, 20), (21, 20), (21, 21), (20, 21)), "union"),
    (((-1, -1), (11, -1), (11, 11), (-1, 11)), "difference"),
    (((5, -1), (6, -1), (6, 11), (5, 11)), "difference"),
    (((0, 0), (2, 2), (0, 2), (2, 0)), "union"),
])
def test_disconnected_empty_self_intersecting_results_rejected_atomically(points, operation):
    editor = Editor(document())
    before = editor.document
    with pytest.raises(BoardError):
        editor.execute(BooleanCopper("copper", points, operation=operation))
    assert editor.document is before and not editor.dirty


def test_contour_holes_roundtrip_and_later_resize_uses_latest_override(tmp_path):
    editor = Editor(document())
    editor.execute(SetCopperContour("copper", ((0, 0), (12, 0), (12, 12), (0, 12)),
                                    (((2, 2), (3, 2), (3, 3), (2, 3)),)))
    editor.execute(ResizeCopper("copper", 24, 24))
    obj = copper(editor)
    assert obj.bounds() == (-6, -6, 18, 18)
    assert obj.holes[0][0] == (-2, -2)
    path = tmp_path / "copper.evpcb"
    registry = default_registry()
    registry.save("evan-project", editor.document, path)
    assert registry.load(path).to_board() == editor.document.to_board()


def test_same_geometry_boolean_is_noop():
    editor = Editor(document())
    before = editor.document
    editor.execute(BooleanCopper("copper", ((6, 6), (7, 6), (7, 7), (6, 7))))
    assert editor.document is before and not editor.dirty


def test_no_cross_layer_or_negative_plane_edit():
    doc = document()
    doc._base.import_report["negative_layers"] = ["top"]
    with pytest.raises(BoardError, match="负片"):
        Editor(doc).execute(BooleanCopper("copper", ((1, 1), (2, 1), (2, 2), (1, 2))))
    with pytest.raises(BoardError):
        Editor(document()).execute(SetCopperContour("body", ((0, 0), (2, 0), (1, 1))))


def test_full_contour_rejects_holes_outside_without_mutating_import():
    doc = document()
    original = deepcopy(doc.to_board())
    with pytest.raises(BoardError):
        Editor(doc).execute(SetCopperContour("copper", ((0, 0), (2, 0), (2, 2), (0, 2)),
                                            (((4, 4), (5, 4), (5, 5), (4, 5)),)))
    assert doc.to_board() == original
