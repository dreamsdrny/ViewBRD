import ctypes as ct

import pytest

from viewbrd.model import Board, Entity, Layer
from viewbrd.native import NativeRenderer


@pytest.fixture
def renderer():
    r = NativeRenderer()
    yield r
    r.close()


def board(objects):
    return Board(
        "test",
        [Layer("top", "TOP", "#ff0000"), Layer("bottom", "BOTTOM", "#0000ff")],
        objects,
    )


def test_layer_switch_and_pick(renderer):
    renderer.set_board(board([Entity("1", "pad", "top", width=4, height=4)]))
    pixels = renderer.render(100, 100, 10, 0, 0, grid=False)
    assert pixels[50 * 100 + 50] == 0xFFFF0000
    assert renderer.pick(0, 0, 0.01) == 0
    renderer.set_layer("top", False)
    assert renderer.pick(0, 0, 0.01) == -1
    assert renderer.render(100, 100, 10, 0, 0, grid=False)[5050] == 0xFF101923


def test_holes_and_drills(renderer):
    obj = Entity(
        "1",
        "polygon",
        "top",
        points=[(-4, -4), (4, -4), (4, 4), (-4, 4)],
        holes=[[(-2, -2), (2, -2), (2, 2), (-2, 2)]],
    )
    renderer.set_board(board([obj]))
    pixels = renderer.render(100, 100, 10, 0, 0, grid=False)
    assert pixels[5050] == 0xFF101923
    assert pixels[5080] != 0xFF101923
    assert renderer.pick(0, 0, 0.01) == -1
    assert renderer.pick(3, 0, 0.01) == 0
    renderer.set_board(
        board([Entity("2", "via", "top", width=4, drill=2, shape="circle")])
    )
    assert renderer.render(100, 100, 10, 0, 0, grid=False)[5050] == 0xFF101923
    assert renderer.pick(0, 0, 0.01) == -1
    assert renderer.pick(1.5, 0, 0.01) == 0


def test_pick_priority_and_component_interior(renderer):
    component = Entity("1", "component", "top", width=10, height=10)
    track = Entity("2", "track", "top", points=[(-4, 0), (4, 0)], width=0.3)
    pad = Entity("3", "pad", "top", width=1, height=1)
    renderer.set_board(board([component, track, pad]))
    assert renderer.pick(0, 0, 0.01) == 2
    assert renderer.pick(2, 0, 0.01) == 1
    assert renderer.pick(2, 2, 0.01) == 0


def test_highlight_and_selection(renderer):
    renderer.set_board(board([Entity("1", "pad", "top", net="GND", width=4, height=4)]))
    assert (
        renderer.render(100, 100, 10, 0, 0, net="GND", grid=False)[5050] == 0xFFFFDB70
    )
    assert (
        renderer.render(100, 100, 10, 0, 0, selected=0, grid=False)[5050] == 0xFFECF9FF
    )


def test_native_rejects_invalid_ring(renderer):
    xy = (ct.c_double * 6)(0, 0, 1, 0, 0, 1)
    rings = (ct.c_int * 2)(0, 99)
    assert (
        renderer.lib.vb_add(
            renderer.handle, 0, 0, 0, 0, 0, 0xFF000000, 0, 1, 1, xy, 3, rings, 1
        )
        == 0
    )


def test_empty_and_resize(renderer):
    assert renderer.render(10, 10, 1, 0, 0, grid=False)[0] == 0xFF101923
    assert len(renderer.render(20, 10, 1, 0, 0)) == 200


def test_extreme_zoom_offscreen_coordinates(renderer):
    renderer.set_board(
        board(
            [
                Entity(
                    "1",
                    "polygon",
                    "top",
                    points=[(-1e6, -1e6), (1e6, -1e6), (1e6, 1e6), (-1e6, 1e6)],
                ),
                Entity("2", "track", "top", points=[(-1e6, 0), (1e6, 0)], width=0.001),
            ]
        )
    )
    pixels = renderer.render(100, 100, 5000, 0, 0, grid=False)
    assert pixels[5050] == 0xFFFF0000
    assert pixels[1050] != 0xFF101923
    assert renderer.pick(float("nan"), 0, 0.1) == -1


def test_active_layer_and_pour_modes(renderer):
    renderer.set_board(
        board(
            [
                Entity(
                    "pour",
                    "polygon",
                    "top",
                    points=[(-4, -4), (4, -4), (4, 4), (-4, 4)],
                ),
                Entity("pad", "pad", "bottom", width=2, height=2),
            ]
        )
    )
    assert renderer.pick(0, 0, 0.01) == 1
    renderer.set_style(active_layer="top")
    assert renderer.pick(0, 0, 0.01) == 0
    renderer.set_style(pour_mode=2)
    assert renderer.pick(0, 0, 0.01) == 1
    assert renderer.render(100, 100, 10, 0, 0, grid=False)[5080] == 0xFF101923
    renderer.set_style(pour_mode=1)
    assert renderer.render(100, 100, 10, 0, 0, grid=False)[5070] == 0xFF101923


