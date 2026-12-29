import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from viewbrd.app import MainWindow
from viewbrd.demo import demo_board
from viewbrd.domain.model import Entity
from viewbrd.native import NativeRenderer
from viewbrd.services.labels import (
    collect_net_labels,
    collect_pad_annotations,
    collect_pin_labels,
    declutter,
    pad_font_px,
)


def pad(name, x=0, y=0, width=1.0, height=1.0, layer="top", pin="1", net=""):
    return Entity(
        name, "pad", layer, x=x, y=y, width=width, height=height, pin=pin, net=net
    )


def track(name, points, width=0.2, layer="top", net="A"):
    return Entity(name, "track", layer, points=points, width=width, net=net)


VIEW = (0, 0, 100, 100)


def test_pin_labels_filter_size_viewport_and_dedupe():
    objects = [
        pad("p1", x=10, y=10, pin="1"),
        pad("small", x=20, y=10, width=0.2, height=0.2, pin="2"),  # below min size
        pad("outside", x=200, y=10, pin="3"),
        pad("nopin", x=30, y=10, pin=""),
        pad("dup-top", x=10, y=10, pin="1", layer="top"),
        pad("same-pin-other-layer", x=10, y=10, pin="1", layer="bottom"),
        pad("same-pin-other-pos", x=40, y=10, pin="1"),
    ]
    labels = collect_pin_labels(objects, VIEW, min_feature_mm=0.5)
    assert [label.text for label in labels] == ["1", "1", "1"]
    positions = {(label.x, label.y, label.source.layer) for label in labels}
    assert (10, 10, "top") in positions and (40, 10, "top") in positions
    assert all(label.source.kind == "pad" for label in labels)


def test_pin_labels_cap():
    objects = [pad(f"p{i}", x=i, y=0, pin=str(i % 10)) for i in range(50)]
    labels = collect_pin_labels(objects, VIEW, min_feature_mm=0.5, cap=10)
    assert len(labels) == 10


def test_net_labels_on_track_midpoint():
    labels = collect_net_labels([track("t", [(0, 0), (10, 0)])], "A", VIEW)
    assert len(labels) == 1
    assert labels[0].text == "A"
    assert labels[0].x == pytest.approx(5)
    assert labels[0].y == pytest.approx(0)


def test_net_labels_midpoint_of_bent_polyline():
    labels = collect_net_labels(
        [track("t", [(0, 0), (10, 0), (10, 10)])], "A", VIEW
    )
    # Total length 20; halfway point is the corner (10, 0).
    assert (labels[0].x, labels[0].y) == pytest.approx((10, 0))


def test_net_labels_fall_back_to_pad():
    objects = [track("t", [(200, 0), (210, 0)]), pad("p", x=5, y=5, net="A", pin="1")]
    labels = collect_net_labels(objects, "A", VIEW)
    assert len(labels) == 1
    assert (labels[0].x, labels[0].y) == (5, 5)


def test_net_labels_skip_other_nets_and_empty():
    objects = [
        track("other", [(0, 0), (10, 0)], net="B"),
        Entity("s", "silk", "top", points=[(0, 0), (1, 0)], net="A"),
    ]
    assert collect_net_labels(objects, "A", VIEW) == []
    assert collect_net_labels(objects, "", VIEW) == []


def test_net_labels_cap():
    objects = [track(f"t{i}", [(i, 0), (i + 1, 0)], net="A") for i in range(30)]
    labels = collect_net_labels(objects, "A", VIEW, cap=5)
    assert len(labels) == 5


# ---------- UI integration ----------


@pytest.fixture
def window(tmp_path):
    app = QApplication.instance() or QApplication([])
    win = MainWindow(
        NativeRenderer(),
        QSettings(str(tmp_path / "labels.ini"), QSettings.Format.IniFormat),
        restore_session=False,
    )
    win.set_board(demo_board())
    win.show()
    app.processEvents()
    yield win
    win.close()
    app.processEvents()


def test_annotation_toggles_paint_without_crash(window):
    canvas = window.canvas
    assert canvas.show_pin_labels and canvas.show_net_labels
    canvas.grab()  # forces a full paint with labels enabled
    window.pin_label_action.setChecked(False)
    window.set_pin_labels(False)
    window.net_label_action.setChecked(False)
    window.set_net_labels(False)
    assert not canvas.show_pin_labels and not canvas.show_net_labels
    canvas.grab()
    window.set_pin_labels(True)
    window.set_net_labels(True)
    assert canvas.show_pin_labels and canvas.show_net_labels


def test_selected_track_paints_net_labels(window):
    canvas = window.canvas
    index = next(
        i for i, obj in enumerate(window.board.objects)
        if obj.kind == "track" and obj.net
    )
    canvas.selection = index
    canvas.net = window.board.objects[index].net
    canvas.update()
    canvas.grab()  # paint with pin + net labels over a highlighted net


