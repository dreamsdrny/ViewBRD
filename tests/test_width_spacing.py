import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import math
import time

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from viewbrd.app import MainWindow
from viewbrd.demo import demo_board
from viewbrd.domain.errors import BoardError, ImportCancelled
from viewbrd.domain.model import Board, Entity, Layer
from viewbrd.native import NativeRenderer
from viewbrd.services.width_spacing import (
    find_width_matches,
    spacing_pairs,
    track_length_mm,
    width_table,
)


def make_board(objects, **kwargs):
    layers = [
        Layer("top", "TOP", "#ff0000"),
        Layer("bot", "BOT", "#0000ff"),
        Layer("silk", "SILK", "#cccccc", "technical"),
    ]
    return Board("test", layers, objects, **kwargs)


def track(name, points, width, layer="top", net=""):
    return Entity(name, "track", layer, points=points, width=width, net=net)


def parallel_board():
    return make_board(
        [
            track("a", [(0, 0), (10, 0)], 1.0, net="A"),
            track("b", [(0, 3), (10, 3)], 1.0, net="B"),
            track("c", [(0, 6.5), (10, 6.5)], 1.0, net="C"),
            track("x1", [(0, 20), (10, 20)], 1.0, net="X"),
            track("x2", [(0, 23), (10, 23)], 1.0, net="X"),
        ]
    )


def test_track_length():
    assert track_length_mm(track("t", [(0, 0), (3, 4), (3, 10)], 1.0)) == pytest.approx(11.0)


def test_width_table_groups_by_layer_and_width():
    objects = [
        track("t1", [(0, 0), (10, 0)], 0.1397, net="A"),
        track("t2", [(0, 0), (5, 0)], 0.1397, net="B"),
        track("t3", [(0, 0), (2, 0)], 4.0),
        track("t4", [(0, 0), (3, 0)], 0.32, layer="bot"),
        Entity("p", "pad", "top", x=0, y=0, width=1, height=1),
    ]
    rows = width_table(make_board(objects))
    assert [(r.layer_id, r.width_mm, r.count, r.total_mm) for r in rows] == [
        ("top", 0.1397, 2, 15.0),
        ("top", 4.0, 1, 2.0),
        ("bot", 0.32, 1, 3.0),
    ]


def test_find_width_matches_layer_and_tolerance():
    objects = [
        track("t1", [(0, 0), (10, 0)], 0.1397),
        track("t2", [(0, 0), (10, 0)], 0.14),
        track("t3", [(0, 0), (10, 0)], 0.15),
        track("t4", [(0, 0), (10, 0)], 0.1397, layer="bot"),
    ]
    board = make_board(objects)
    assert find_width_matches(board, "top", 0.1397, 0.001) == [0, 1]
    assert find_width_matches(board, "", 0.1397, 0.0001) == [0, 3]
    with pytest.raises(BoardError):
        find_width_matches(board, "nope", 0.1, 0.01)
    with pytest.raises(BoardError):
        find_width_matches(board, "top", -1, 0.01)


def test_spacing_match_mode_and_witness_points():
    report = spacing_pairs(parallel_board(), "top", target_mm=2.0, tolerance_mm=0.01)
    assert [(h.first_index, h.second_index) for h in report.hits] == [(0, 1)]
    hit = report.hits[0]
    assert hit.distance_mm == pytest.approx(2.0)
    assert math.dist(hit.first_point, hit.second_point) == pytest.approx(2.0)
    assert hit.first_net == "A" and hit.second_net == "B"


def test_spacing_max_mode_sorted_by_distance():
    report = spacing_pairs(parallel_board(), "top", target_mm=2.6, mode="max")
    assert [(h.first_index, h.second_index) for h in report.hits] == [(0, 1), (1, 2)]


def test_spacing_net_pair_filter_and_same_net():
    board = parallel_board()
    report = spacing_pairs(board, "top", target_mm=10.0, mode="max", net_a="A", net_b="B")
    assert [(h.first_index, h.second_index) for h in report.hits] == [(0, 1)]
    same = spacing_pairs(board, "top", target_mm=10.0, mode="max", net_a="X", net_b="X")
    assert [(h.first_index, h.second_index) for h in same.hits] == [(3, 4)]


def test_negative_layer_refused():
    board = Board(
        "t",
        [Layer("top", "TOP", "#f00")],
        [track("a", [(0, 0), (10, 0)], 1.0)],
        import_report={"negative_layers": ["top"]},
    )
    with pytest.raises(BoardError):
        spacing_pairs(board, "top", target_mm=1.0)
    with pytest.raises(BoardError):
        spacing_pairs(board, "", target_mm=1.0)


def test_cancelled_raises_import_cancelled():
    with pytest.raises(ImportCancelled):
        spacing_pairs(parallel_board(), "top", target_mm=2.0, cancelled=lambda: True)


