"""Frozen GUI self-check, including the C++ visibility ABI and bundled icon."""

import json
from .branding import APP_NAME
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from ..demo import demo_board
from ..services.display import ALL_TYPES, TYPE_BITS


def run_display_check(window, filename):
    window.set_board(demo_board())
    app = QApplication.instance()
    app.processEvents()
    window.canvas.fit()
    panel = window.display_panel
    renderer = window.canvas.renderer
    pad = next(
        obj for obj in window.board.objects if obj.kind == "pad" and obj.layer == "TOP"
    )
    panel.toggle_kind("pad", False)
    if renderer.object_visible(pad):
        raise RuntimeError("Display type filter failed")
    window.solo_layer("BOTTOM")
    if renderer.visible[renderer.layer_ids["TOP"]]:
        raise RuntimeError("Single-layer view failed")
    window.reset_layer_display()
    if renderer.layer_masks["TOP"] != ALL_TYPES:
        raise RuntimeError("Default display restore failed")
    renderer.set_layer_kinds("TOP", ALL_TYPES & ~TYPE_BITS["pad"])
    if any(
        window.board.objects[index].kind == "pad"
        for index in renderer.pick_many(pad.x, pad.y, 0.001)
    ):
        raise RuntimeError("Native picking ignores object filter")
    window.reset_layer_display()
    original = window.display_snapshot()
    window.display_preset("none")
    if any(renderer.visible) or any(renderer.layer_masks.values()):
        raise RuntimeError("Global off failed")
    window.display_preset("last")
    if window.display_snapshot() != original:
        raise RuntimeError("Last visibility restore failed")
    panel.control_tabs.setCurrentIndex(1)
    app.processEvents()
    panel.matrix.setCurrentCell(1, 1)
    QTest.keyClick(panel.matrix, Qt.Key.Key_Space)
    if renderer.object_visible(pad):
        raise RuntimeError("Keyboard object matrix toggle failed")
    QTest.keyClick(panel.matrix, Qt.Key.Key_Space)
    window.pick_combo.setCurrentIndex(3)
    if window.pick_mask != 2:
        raise RuntimeError("Find filter failed")
    window.set_pick_filter(31)
    window.reset_layer_display()
    target = Path(filename)
    app.processEvents()
    if not window.grab().save(str(target.with_suffix(".png"))):
        raise RuntimeError("Display screenshot failed")
    report = {
        "product": APP_NAME,
        "window_title": window.windowTitle(),
        "icon_loaded": not window.windowIcon().isNull(),
        "layer_count": window.layers.topLevelItemCount(),
        "matrix_columns": panel.matrix.columnCount(),
        "object_filters": True,
        "single_layer": True,
        "restore_defaults": True,
        "global_last": True,
        "keyboard_matrix": True,
        "find_filter": True,
    }
    if not report["icon_loaded"] or not report["window_title"].startswith(APP_NAME):
        raise RuntimeError("Branding resources missing")
    target.write_text(json.dumps(report, indent=2), encoding="utf-8")
