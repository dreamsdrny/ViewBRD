import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPointF, Qt, QSettings
from PySide6.QtGui import QFontDatabase
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
import pytest

from viewbrd.app import MainWindow, configure_fonts
from viewbrd.demo import demo_board
from viewbrd.native import NativeRenderer


def wait_signal(spy):
    # QSignalSpy.wait can hold the GIL while the worker is uploading Python
    # geometry; pump events and yield to the Python worker explicitly.
    import time

    app = QApplication.instance()
    end = time.monotonic() + 10
    while spy.count() == 0 and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    return spy.count() > 0


@pytest.fixture
def window(tmp_path):
    app = QApplication.instance() or QApplication([])
    configure_fonts(app)
    win = MainWindow(
        NativeRenderer(),
        QSettings(str(tmp_path / "test.ini"), QSettings.Format.IniFormat),
    )
    win.set_board(demo_board())
    win.show()
    app.processEvents()
    win.canvas.fit()
    yield win
    win.close()
    app.processEvents()


def test_font_setup(window):
    if os.name == "nt":
        assert "Microsoft YaHei" in QFontDatabase.families()
        assert "Segoe UI" in QFontDatabase.families()


def test_layer_net_component_actions(window):
    assert window.layers.topLevelItemCount() == 6
    item = window.layers.topLevelItem(0)
    item.setCheckState(0, Qt.CheckState.Unchecked)
    assert not window.canvas.renderer.visible[0]
    window.nets.setCurrentRow(0)
    assert window.canvas.net == window.board.nets[0]
    window.clear_highlight()
    assert window.canvas.net == ""
    window.locate_component(window.components.topLevelItem(0), 0)
    assert window.canvas.selection >= 0
    assert window.properties.rowCount() > 4


def test_zoom_anchor_and_coordinate_roundtrip(window):
    canvas = window.canvas
    anchor = QPointF(150, 100)
    before = canvas.world(anchor)
    canvas.zoom(2, anchor)
    assert canvas.world(anchor) == pytest.approx(before)
    point = (15.3, 29.8)
    assert canvas.world(canvas.screen(point)) == pytest.approx(point)


def test_mouse_select_and_measure(window):
    canvas = window.canvas
    pad = next(o for o in window.board.objects if o.kind == "pad" and not o.drill)
    point = canvas.screen((pad.x, pad.y)).toPoint()
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=point)
    assert canvas.selection >= 0
    canvas.set_measure(True)
    a, b = canvas.screen((10, 10)).toPoint(), canvas.screen((20, 10)).toPoint()
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=a)
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=b)
    assert len(canvas.measure_points) == 2
    assert "两点" in window.properties.item(0, 1).text()
    assert float(window.properties.item(1, 1).text().split()[0]) == pytest.approx(
        10, abs=0.3
    )


def test_png_smoke(window, tmp_path):
    path = tmp_path / "smoke.png"
    assert window.grab().save(str(path))
    assert path.stat().st_size > 5000


def test_solo_layer_active_pick_and_pours(window):
    window.solo_layer("TOP")
    assert window.canvas.renderer.active_layer == "TOP"
    assert window.canvas.renderer.visible[0] and not window.canvas.renderer.visible[3]
    assert window.canvas.renderer.visible[5]  # Outline retained.
    window.pour_combo.setCurrentIndex(2)
    assert window.canvas.renderer.pour_mode == 2
    window.layer_preset("none")
    assert not any(window.canvas.renderer.visible)
    window.layer_preset("all")
    assert all(window.canvas.renderer.visible)


def test_bottom_view_roundtrip_zoom_and_snap(window):
    canvas = window.canvas
    window.bottom_action.setChecked(True)
    window.set_bottom_view(True)
    assert canvas.world(canvas.screen((20, 30))) == pytest.approx((20, 30))
    anchor = QPointF(90, 130)
    before = canvas.world(anchor)
    canvas.zoom(2, anchor)
    assert canvas.world(anchor) == pytest.approx(before)
    pad = next(o for o in window.board.objects if o.kind == "pad" and o.layer == "TOP")
    canvas.scale = 100
    assert canvas.snap((pad.x + 0.01, pad.y + 0.01)) == pytest.approx((pad.x, pad.y))
    canvas.snap_enabled = False
    assert canvas.snap((pad.x + 0.01, pad.y + 0.01)) == pytest.approx(
        (pad.x + 0.01, pad.y + 0.01)
    )


