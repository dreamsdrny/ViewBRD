import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from viewbrd.app import MainWindow
from viewbrd.native import NativeRenderer
from test_geometry_features import document


@pytest.fixture
def window(tmp_path):
    app = QApplication.instance() or QApplication([])
    win = MainWindow(
        NativeRenderer(),
        QSettings(str(tmp_path / "features.ini"), QSettings.IniFormat),
        restore_session=False,
    )
    win.set_board(document().to_board())
    win.show()
    app.processEvents()
    win.layout_editor.show_features()
    yield win
    win.layout_editor.editor.mark_saved()
    win.close()
    app.processEvents()


def test_opening_actual_button_radius_and_layer_added_undo_redo(window):
    control = window.layout_editor
    form = control.features.opening
    form.x.setValue(3)
    form.y.setValue(5)
    form.radius.setValue(0.5)
    QTest.mouseClick(form.add, Qt.LeftButton)
    assert len(control.editor.document.shapes) == 1
    obj = next(iter(control.editor.document.shapes.values()))
    assert obj.bounds() == (2.5, 4.5, 3.5, 5.5)
    assert "MASK/TOP" in window.canvas.renderer.layer_ids
    assert window.canvas.renderer.visible[window.canvas.renderer.layer_ids["MASK/TOP"]]
    control.travel(False)
    assert "MASK/TOP" not in window.canvas.renderer.layer_ids
    control.travel(True)
    assert "MASK/TOP" in window.canvas.renderer.layer_ids
    assert window.layers.topLevelItemCount() == len(window.board.layers)


def test_load_resize_copper_preserves_holes(window):
    c = window.layout_editor
    f = c.features.copper
    c.features.tabs.setCurrentIndex(1)
    window.canvas.choose_candidate(
        next(i for i, o in enumerate(window.board.objects) if o.id == "copper")
    )
    f.load.click()
    f.width.setValue(20)
    f.height.setValue(5)
    f.resize.click()
    obj = next(o for o in window.board.objects if o.id == "copper")
    assert obj.bounds() == (-5, 2.5, 15, 7.5)
    assert len(obj.holes) == 1
    c.features.delete.click()
    assert not c.editor.document.overrides


def test_custom_opening_bad_json_and_replace(window):
    c = window.layout_editor
    f = c.features.opening
    f.shape.setCurrentIndex(f.shape.findData("polygon"))
    f.points.setPlainText("bad json")
    f.add.click()
    assert not c.editor.document.shapes
    f.points.setPlainText("[[1,1],[2,1],[1,2]]")
    f.add.click()
    assert len(c.editor.document.shapes) == 1
    f.load.click()
    f.shape.setCurrentIndex(f.shape.findData("circle"))
    f.radius.setValue(0.5)
    f.apply.click()
    assert len(c.editor.document.shapes) == 1
    assert next(iter(c.editor.document.shapes.values())).width == 1


def test_via_add_read_modify_and_delete_all_layers(window):
    c = window.layout_editor
    c.features.tabs.setCurrentIndex(2)
    form = c.features.via
    form.x.setValue(15)
    form.y.setValue(15)
    form.add.click()
    assert len(c.editor.document.vias) == 1
    form.load.click()
    form.kind.setCurrentIndex(form.kind.findData("buried"))
    form.start.setCurrentIndex(form.start.findData("i1"))
    form.end.setCurrentIndex(form.end.findData("i2"))
    form.apply.click()
    key = next(iter(c.editor.document.vias))
    assert [
        o.layer for o in window.board.objects if o.properties.get("via_id") == key
    ] == ["i1", "i2"]
    c.features.delete.click()
    assert not c.editor.document.vias
    assert not any(o.properties.get("via_id") == key for o in window.board.objects)


def test_feature_tab_mouse_selection_does_not_drag_components(window):
    canvas = window.canvas
    canvas.focus_bounds((8, 8, 12, 12))
    QTest.mousePress(canvas, Qt.LeftButton, pos=canvas.screen((11, 10)).toPoint())
    QTest.mouseRelease(canvas, Qt.LeftButton, pos=canvas.screen((12, 11)).toPoint())
    assert not window.layout_editor.editor.dirty
    assert not window.layout_editor.tool.drag


def test_hidden_via_layer_not_fabricated_on_other_layers(window):
    c = window.layout_editor
    f = c.features.via
    c.features.tabs.setCurrentIndex(2)
    f.kind.setCurrentIndex(f.kind.findData("buried"))
    f.start.setCurrentIndex(f.start.findData("i1"))
    f.end.setCurrentIndex(f.end.findData("i2"))
    f.x.setValue(15)
    f.y.setValue(15)
    f.add.click()
    key = next(iter(c.editor.document.vias))
    assert not any(
        o.layer in ("top", "bottom")
        for o in window.board.objects
        if o.properties.get("via_id") == key
    )


def test_feature_save_reopen_keeps_all_new_records(window, tmp_path):
    control = window.layout_editor
    control.features.opening.add.click()
    control.features.copper.x.setValue(5)
    control.features.copper.y.setValue(5)
    control.features.shape_command(False, False)
    control.features.via.x.setValue(15)
    control.features.via.y.setValue(15)
    control.features.via_command(False)
    before = control.editor.document.to_board()
    path = tmp_path / "features.evpcb"
    control.project_path = str(path)
    assert control.save()
    assert window.open_file(path)
    assert control.editor.document.to_board() == before
    assert len(control.editor.document.shapes) == 2
    assert len(control.editor.document.vias) == 1


def test_bad_via_ui_and_unchecked_edit_mode_leave_document_unchanged(window):
    control = window.layout_editor
    form = control.features.via
    form.kind.setCurrentIndex(form.kind.findData("buried"))
    form.start.setCurrentIndex(0)
    form.end.setCurrentIndex(1)
    form.add.click()
    assert not control.editor.document.vias
    control.set_enabled(False)
    control.features.opening.add.click()
    assert not control.editor.document.shapes


def test_new_mask_layer_keeps_old_display_mask_and_small_window(window):
    from viewbrd.services.display import TYPE_BITS
    from viewbrd.ui.theme import STYLE

    app = QApplication.instance()
    previous = app.styleSheet()
    try:
        app.setStyleSheet(STYLE)
        window.display_panel.toggle_kind("track", False)
        window.layout_editor.features.opening.add.click()
        assert not window.canvas.renderer.layer_masks["top"] & TYPE_BITS["track"]
        assert (
            window.display_panel.masks["top"]
            == window.canvas.renderer.layer_masks["top"]
        )
        window.resize(1366, 768)
        app.processEvents()
        assert window.width() <= 1366 and window.height() <= 768
        assert window.canvas.width() >= 400
    finally:
        app.setStyleSheet(previous)
