import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt, QSettings
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox, QFileDialog

from viewbrd.app import MainWindow
from viewbrd.demo import demo_board
from viewbrd.native import NativeRenderer


@pytest.fixture
def window(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(
        QMessageBox, "warning", lambda *a, **kw: QMessageBox.StandardButton.Discard
    )
    win = MainWindow(
        NativeRenderer(),
        QSettings(str(tmp_path / "layout.ini"), QSettings.IniFormat),
        restore_session=False,
    )
    win.set_board(demo_board())
    win.show()
    app.processEvents()
    yield win
    win.close()
    app.processEvents()


def select_u1(window):
    index = next(
        i
        for i, o in enumerate(window.board.objects)
        if o.kind == "component" and o.refdes == "U1"
    )
    window.canvas.choose_candidate(index)
    return window.board.objects[index].id


def test_numeric_placement_rotation_undo_and_view_preservation(window):
    control = window.layout_editor
    control.set_enabled(True)
    owner = select_u1(window)
    before = window.canvas.cx, window.canvas.cy, window.canvas.scale
    control.panel.x.setValue(53)
    control.panel.y.setValue(35)
    control.apply_position()
    assert control.editor.document.placements[owner].x == 53
    control.rotate()
    assert control.editor.document.placements[owner].rotation == 90
    control.travel(False)
    assert control.editor.document.placements[owner].rotation == 0
    assert (window.canvas.cx, window.canvas.cy, window.canvas.scale) == before
    assert control.editor.dirty and window.windowTitle().endswith("*")
    assert control.undo_action.isEnabled()


def test_mouse_drag_preview_cancel_and_commit(window):
    control, canvas = window.layout_editor, window.canvas
    control.set_enabled(True)
    owner = select_u1(window)
    pose = control.editor.document.placements[owner]
    canvas.focus_bounds((40, 20, 65, 45))
    start = canvas.screen((pose.x, pose.y)).toPoint()
    end = canvas.screen((pose.x + 2, pose.y + 1)).toPoint()
    QTest.mousePress(canvas, Qt.LeftButton, pos=start)
    QTest.mouseMove(canvas, end)
    assert not control.editor.dirty
    QTest.keyClick(canvas, Qt.Key_Escape)
    QTest.mouseRelease(canvas, Qt.LeftButton, pos=end)
    assert not control.editor.dirty
    QTest.mousePress(canvas, Qt.LeftButton, pos=start)
    QTest.mouseRelease(canvas, Qt.LeftButton, pos=end)
    moved = control.editor.document.placements[owner]
    assert (moved.x, moved.y) == pytest.approx((pose.x + 2, pose.y + 1))
    assert control.editor.dirty


def test_route_mouse_clicks_undo_delete_and_native_pick(window):
    control, canvas = window.layout_editor, window.canvas
    control.set_enabled(True)
    control.panel.net.setCurrentText("GND")
    control.set_route(True)
    for point in ((10, 40), (15, 42)):
        QTest.mouseClick(canvas, Qt.LeftButton, pos=canvas.screen(point).toPoint())
    assert len(control.editor.document.routes) == 1
    route = next(iter(control.editor.document.routes.values()))
    assert route.net == "GND" and route.layer == "TOP"
    control.travel(False)
    assert not control.editor.document.routes
    control.travel(True)
    index = next(i for i, o in enumerate(window.board.objects) if o.id == route.id)
    canvas.choose_candidate(index)
    control.delete_route()
    assert not control.editor.document.routes


def test_save_reopen_project_and_cancel_unsaved_open(window, tmp_path, monkeypatch):
    control = window.layout_editor
    control.set_enabled(True)
    owner = select_u1(window)
    control.place(owner, 55, 36)
    path = tmp_path / "editable.evpcb"
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", lambda *a, **kw: (str(path), "")
    )
    assert control.save()
    assert not control.editor.dirty
    assert window.open_file(path)
    assert control.editor.document.placements[owner].x == 55
    control.set_enabled(True)
    select_u1(window)
    control.place(owner, 56, 37)
    monkeypatch.setattr(
        QMessageBox, "warning", lambda *a, **kw: QMessageBox.StandardButton.Cancel
    )
    original = window.board
    window.start_open(tmp_path / "other.json")
    assert window.loader is None and window.board is original
    assert not window.close()