def test_find_pin_net_and_mil_units(window):
    window.object_search.setText("U1.1")
    window.object_kind.setCurrentIndex(window.object_kind.findData("pad"))
    window.find_objects()
    assert window.object_results.topLevelItemCount() > 0
    item = window.object_results.topLevelItem(0)
    window.locate_index(item.data(0, Qt.ItemDataRole.UserRole))
    window.highlight_selected()
    assert window.canvas.net
    window.fit_net(window.canvas.net)
    window.units_combo.setCurrentText("mil")
    assert window.canvas.length(0.0254) == "1.000 mil"
    assert any(
        "mil" in window.properties.item(r, 1).text()
        for r in range(window.properties.rowCount())
    )


def test_failed_async_load_preserves_scene(window, tmp_path, monkeypatch):
    from PySide6.QtTest import QSignalSpy
    from PySide6.QtWidgets import QMessageBox

    monkeypatch.setattr(QMessageBox, "warning", lambda *args: None)
    before = window.board
    renderer = window.canvas.renderer
    spy = QSignalSpy(window.loadFinished)
    window.start_open(tmp_path / "missing.json")
    assert wait_signal(spy)
    assert spy.at(0) == [False]
    assert (
        window.board is before
        and window.canvas.renderer is renderer
        and renderer.handle
    )
    assert window.loader is None


def test_success_async_scene_swap(window, tmp_path):
    from PySide6.QtTest import QSignalSpy
    from viewbrd.io import save_board

    path = tmp_path / "real-data.json"
    save_board(demo_board(), path)
    previous = window.canvas.renderer
    spy = QSignalSpy(window.loadFinished)
    window.start_open(path)
    assert wait_signal(spy)
    assert spy.at(0) == [True]
    assert not previous.handle
    assert window.canvas.renderer.handle
    assert window.current_file == str(path.resolve())


def test_cancel_async_preserves_board(window, tmp_path, monkeypatch):
    from PySide6.QtTest import QSignalSpy
    from viewbrd.io import save_board

    path = tmp_path / "cancel.json"
    save_board(demo_board(), path)
    original = window.board
    spy = QSignalSpy(window.loadFinished)
    window.start_open(path)
    window.loader.requestInterruption()
    assert wait_signal(spy)
    assert not spy.at(0)[0] and window.board is original


def test_side_presets_layer_filter_and_colors(window):
    window.side_preset(True)
    assert window.canvas.bottom_view and window.canvas.renderer.active_layer == "BOTTOM"
    assert not window.canvas.renderer.visible[0] and window.canvas.renderer.visible[3]
    window.side_preset(False)
    assert not window.canvas.bottom_view and window.canvas.renderer.visible[0]
    window.layer_search.setText("Inner")
    assert window.layers.topLevelItem(0).isHidden()
    assert not window.layers.topLevelItem(1).isHidden()
    window.focus_search()
    assert window.explorer_tabs.currentIndex() == 3


def test_layer_opacity_controls_and_restore_defaults(window, monkeypatch):
    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QColorDialog

    defaults = [(layer.visible, layer.color) for layer in window.board.layers]
    first = window.layers.topLevelItem(0)
    second = window.layers.topLevelItem(1)
    window.layers.setCurrentItem(first)
    window.layer_opacity.setValue(35)
    assert window.canvas.renderer.layer_opacity[window.board.layers[0].id] == 0.35
    window.layers.setCurrentItem(second)
    assert window.layer_opacity.value() == 100
    window.layer_opacity.setValue(0)
    window.layers.setCurrentItem(first)
    assert window.layer_opacity.value() == 35
    monkeypatch.setattr(QColorDialog, "getColor", lambda *args: QColor("#123456"))
    window.choose_layer_color()
    assert window.board.layers[0].color == "#123456"
    window.layer_preset("none")
    window.side_preset(True)
    window.pour_combo.setCurrentIndex(2)
    window.opacity.setValue(70)
    window.nets.setCurrentRow(0)
    window.layer_search.setText("TOP")
    window.reset_layer_display()
    assert [(layer.visible, layer.color) for layer in window.board.layers] == defaults
    assert list(window.canvas.renderer.visible) == [
        int(visible) for visible, _ in defaults
    ]
    assert all(value == 1 for value in window.canvas.renderer.layer_opacity.values())
    assert window.layer_opacity.value() == 100
    assert not window.canvas.bottom_view and not window.canvas.renderer.active_layer
    assert not window.canvas.net and not window.layer_search.text()
    assert window.pour_combo.currentIndex() == 0 and window.opacity.value() == 25


