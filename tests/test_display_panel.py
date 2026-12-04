import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QSettings, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from viewbrd.app import MainWindow
from viewbrd.domain.model import Board, Entity, Layer
from viewbrd.native import NativeRenderer
from viewbrd.services.display import ALL_TYPES, TYPE_BITS, layer_category


@pytest.fixture
def window(tmp_path):
    app = QApplication.instance() or QApplication([])
    win = MainWindow(
        NativeRenderer(),
        QSettings(str(tmp_path / "display.ini"), QSettings.Format.IniFormat),
    )
    win.set_board(
        Board(
            "visibility",
            [
                Layer("top", "Top", "#ff0000"),
                Layer("inner", "L2_GND", "#00ff00", role="plane"),
                Layer("bottom", "Bottom", "#0000ff"),
                Layer("edge", "Edge", "#ffff00", "outline"),
            ],
            [
                Entity("pad", "pad", "top", width=2, refdes="U1", pin="1"),
                Entity("track", "track", "top", points=[(3, 0), (5, 0)], width=0.5),
                Entity("via", "via", "bottom", x=8, width=2, shape="circle"),
                Entity(
                    "pour",
                    "polygon",
                    "inner",
                    points=[(-5, -5), (-3, -5), (-3, -3), (-5, -3)],
                ),
                Entity("text", "text", "top", x=1, y=3, text="Evan_View"),
                Entity(
                    "edge",
                    "outline",
                    "edge",
                    points=[(-6, -6), (10, -6), (10, 6), (-6, 6), (-6, -6)],
                    width=0.1,
                ),
            ],
        )
    )
    win.show()
    app.processEvents()
    yield win
    win.close()
    app.processEvents()


def test_brand_icon_and_category_metadata(window):
    assert window.windowTitle() == "Qiao_Layout · visibility"
    assert not window.windowIcon().isNull()
    assert layer_category(window.board.layers[1]) == "planes"
    assert layer_category(Layer("gnd", "GND", "#ffffff")) == "signals"
    assert window.layers.topLevelItem(0).text(0).startswith("01")


def test_matrix_per_layer_global_and_restore(window):
    panel = window.display_panel
    renderer = window.canvas.renderer
    assert renderer.pick(0, 0, 0.01) == 0
    window.canvas.selection = 0
    panel.click_cell(1, 1)
    assert renderer.pick(0, 0, 0.01) == -1
    assert window.canvas.selection == -1
    assert renderer.pick(4, 0, 0.01) == 1
    window.canvas.scale = 100
    assert window.canvas.snap((0.01, 0.01)) == (0.01, 0.01)
    panel.toggle_kind("track", False)
    assert renderer.pick(4, 0, 0.01) == -1
    window.reset_layer_display()
    assert all(mask == ALL_TYPES for mask in renderer.layer_masks.values())
    assert renderer.pick(0, 0, 0.01) == 0


