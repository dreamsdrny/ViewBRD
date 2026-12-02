import math

import pytest

from viewbrd.domain.errors import BoardError
from viewbrd.domain.model import Board, Entity, Layer
from viewbrd.services.measurement import MeasurementEngine, occupied_geometry


def make_board(objects):
    return Board(
        "test",
        [Layer("top", "TOP", "#ff0000"), Layer("bottom", "BOTTOM", "#0000ff")],
        objects,
    )


def pad(name, x=0, y=0, width=2, height=2, **kwargs):
    return Entity(name, "pad", "top", x=x, y=y, width=width, height=height, **kwargs)


def measure(a, b):
    return MeasurementEngine(make_board([a, b])).measure(0, 1)


def test_rect_gap_and_witness_points():
    result = measure(pad("a"), pad("b", x=5))
    assert result.distance_mm == pytest.approx(3)
    assert math.dist(result.first_point, result.second_point) == pytest.approx(3)
    assert result.first_point[0] == 1 and result.second_point[0] == 4


@pytest.mark.parametrize("x", [0, 1, 2])
def test_overlap_touching_containment_return_zero(x):
    result = measure(pad("a", width=6, height=6), pad("b", x=x))
    assert result.distance_mm == 0 and result.first_point == result.second_point
    assert any("重叠" in note for note in result.notes)


def test_track_width_is_not_centerline_distance():
    a = Entity("a", "track", "top", points=[(0, 0), (10, 0)], width=1)
    b = Entity("b", "track", "top", points=[(0, 3), (10, 3)], width=1)
    assert measure(a, b).distance_mm == pytest.approx(2)


def test_crossed_tracks_and_zero_width_line():
    a = Entity("a", "track", "top", points=[(-2, 0), (2, 0)], width=0.2)
    b = Entity("b", "track", "top", points=[(0, -2), (0, 2)], width=0.2)
    assert measure(a, b).distance_mm == 0
    b.points = [(-2, 1), (2, 1)]
    b.width = 0
    assert measure(a, b).distance_mm == pytest.approx(0.9)


def test_drill_void_is_not_solid_pad():
    annulus = pad("a", width=10, height=10, shape="circle", drill=6)
    inside = pad("b", width=2, height=2, shape="circle")
    result = measure(annulus, inside)
    assert result.distance_mm == pytest.approx(2, abs=0.005)


def test_copper_hole_and_island_are_separate():
    copper = Entity(
        "a",
        "polygon",
        "top",
        points=[(-5, -5), (5, -5), (5, 5), (-5, 5)],
        holes=[[(-2, -2), (2, -2), (2, 2), (-2, 2)]],
    )
    result = measure(copper, pad("b"))
    assert result.distance_mm == pytest.approx(1)


def test_outline_uses_selected_centerline_not_visible_pen():
    edge = Entity("edge", "outline", "top", points=[(0, -10), (0, 10)], width=3)
    result = measure(pad("pad", x=3), edge)
    assert result.distance_mm == pytest.approx(2)
    assert any("选中路径" in n for n in result.notes)


def test_rotated_rect_and_oval_approximation():
    a = pad("a", width=4, height=2, rotation=90)
    assert measure(a, pad("b", x=5)).distance_mm == pytest.approx(3)
    oval = pad("oval", width=4, height=2, shape="oval")
    assert measure(oval, pad("b", x=5)).distance_mm == pytest.approx(2, abs=0.005)


def test_invalid_self_intersecting_polygon_rejected():
    bow = Entity("a", "polygon", "top", points=[(0, 0), (2, 2), (0, 2), (2, 0)])
    with pytest.raises(BoardError, match="拒绝自动修补"):
        measure(bow, pad("b"))


@pytest.mark.parametrize("kind", ["component", "text", "silk"])
def test_non_copper_approximate_objects_rejected(kind):
    with pytest.raises(BoardError, match="只支持"):
        measure(Entity("a", kind, "top", width=2), pad("b"))


def test_negative_plane_rejected_and_different_layer_warned():
    a, b = pad("a"), pad("b", x=5)
    b.layer = "bottom"
    board = make_board([a, b])
    board.import_report = {"negative_layers": ["bottom"]}
    with pytest.raises(BoardError, match="负片"):
        MeasurementEngine(board).measure(0, 1)
    board.import_report = {}
    assert any("XY 投影" in n for n in MeasurementEngine(board).measure(0, 1).notes)


def test_mask_aperture_not_reported_as_copper():
    board = make_board([pad("a"), pad("b", x=5)])
    board.layers[0].kind = "mask"
    assert any("不是铜" in n for n in MeasurementEngine(board).measure(0, 1).notes)


def test_indices_cache_symmetry_and_units_independent():
    engine = MeasurementEngine(make_board([pad("a"), pad("b", x=5)]))
    a, b = engine.measure(0, 1), engine.measure(1, 0)
    assert a.distance_mm == b.distance_mm and len(engine.cache) == 2
    with pytest.raises(BoardError):
        engine.measure(0, 0)
    with pytest.raises(BoardError):
        engine.measure(-1, 1)


def test_known_missing_slot_geometry_refuses_measurement():
    obj = pad("slot", properties={"measurement_blocked": "槽孔未显示"})
    with pytest.raises(BoardError, match="槽孔"):
        measure(obj, pad("other", x=5))


def test_empty_geometry_or_hole_outside_rejected():
    obj = pad("a", drill=10)
    with pytest.raises(BoardError):
        occupied_geometry(obj)
    obj = pad("a", holes=[[(20, 20), (22, 20), (22, 22), (20, 22)]])
    with pytest.raises(BoardError):
        occupied_geometry(obj)
