"""Frozen GUI self-check, including the C++ visibility ABI and bundled icon."""

import json
from pathlib import Path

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
    target = Path(filename)
    app.processEvents()
    if not window.grab().save(str(target.with_suffix(".png"))):
        raise RuntimeError("Display screenshot failed")
    report = {
        "product": "Evan_View",
        "window_title": window.windowTitle(),
        "icon_loaded": not window.windowIcon().isNull(),
        "layer_count": window.layers.topLevelItemCount(),
        "matrix_columns": panel.matrix.columnCount(),
        "object_filters": True,
        "single_layer": True,
        "restore_defaults": True,
    }
    if not report["icon_loaded"] or not report["window_title"].startswith("Evan_View"):
        raise RuntimeError("Branding resources missing")
    target.write_text(json.dumps(report, indent=2), encoding="utf-8")
