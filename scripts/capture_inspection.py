"""Capture v0.5 interaction on synthetic data; not a mock UI."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
import sys
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
from viewbrd.app import MainWindow, configure_fonts, STYLE
from viewbrd.domain.model import Board, Layer, Entity
from viewbrd.native import NativeRenderer

root = Path(__file__).resolve().parents[1]
app = QApplication([])
configure_fonts(app)
app.setStyle("Fusion")
app.setStyleSheet(STYLE)
board = Board(
    "EDGE INSPECTION · 合成测量示例",
    [
        Layer("top", "Top copper", "#f47778"),
        Layer("outline", "Board outline", "#e9d7a3", "outline"),
    ],
    [
        Entity(
            "board",
            "outline",
            "outline",
            points=[(0, 0), (40, 0), (40, 25), (0, 25), (0, 0)],
            width=0.1,
        ),
        Entity(
            "U1-body",
            "component",
            "top",
            x=11,
            y=12,
            width=10,
            height=6,
            refdes="U1",
            package="DEMO",
        ),
        Entity(
            "U1.1",
            "pad",
            "top",
            x=8,
            y=12,
            width=4,
            height=4,
            refdes="U1",
            pin="1",
            net="GND",
        ),
        Entity(
            "U1.2",
            "pad",
            "top",
            x=15,
            y=12,
            width=4,
            height=4,
            refdes="U1",
            pin="2",
            net="+3V3",
        ),
        Entity(
            "route",
            "track",
            "top",
            points=[(8, 12), (8, 5), (30, 5)],
            width=0.8,
            net="GND",
        ),
        Entity(
            "pour",
            "polygon",
            "top",
            points=[(25, 10), (37, 10), (37, 22), (25, 22)],
            holes=[[(29, 13), (33, 13), (33, 18), (29, 18)]],
            net="GND",
        ),
    ],
    source="项目内合成数据，非真实设计",
    warnings=["合成数据，仅验证交互与几何算法；非制造签核。"],
)
win = MainWindow(NativeRenderer(), restore_session=False)
win.set_board(board)
win.show()


def start():
    win.canvas.fit()
    win.set_edge_mode(True)
    win.canvas.pick_at((8, 12))
    win.start_edge_measurement(2, 3)


def done():
    ok = win.grab().save(str(root / "build/v05-inspection.png"))
    win.close()
    app.exit(0 if ok else 1)


QTimer.singleShot(100, start)


def check():
    if win.measure_worker is None and win.measurements:
        QTimer.singleShot(100, done)
    else:
        QTimer.singleShot(50, check)


QTimer.singleShot(150, check)
sys.exit(app.exec())
