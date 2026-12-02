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
    assert window.windowTitle() == "Evan_View · visibility"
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
