import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import time

from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
import pytest

from viewbrd.app import MainWindow, configure_fonts
from viewbrd.domain.model import Board, Entity, Layer
from viewbrd.native import NativeRenderer


@pytest.fixture
def window(tmp_path):
    app = QApplication.instance() or QApplication([])
    configure_fonts(app)
    win = MainWindow(
        NativeRenderer(),
        QSettings(str(tmp_path / "v05.ini"), QSettings.Format.IniFormat),
    )
    board = Board(
        "test",
        [Layer("top", "TOP", "#ff0000")],
        [
            Entity("component", "component", "top", width=10, height=10, refdes="U1"),
            Entity("track", "track", "top", points=[(-2, 0), (2, 0)], width=0.3),
            Entity("a", "pad", "top", width=2, height=2, refdes="U1", pin="1"),
            Entity("b", "pad", "top", x=5, width=2, height=2, refdes="U1", pin="2"),
        ],
    )
    win.set_board(board)
    win.show()
    app.processEvents()
    win.canvas.fit()
    yield win
    win.close()
    app.processEvents()


def pump_until(predicate):
    end = time.monotonic() + 10
    while not predicate() and time.monotonic() < end:
        QApplication.instance().processEvents()
        time.sleep(0.01)
    assert predicate()


def test_overlap_tab_candidates_visible_and_ordered(window):
    canvas = window.canvas
    QTest.mouseClick(
        canvas, Qt.MouseButton.LeftButton, pos=canvas.screen((0, 0)).toPoint()
    )
    assert canvas.candidate_indices == [2, 1, 0]
    assert window.candidates.topLevelItemCount() == 3
    QTest.keyClick(canvas, Qt.Key.Key_Tab)
    assert canvas.selection == 1
    QTest.keyClick(canvas, Qt.Key.Key_Tab)
    assert canvas.selection == 0
    QTest.keyClick(canvas, Qt.Key.Key_Tab, Qt.KeyboardModifier.ShiftModifier)
    assert canvas.selection == 1
    window.layer_preset("none")
    assert not canvas.candidate_indices


def test_edge_mode_enter_pairs_background_result_and_overlay(window, tmp_path):
    window.set_edge_mode(True)
    canvas = window.canvas
    QTest.mouseClick(
        canvas, Qt.MouseButton.LeftButton, pos=canvas.screen((0, 0)).toPoint()
    )
    QTest.keyClick(canvas, Qt.Key.Key_Return)
    assert canvas.edge_first == 2
    QTest.mouseClick(
        canvas, Qt.MouseButton.LeftButton, pos=canvas.screen((5, 0)).toPoint()
    )
    QTest.keyClick(canvas, Qt.Key.Key_Return)
    pump_until(lambda: window.measure_worker is None and len(window.measurements) == 1)
    assert window.measurements[0].distance_mm == pytest.approx(3)
    assert canvas.edge_result is not None
    assert canvas.grab().save(str(tmp_path / "edge.png"))
    QTest.keyClick(canvas, Qt.Key.Key_Escape)
    assert canvas.edge_result is None


def test_unsupported_selection_displays_error_not_false_distance(window):
    window.start_edge_measurement(0, 3)
    pump_until(lambda: window.measure_worker is None)
    assert not window.measurements
    assert "拒绝" in window.properties.item(0, 1).text()


def test_bottom_view_uses_same_world_geometry(window):
    window.set_bottom_view(True)
    window.start_edge_measurement(2, 3)
    pump_until(lambda: window.measure_worker is None)
    assert window.measurements[0].distance_mm == 3


def test_mode_mutual_exclusion_and_text_spatial_index(window):
    window.set_point_mode(True)
    assert window.canvas.measure_mode
    window.set_edge_mode(True)
    assert window.canvas.edge_mode and not window.canvas.measure_mode
    window.set_point_mode(True)
    assert not window.canvas.edge_mode


def test_pick_many_filter_and_limit(window):
    renderer = window.canvas.renderer
    assert renderer.pick_many(0, 0, 0.01, limit=2) == [2, 1]
    renderer.set_pick_filter(2)
    assert renderer.pick_many(0, 0, 0.01) == [0]
    assert renderer.pick_many(float("nan"), 0, 0.1) == []


def test_unit_switch_does_not_duplicate_measurement_history(window):
    window.start_edge_measurement(2, 3)
    pump_until(lambda: window.measure_worker is None)
    window.units_combo.setCurrentText("mil")
    assert len(window.measurements) == 1
    assert "mil" in window.edge_summary.text()


def test_close_during_measurement_finishes_thread(window):
    window.start_edge_measurement(2, 3)
    window.close()
    pump_until(lambda: window.measure_worker is None)
    assert not window.canvas.renderer.handle


def test_current_layer_changes_clear_stale_candidates(window):
    window.canvas.pick_at((0, 0))
    window.active_layer.setCurrentIndex(1)
    assert not window.canvas.candidate_indices


def test_candidates_do_not_include_hidden_layers_or_hidden_pour(window):
    window.layer_preset("none")
    assert window.canvas.renderer.pick_many(0, 0, 0.01) == []


def test_hover_preselection_uses_current_filter(window):
    canvas = window.canvas
    canvas.mouse_world = (0, 0)
    canvas.update_hover()
    assert canvas.hover_index == 2
    window.set_pick_filter(2)
    canvas.update_hover()
    assert canvas.hover_index == 0