def test_annotation_toggles_persist(tmp_path):
    QApplication.instance() or QApplication([])
    path = str(tmp_path / "persist.ini")
    win = MainWindow(
        NativeRenderer(),
        QSettings(path, QSettings.Format.IniFormat),
        restore_session=False,
    )
    win.set_pin_labels(False)
    win.set_net_labels(False)
    win.settings.sync()
    win.close()
    win2 = MainWindow(
        NativeRenderer(),
        QSettings(path, QSettings.Format.IniFormat),
        restore_session=False,
    )
    assert not win2.pin_label_action.isChecked()
    assert not win2.net_label_action.isChecked()
    assert not win2.canvas.show_pin_labels
    assert not win2.canvas.show_net_labels
    win2.close()


# ---------- adaptive pad annotations (pin + net) ----------


def test_pad_font_px_adaptive_and_clamped():
    assert pad_font_px(2.0, 10.0, ratio=0.6) == 12
    assert pad_font_px(0.1, 10.0, ratio=0.6) == 7  # floors at readable minimum
    assert pad_font_px(100.0, 10.0, ratio=0.6) == 24  # caps at maximum
    assert pad_font_px(0.0, 10.0) == 7
    assert pad_font_px(1.0, 0.0) == 7


def test_collect_pad_annotations_carries_pin_and_net_without_highlight():
    objects = [
        pad("p1", x=10, y=10, width=2, height=2, pin="1", net="GND"),
        pad("small", x=20, y=10, width=0.2, height=0.2, pin="2", net="A"),
        pad("outside", x=200, y=10, pin="3", net="B"),
        pad("empty", x=30, y=10, width=2, height=2, pin="", net=""),
    ]
    annotations = collect_pad_annotations(objects, VIEW, scale=10.0, min_px=9.0)
    assert len(annotations) == 1
    ann = annotations[0]
    assert ann.pin == "1" and ann.net == "GND"
    assert ann.pin_font_px >= ann.net_font_px >= 7
    assert ann.source is objects[0]


def test_collect_pad_annotations_largest_first_and_cap():
    objects = [
        pad(f"p{i}", x=i * 3, y=0, width=1 + i, height=1 + i, pin=str(i), net="N")
        for i in range(6)
    ]
    annotations = collect_pad_annotations(objects, VIEW, scale=10.0, min_px=1.0)
    areas = [a.priority for a in annotations]
    assert areas == sorted(areas, reverse=True)
    capped = collect_pad_annotations(objects, VIEW, scale=10.0, min_px=1.0, cap=3)
    assert len(capped) == 3


def test_declutter_accepts_separated_drops_overlapping():
    rects = [
        (0, 0, 10, 10),
        (20, 0, 30, 10),  # separated -> accepted
        (5, 5, 15, 15),  # overlaps first -> dropped
        (40, 40, 50, 50),  # separated -> accepted
    ]
    assert declutter(rects, padding=0.0) == [0, 1, 3]


def test_declutter_padding_and_priority_order():
    rects = [(0, 0, 10, 10), (11, 0, 21, 10)]
    assert declutter(rects, padding=0.0) == [0, 1]  # touching edges, no gap
    assert declutter(rects, padding=2.0) == [0]  # padding inflates -> overlap
    # Priority order matters: first rect wins the shared space.
    assert declutter([(0, 0, 10, 10), (0, 0, 10, 10)], padding=0.0) == [0]


def test_pad_annotations_paint_pin_and_net(window):
    canvas = window.canvas
    assert canvas.show_pin_labels and canvas.show_net_labels
    # Zoom into a pad so annotations are large enough to draw.
    pad_index = next(
        i for i, obj in enumerate(window.board.objects) if obj.kind == "pad" and obj.pin
    )
    obj = window.board.objects[pad_index]
    canvas.cx, canvas.cy = obj.x, obj.y
    canvas.scale = 40.0
    canvas.selection = -1
    canvas.net = ""  # no highlighted net: net names must still come from pads
    canvas.update()
    canvas.grab()  # forces a full paint with adaptive pin + net chips
    annotations = collect_pad_annotations(
        window.board.objects, canvas._view_rect(), canvas.scale
    )
    assert any(a.net for a in annotations)


def test_dense_pad_annotations_declutter_smoke(tmp_path):
    from viewbrd.domain.model import Board, Layer

    app = QApplication.instance() or QApplication([])
    pads = [
        Entity(
            f"d{i}",
            "pad",
            "TOP",
            x=(i % 10) * 0.5,
            y=(i // 10) * 0.5,
            width=0.4,
            height=0.4,
            pin=str(i),
            net=f"N{i % 4}",
        )
        for i in range(100)
    ]
    board = Board("dense", [Layer("TOP", "Top", "#f47778")], pads)
    win = MainWindow(
        NativeRenderer(),
        QSettings(str(tmp_path / "dense.ini"), QSettings.Format.IniFormat),
        restore_session=False,
    )
    win.set_board(board)
    win.show()
    app.processEvents()
    canvas = win.canvas
    canvas.cx, canvas.cy = 2.0, 2.0
    canvas.scale = 30.0
    canvas.update()
    canvas.grab()  # dense grid: declutter must keep this readable, no crash
    rects = [(i, 0, i + 8, 10) for i in range(0, 40, 2)]
    assert len(declutter(rects, padding=1.0)) < len(rects)
    win.close()
    app.processEvents()