def test_search_restores_zero_opacity_for_located_object(window):
    item = window.layers.topLevelItem(0)
    window.layers.setCurrentItem(item)
    window.layer_opacity.setValue(0)
    index = next(
        i
        for i, obj in enumerate(window.board.objects)
        if obj.layer == window.board.layers[0].id
    )
    window.locate_index(index)
    assert window.canvas.renderer.layer_opacity[window.board.layers[0].id] == 1
    assert window.layer_opacity.value() == 100


def test_zero_opacity_does_not_pick_or_snap(window):
    canvas = window.canvas
    pad = next(
        o
        for o in window.board.objects
        if o.kind == "pad" and o.layer == window.board.layers[0].id
    )
    window.layers.setCurrentItem(window.layers.topLevelItem(0))
    window.layer_opacity.setValue(0)
    assert all(
        window.board.objects[i].layer != pad.layer
        for i in canvas.renderer.pick_many(pad.x, pad.y, 0.01)
    )
    canvas.scale = 100
    assert canvas.snap((pad.x + 0.01, pad.y + 0.01)) != pytest.approx((pad.x, pad.y))


def test_drop_opens_first_local_file(window, tmp_path, monkeypatch):
    from pathlib import Path
    from PySide6.QtCore import QMimeData, QPoint, QUrl
    from PySide6.QtGui import QDragEnterEvent, QDropEvent

    opened = []
    monkeypatch.setattr(window, "start_open", lambda path: opened.append(path))
    path = tmp_path / "example.kicad_pcb"
    mime = QMimeData()
    mime.setUrls([QUrl("https://example.com/board.brd"), QUrl.fromLocalFile(str(path))])
    drag = QDragEnterEvent(
        QPoint(10, 10),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    window.dragEnterEvent(drag)
    assert drag.isAccepted()
    drop = QDropEvent(
        QPointF(10, 10),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )
    window.dropEvent(drop)
    assert [Path(value) for value in opened] == [path]
    assert drop.isAccepted()


def test_pad_center_spacing_measurement(window):
    import math

    canvas = window.canvas
    pads = [
        o
        for o in window.board.objects
        if o.kind == "pad" and o.layer == "TOP" and o.refdes == "U1"
    ]
    first = pads[0]
    second = next(o for o in pads if (o.x, o.y) != (first.x, first.y))
    canvas.focus_bounds(
        (
            min(first.x, second.x) - 3,
            min(first.y, second.y) - 3,
            max(first.x, second.x) + 3,
            max(first.y, second.y) + 3,
        )
    )
    canvas.set_measure(True)
    QTest.mouseClick(
        canvas,
        Qt.MouseButton.LeftButton,
        pos=canvas.screen((first.x, first.y)).toPoint(),
    )
    QTest.mouseClick(
        canvas,
        Qt.MouseButton.LeftButton,
        pos=canvas.screen((second.x, second.y)).toPoint(),
    )
    assert canvas.measure_points[0] == pytest.approx((first.x, first.y))
    assert canvas.measure_points[1] == pytest.approx((second.x, second.y))
    assert float(window.properties.item(1, 1).text().split()[0]) == pytest.approx(
        math.dist((first.x, first.y), (second.x, second.y)), abs=0.0001
    )


def test_zoom_box_and_frame_cache(window):
    from PySide6.QtCore import QPoint

    canvas = window.canvas
    scale = canvas.scale
    QTest.mousePress(
        canvas,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.ShiftModifier,
        QPoint(200, 200),
    )
    QTest.mouseRelease(
        canvas,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.ShiftModifier,
        QPoint(400, 400),
    )
    assert canvas.scale > scale
    assert canvas.zoom_box_start is None
    canvas.grab()
    cached = canvas._image.cacheKey()
    canvas.grab()
    assert canvas._image.cacheKey() == cached


def test_close_during_load_does_not_destroy_running_thread(window, tmp_path):
    from viewbrd.io import save_board
    import time

    path = tmp_path / "close.json"
    save_board(demo_board(), path)
    window.start_open(path)
    window.close()
    end = time.monotonic() + 10
    while window.loader is not None and time.monotonic() < end:
        QApplication.instance().processEvents()
        time.sleep(0.01)
    assert window.loader is None and not window.canvas.renderer.handle