def test_actual_matrix_click_alt_solo_and_layer_eye(window):
    panel = window.display_panel
    panel.control_tabs.setCurrentIndex(1)
    QApplication.instance().processEvents()
    rect = panel.matrix.visualItemRect(panel.matrix.item(1, 1))
    QTest.mouseClick(
        panel.matrix.viewport(), Qt.MouseButton.LeftButton, pos=rect.center()
    )
    assert not panel.masks["top"] & TYPE_BITS["pad"]
    QTest.mouseClick(
        panel.matrix.viewport(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.AltModifier,
        rect.center(),
    )
    assert panel.masks == {"top": TYPE_BITS["pad"], "inner": 0, "bottom": 0, "edge": 0}
    window.reset_layer_display()
    panel.control_tabs.setCurrentIndex(0)
    QApplication.instance().processEvents()
    item = window.layers.topLevelItem(2)
    rect = window.layers.visualItemRect(item)
    QTest.mouseClick(
        window.layers.viewport(),
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.AltModifier,
        rect.center(),
    )
    assert list(window.canvas.renderer.visible) == [0, 0, 1, 1]
    QTest.keyRelease(window.layers, Qt.Key.Key_Alt)


def test_category_filters_only_lists_and_outer_inner_presets(window):
    panel = window.display_panel
    before = list(window.canvas.renderer.visible)
    panel.categories["signals"].setChecked(False)
    panel.filter_rows()
    assert window.layers.topLevelItem(0).isHidden()
    assert not window.layers.topLevelItem(1).isHidden()
    assert panel.matrix.isRowHidden(1)
    assert list(window.canvas.renderer.visible) == before
    window.layer_preset("outer")
    assert list(window.canvas.renderer.visible) == [1, 0, 1, 1]
    window.layer_preset("inner")
    assert list(window.canvas.renderer.visible) == [0, 1, 0, 1]


def test_locate_restores_object_mask_and_new_board_clears_filters(window):
    panel = window.display_panel
    panel.toggle_kind("pad", False)
    window.locate_index(0)
    assert window.canvas.renderer.object_visible(window.board.objects[0])
    panel.toggle_kind("text", False)
    assert not window.canvas.renderer.object_visible(window.board.objects[4])
    window.set_board(window.board)
    assert window.canvas.renderer.object_visible(window.board.objects[4])


def test_global_summary_ignores_layers_without_that_kind(window):
    panel = window.display_panel
    panel.click_cell(1, 1)  # Top is the only layer containing pads.
    assert panel.matrix.item(0, 1).checkState() == Qt.CheckState.Unchecked
    assert not panel.global_buttons["pad"].isChecked()
    panel.click_cell(0, 1)
    assert panel.matrix.item(0, 1).checkState() == Qt.CheckState.Checked
    assert panel.global_buttons["pad"].isChecked()


def test_global_on_off_and_last_restore_both_masks_and_layers(window):
    panel = window.display_panel
    panel.toggle_kind("pad", False)
    before = window.display_snapshot()
    window.display_preset("none")
    assert not any(window.canvas.renderer.visible)
    assert not any(panel.masks.values())
    assert panel.last_button.isEnabled()
    window.display_preset("last")
    assert window.display_snapshot() == before
    window.display_preset("last")
    assert not any(panel.masks.values())
    window.display_preset("all")
    assert all(window.canvas.renderer.visible)
    assert all(mask == ALL_TYPES for mask in panel.masks.values())


def test_last_after_eye_solo_and_defaults_restores_pre_operation(window):
    before = window.display_snapshot()
    window.layers.topLevelItem(0).setCheckState(0, Qt.CheckState.Unchecked)
    window.display_preset("last")
    assert window.display_snapshot() == before
    window.layer_preset("none")
    before = window.display_snapshot()
    window.solo_layer("top")
    window.display_preset("last")
    assert window.display_snapshot() == before
    window.display_panel.toggle_kind("track", False)
    before = window.display_snapshot()
    window.reset_layer_display()
    window.display_preset("last")
    assert window.display_snapshot() == before


def test_matrix_keyboard_toggle_and_disabled_cell(window):
    panel = window.display_panel
    panel.control_tabs.setCurrentIndex(1)
    panel.matrix.setCurrentCell(1, 1)
    QTest.keyClick(panel.matrix, Qt.Key.Key_Space)
    assert not panel.masks["top"] & TYPE_BITS["pad"]
    QTest.keyClick(panel.matrix, Qt.Key.Key_Return)
    assert panel.masks["top"] & TYPE_BITS["pad"]
    before = dict(panel.masks)
    panel.click_cell(2, 1)  # Empty pad cell on inner plane.
    assert panel.masks == before


def test_new_board_resets_list_filters_mode_mirror_and_history(window):
    panel = window.display_panel
    panel.layer_search.setText("absent")
    panel.categories["signals"].setChecked(False)
    window.display_preset("none")
    window.set_edge_mode(True)
    window.set_bottom_view(True)
    window.set_board(window.board)
    assert not panel.layer_search.text()
    assert all(button.isChecked() for button in panel.categories.values())
    assert not panel.last_button.isEnabled()
    assert not window.canvas.edge_mode and not window.canvas.measure_mode
    assert not window.canvas.bottom_view
    assert all(not window.layers.topLevelItem(i).isHidden() for i in range(4))


def test_active_combo_syncs_selected_layer_and_opacity(window):
    window.active_layer.setCurrentIndex(window.active_layer.findData("bottom"))
    assert window.layers.currentItem().data(0, Qt.ItemDataRole.UserRole) == "bottom"
    assert window.layer_opacity.isEnabled()
    window.layer_opacity.setValue(40)
    assert window.canvas.renderer.layer_opacity["bottom"] == 0.4


def test_layer_metadata_changes_do_not_overwrite_last_display(window):
    before = window.display_snapshot()
    window.layer_preset("none")
    window.layers.topLevelItem(0).setToolTip(0, "updated layer description")
    window.layers.topLevelItem(0).setText(0, "updated name")
    window.restore_last_display()
    assert window.display_snapshot() == before


def test_pick_filter_combo_menu_and_renderer_stay_in_sync(window):
    window.pick_combo.setCurrentIndex(3)
    assert window.pick_mask == 2
    assert window.pick_group.actions()[3].isChecked()
    window.set_pick_filter(8)
    assert window.pick_combo.currentIndex() == 2
    assert window.pick_group.actions()[2].isChecked()
    assert window.canvas.renderer.pick(4, 0, 0.01) == 1


def test_small_desktop_layout_and_reopen_panels(window):
    from viewbrd.ui.theme import STYLE

    app = QApplication.instance()
    previous = app.styleSheet()
    try:
        app.setStyleSheet(STYLE)
        window.resize(1366, 768)
        window.reset_workspace()
        app.processEvents()
        assert window.width() <= 1366 and window.height() <= 768
        assert window.canvas.width() >= 400
        assert window.display_panel.layer_opacity.isVisible()
        assert (
            window.display_panel.layer_opacity.mapTo(
                window, window.display_panel.layer_opacity.rect().bottomRight()
            ).y()
            < window.height()
        )
        window.visibility_dock.hide()
        window.focus_search()
        assert window.visibility_dock.isVisible()
        window.inspector_dock.hide()
        window.reset_workspace()
        assert window.inspector_dock.isVisible()
    finally:
        app.setStyleSheet(previous)