def test_active_edge_fill_multiple_holes_and_clip(renderer):
    holes = [[(x - 1, -1), (x + 1, -1), (x + 1, 1), (x - 1, 1)] for x in (-4, 0, 4)]
    renderer.set_board(
        board(
            [
                Entity(
                    "1",
                    "polygon",
                    "top",
                    points=[(-10, -10), (10, -10), (10, 10), (-10, 10)],
                    holes=holes,
                )
            ]
        )
    )
    pixels = renderer.render(100, 100, 10, 0, 0, grid=False)
    for x in (10, 50, 90):
        assert pixels[50 * 100 + x] == 0xFF101923
    assert pixels[5025] != 0xFF101923


def test_indexed_pick_matches_linear_expectations(renderer):
    objects = [
        Entity(
            str(i), "pad", "top", x=(i % 100) * 2, y=(i // 100) * 2, width=1, height=1
        )
        for i in range(2000)
    ]
    renderer.set_board(board(objects))
    for i in (0, 19, 101, 543, 1999):
        assert renderer.pick(objects[i].x, objects[i].y, 0.01) == i
    assert renderer.pick(201, 201, 0.1) == -1


def test_recolor_and_long_diagonal(renderer):
    renderer.set_board(
        board(
            [
                Entity(
                    "1",
                    "track",
                    "top",
                    points=[(-10000, -10000), (10000, 10000)],
                    width=0.1,
                )
            ]
        )
    )
    renderer.recolor("top", "#00ff00")
    pixels = renderer.render(100, 100, 100, 0, 0, grid=False)
    assert pixels[49 * 100 + 50] == 0xFF00FF00
    assert pixels[10 * 100 + 10] == 0xFF101923


def test_per_layer_opacity_composes_pours_and_controls_picking(renderer):
    renderer.set_board(
        board(
            [
                Entity(
                    "pour",
                    "polygon",
                    "top",
                    points=[(-4, -4), (4, -4), (4, 4), (-4, 4)],
                ),
                Entity("pad", "pad", "bottom", x=8, width=2, height=2),
            ]
        )
    )
    renderer.set_style(opacity=1)
    renderer.set_layer_opacity("top", 0.5)
    pixels = renderer.render(200, 100, 10, 0, 0, grid=False)
    assert pixels[10100] == 0xFF870D12
    assert pixels[10180] == 0xFF0000FF
    assert renderer.pick(0, 0, 0.01) == 0
    renderer.set_layer_opacity("top", 0)
    assert renderer.render(200, 100, 10, 0, 0, grid=False)[10100] == 0xFF101923
    assert renderer.pick(0, 0, 0.01) == -1
    with pytest.raises(ValueError):
        renderer.set_layer_opacity("top", float("nan"))
    renderer.set_style(active_layer="top", pour_mode=2, opacity=0.8)
    renderer.set_board(board([Entity("new", "pad", "top", width=2)]))
    assert renderer.layer_opacity["top"] == 1
    assert renderer.active_layer == "" and renderer.pour_mode == 0
    assert renderer.pour_opacity == 0.25
    assert renderer.render(100, 100, 10, 0, 0, grid=False)[5050] == 0xFFFF0000


def test_component_selection_highlights_its_pads(renderer):
    renderer.set_board(
        board(
            [
                Entity("c", "component", "top", width=8, height=8, refdes="U1"),
                Entity("p", "pad", "top", x=2, width=1, height=1, refdes="U1", pin="1"),
                Entity(
                    "other", "pad", "top", x=-2, width=1, height=1, refdes="U2", pin="1"
                ),
            ]
        )
    )
    pixels = renderer.render(100, 100, 10, 0, 0, selected=0, grid=False)
    assert pixels[5070] == 0xFFECF9FF
    assert pixels[5030] == 0xFFFF0000
    pixels = renderer.render(100, 100, 10, 0, 0, selected=1, grid=False)
    assert pixels[5070] == 0xFFECF9FF
    assert pixels[5030] == 0xFFFF0000
    pixels = renderer.render(100, 100, 10, 0, 0, selected=-1, grid=False)
    assert pixels[5070] == 0xFFFF0000


def test_per_layer_type_masks_affect_pixels_and_picking(renderer):
    from viewbrd.services.display import ALL_TYPES, TYPE_BITS

    renderer.set_board(
        board(
            [
                Entity("pad", "pad", "top", width=2),
                Entity("via", "via", "top", x=3, width=2, shape="circle"),
                Entity("other", "pad", "bottom", x=-3, width=2),
            ]
        )
    )
    renderer.set_layer_kinds("top", ALL_TYPES & ~TYPE_BITS["pad"])
    pixels = renderer.render(100, 100, 10, 0, 0, grid=False)
    assert pixels[5050] == 0xFF101923
    assert pixels[5080] == 0xFFFF0000
    assert pixels[5020] == 0xFF0000FF
    assert renderer.pick(0, 0, 0.01) == -1
    assert renderer.pick(3, 0, 0.01) == 1


def test_pick_type_filter_can_select_component_under_copper(renderer):
    renderer.set_board(
        board(
            [
                Entity("c", "component", "top", width=10, height=10),
                Entity("p", "pad", "top", width=2, height=2),
            ]
        )
    )
    assert renderer.pick(0, 0, 0.01) == 1
    renderer.set_pick_filter(2)
    assert renderer.pick(0, 0, 0.01) == 0
    renderer.set_pick_filter(8)
    assert renderer.pick(0, 0, 0.01) == -1
    renderer.set_pick_filter(31)
    assert renderer.pick(0, 0, 0.01) == 1