def test_non_copper_layer_and_invalid_kinds_refused():
    board = parallel_board()
    with pytest.raises(BoardError):
        spacing_pairs(board, "silk", target_mm=1.0)
    with pytest.raises(BoardError):
        spacing_pairs(board, "top", target_mm=1.0, kinds=("text",))
    with pytest.raises(BoardError):
        spacing_pairs(board, "top", target_mm=1.0, kinds=())


def test_spacing_includes_pads_and_respects_limit():
    objects = [
        Entity("p1", "pad", "top", x=0, y=0, width=2, height=2, net="A"),
        Entity("p2", "pad", "top", x=5, y=0, width=2, height=2, net="B"),
        Entity("p3", "pad", "top", x=10, y=0, width=2, height=2, net="C"),
    ]
    board = make_board(objects)
    report = spacing_pairs(board, "top", target_mm=3.0, kinds=("pad",))
    assert len(report.hits) == 2
    limited = spacing_pairs(board, "top", target_mm=3.0, kinds=("pad",), limit=1)
    assert len(limited.hits) == 1
    assert any("仅返回" in note for note in limited.notes)


def test_zero_width_track_uses_centerline_and_notes_it():
    board = make_board(
        [
            track("a", [(0, 0), (10, 0)], 0.0, net="A"),
            track("b", [(0, 3), (10, 3)], 0.0, net="B"),
        ]
    )
    report = spacing_pairs(board, "top", target_mm=3.0, tolerance_mm=0.01)
    assert report.hits[0].distance_mm == pytest.approx(3.0)
    assert any("零宽" in note for note in report.notes)


def test_empty_scope_returns_report_without_objects():
    report = spacing_pairs(make_board([]), "top", target_mm=1.0)
    assert report.hits == [] and report.scanned == 0


# ---------- UI integration ----------


@pytest.fixture
def window(tmp_path):
    app = QApplication.instance() or QApplication([])
    win = MainWindow(
        NativeRenderer(),
        QSettings(str(tmp_path / "wq.ini"), QSettings.Format.IniFormat),
        restore_session=False,
    )
    win.set_board(demo_board())
    win.show()
    app.processEvents()
    yield win
    win.close()
    app.processEvents()


def wait_worker(dialog, timeout=15.0):
    app = QApplication.instance()
    end = time.monotonic() + timeout
    while dialog.worker is not None and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    return dialog.worker is None


def test_width_query_requires_a_board(tmp_path):
    QApplication.instance() or QApplication([])
    win = MainWindow(
        NativeRenderer(),
        QSettings(str(tmp_path / "wq-empty.ini"), QSettings.Format.IniFormat),
        restore_session=False,
    )
    win.open_width_query()
    assert win.width_query_window is None


def test_width_query_dialog_flow(window):
    window.open_width_query()
    dialog = window.width_query_window
    assert dialog is not None and dialog.isVisible()
    assert dialog.width_layer.count() == 5  # 全部铜层 + 4 个铜层
    dialog.width_layer.setCurrentIndex(1)  # TOP
    assert dialog.width_table.rowCount() == 1  # TOP 只有 0.18 一档
    dialog.width_value.setValue(0.18)
    dialog.run_width_query()
    assert dialog.width_results.rowCount() == 48
    assert window.canvas.query_indices  # 查询时自动高亮
    dialog.locate_width_row(0, 0)
    assert window.canvas.selection >= 0
    dialog.clear_query_overlays()
    assert window.canvas.query_indices == []
    window.clear_highlight()
    assert window.canvas.query_pair is None


def test_width_query_dialog_switches_units(window):
    window.open_width_query()
    dialog = window.width_query_window
    dialog.width_value.setValue(0.1397)
    dialog.unit.setCurrentText("mil")
    assert dialog.width_value.value() == pytest.approx(5.5, abs=0.01)
    assert dialog._to_mm(dialog.width_value.value()) == pytest.approx(0.1397, abs=1e-6)


def test_spacing_query_dialog_flow(window):
    window.open_width_query()
    dialog = window.width_query_window
    dialog.tabs.setCurrentIndex(1)
    dialog.spacing_layer.setCurrentIndex(1)  # TOP
    dialog.spacing_value.setValue(5.0)
    dialog.spacing_tolerance.setValue(0.5)
    dialog.run_spacing_query()
    assert dialog.worker is not None
    assert wait_worker(dialog)
    assert dialog.spacing_count.text() != "设置目标间距后查询"
    assert dialog._board is window.board
    if dialog._spacing_hits:
        dialog.locate_hit(dialog._spacing_hits[0])
        assert window.canvas.query_pair is not None
        window.canvas.update()
        QApplication.instance().processEvents()
    dialog.clear_query_overlays()
    assert window.canvas.query_pair is None


def test_board_switch_clears_dialog_state(window):
    window.open_width_query()
    dialog = window.width_query_window
    dialog.width_value.setValue(0.18)
    dialog.run_width_query()
    assert dialog._width_matches
    window.set_board(demo_board())
    assert dialog._width_matches == []
    assert dialog.width_results.rowCount() == 0
    assert window.canvas.query_indices == []