def test_measurement_switch_disables_layout_and_lock_blocks_move(window):
    control = window.layout_editor
    control.set_enabled(True)
    owner = select_u1(window)
    control.toggle_locked()
    assert not control.place(owner, 60, 40)
    assert "锁定" in control.panel.state.text()
    window.set_point_mode(True)
    assert not control.enabled and window.canvas.measure_mode


def test_failed_scene_prepare_is_atomic(window, monkeypatch):
    control = window.layout_editor
    control.set_enabled(True)
    owner = select_u1(window)
    before = control.editor.document
    renderer = window.canvas.renderer

    def fail(doc):
        raise RuntimeError("scene failure")

    monkeypatch.setattr(control, "prepare", fail)
    assert not control.place(owner, 60, 40)
    assert control.editor.document is before and window.canvas.renderer is renderer
    assert not control.editor.dirty


def test_hidden_layer_route_rejected_and_edit_keeps_display_state(window):
    control = window.layout_editor
    control.set_enabled(True)
    owner = select_u1(window)
    window.layers.topLevelItem(0).setCheckState(0, Qt.Unchecked)
    assert not control.add_route((10, 40), (15, 42))
    assert not control.editor.document.routes
    window.layers.topLevelItem(0).setCheckState(0, Qt.Checked)
    window.canvas.renderer.set_layer_opacity("TOP", 0.5)
    window.set_bottom_view(True)
    control.place(owner, 55, 36)
    assert window.canvas.renderer.layer_opacity["TOP"] == 0.5
    assert window.canvas.bottom_view


def test_small_layout_panel_scrolls_instead_of_forcing_tall_window(window):
    from viewbrd.ui.theme import STYLE

    app = QApplication.instance()
    previous = app.styleSheet()
    try:
        app.setStyleSheet(STYLE)
        window.layout_editor.set_enabled(True)
        window.resize(1366, 768)
        app.processEvents()
        assert window.width() <= 1366 and window.height() <= 768
        scroll = window.explorer_tabs.widget(window.layout_editor.tab_index)
        assert (
            scroll.widgetResizable() and scroll.widget() is window.layout_editor.panel
        )
    finally:
        app.setStyleSheet(previous)


def test_click_without_drag_does_not_snap_component_to_grid(window):
    control, canvas = window.layout_editor, window.canvas
    control.set_enabled(True)
    owner = select_u1(window)
    control.place(owner, 51.123, 33.123)
    control.editor.mark_saved()
    before = control.editor.document.placements[owner]
    point = canvas.screen((before.x, before.y)).toPoint()
    QTest.mouseClick(canvas, Qt.LeftButton, pos=point)
    assert control.editor.document.placements[owner] == before
    assert not control.editor.dirty


def test_canvas_drag_respects_bottom_view_coordinates(window):
    control, canvas = window.layout_editor, window.canvas
    control.set_enabled(True)
    owner = select_u1(window)
    before = control.editor.document.placements[owner]
    window.set_bottom_view(True)
    canvas.focus_bounds((40, 20, 65, 45))
    QTest.mousePress(
        canvas, Qt.LeftButton, pos=canvas.screen((before.x, before.y)).toPoint()
    )
    QTest.mouseRelease(
        canvas, Qt.LeftButton, pos=canvas.screen((before.x + 2, before.y)).toPoint()
    )
    assert control.editor.document.placements[owner].x == before.x + 2


def test_route_snaps_only_to_same_layer_and_network(window):
    control, canvas = window.layout_editor, window.canvas
    control.set_enabled(True)
    pad = next(
        o
        for o in window.board.objects
        if o.kind == "pad" and o.layer == "TOP" and o.net == "GND"
    )
    control.panel.net.setCurrentText("GND")
    canvas.scale = 100
    point = (pad.x + 0.01, pad.y + 0.01)
    assert control.tool.route_point(point, Qt.NoModifier) == (pad.x, pad.y)
    assert control.tool.route_point(point, Qt.AltModifier) == point
    control.panel.net.setCurrentText("+3V3")
    assert control.tool.route_point(point, Qt.NoModifier) != (pad.x, pad.y)
