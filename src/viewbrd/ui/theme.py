"""Desktop appearance; explicit Windows fonts also support offscreen tests."""

from pathlib import Path
import os
import sys
from PySide6.QtGui import QFont, QFontDatabase
from ..runtime.resources import resource_file

STYLE = """
QMainWindow, QWidget { background: #151f2b; color: #d8e3ec; font-family: 'Segoe UI', 'Microsoft YaHei'; font-size: 12px; }
QToolBar { background: #1c2a39; border: 0; spacing: 7px; padding: 9px; }
QToolButton { padding: 7px 12px; border-radius: 4px; background: #25374a; }
QToolButton:hover { background: #35516b; } QToolButton:checked { background: #16675c; color: #b5ffee; }
QDockWidget::title { background: #1c2a39; padding: 10px; font-weight: bold; }
QTreeWidget, QListWidget, QTableWidget, QPlainTextEdit { background: #172330; border: 0; outline: 0; }
QTreeWidget::item, QListWidget::item { padding: 8px 5px; }
QTreeWidget::item:selected, QListWidget::item:selected { background: #284a60; }
QLineEdit { background: #101923; border: 1px solid #324659; border-radius: 4px; padding: 8px; margin: 8px; }
QHeaderView::section { background: #223244; color: #9eb4c5; border: 0; padding: 8px; }
QTabBar::tab { background: #1c2a39; padding: 9px 16px; color: #8fa6b8; }
QTabBar::tab:selected { color: #65dec2; border-bottom: 2px solid #65dec2; }
QStatusBar { background: #1c2a39; color: #a9becf; padding: 3px; }
QMenuBar, QMenu { background: #1c2a39; } QMenu::item:selected { background: #35516b; }
QSplitter::handle { background: #101923; }
QWidget#displayPanel, QWidget#displayPanel QWidget { background: #404345; color: #f0f2f4; font-size: 11px; }
QWidget#displayPanel QGroupBox { border: 1px solid #686c70; border-radius: 2px; margin-top: 9px; font-weight: bold; }
QWidget#displayPanel QGroupBox::title { subcontrol-origin: margin; left: 8px; color: #ffffff; }
QWidget#displayPanel QToolButton { border: 1px solid #777d82; padding: 2px 4px; border-radius: 1px; background: #565b60; }
QWidget#displayPanel QToolButton:checked { background: #0079cc; border-color: #379de5; }
QWidget#displayPanel QToolButton:disabled { color: #93989d; background: #484b4e; }
QWidget#displayPanel QPushButton { padding: 3px 5px; background: #555b61; border: 1px solid #727a80; }
QWidget#displayPanel QPushButton:hover { background: #626f7b; }
QWidget#displayPanel QLineEdit { margin: 0; padding: 4px; background: #35393c; border: 1px solid #71777c; }
QWidget#displayPanel QComboBox { padding: 3px; background: #35393c; border: 1px solid #71777c; }
QWidget#displayPanel QTreeWidget, QWidget#displayPanel QTableWidget { background: #404345; gridline-color: #565d61; }
QWidget#displayPanel QTreeWidget::item { padding: 2px 3px; height: 19px; }
QWidget#displayPanel QTreeWidget::item:selected { background: #316b91; }
QWidget#displayPanel QHeaderView::section { padding: 3px 1px; font-size: 9px; background: #353a3e; color: #cbd5dd; }
QWidget#displayPanel QLabel#displayHint { font-size: 10px; color: #bdc9cf; }
QWidget#displayPanel QSplitter::handle { background: #72777a; height: 3px; }
"""
STYLE += f"""
QTreeWidget#layerTree::indicator {{ width: 20px; height: 16px; }}
QTreeWidget#layerTree::indicator:checked {{ image: url("{resource_file("assets/eye-on.svg").as_posix()}"); }}
QTreeWidget#layerTree::indicator:unchecked {{ image: url("{resource_file("assets/eye-off.svg").as_posix()}"); }}
"""


def configure_fonts(app):
    if sys.platform == "win32":
        fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        for name in ("segoeui.ttf", "segoeuib.ttf", "msyh.ttc", "msyhbd.ttc"):
            if (fonts / name).is_file():
                QFontDatabase.addApplicationFont(str(fonts / name))
    font = QFont()
    font.setFamilies(["Segoe UI", "Microsoft YaHei", "Noto Sans CJK SC", "sans-serif"])
    font.setPointSize(10)
    app.setFont(font)
