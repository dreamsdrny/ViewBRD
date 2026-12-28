"""Desktop appearance; explicit Windows fonts also support offscreen tests."""

from pathlib import Path
import os
import sys
from PySide6.QtGui import QFont, QFontDatabase
from ..runtime.resources import resource_file

STYLE = """
QMainWindow, QWidget { background: #292d31; color: #dce3e9; font-family: 'Segoe UI', 'Microsoft YaHei'; font-size: 12px; }
QToolBar { background: #33383d; border: 0; border-bottom: 2px solid #429a91; spacing: 4px; padding: 4px; }
QToolButton { padding: 5px 8px; border-radius: 3px; background: #3b444d; }
QToolButton:hover { background: #35516b; } QToolButton:checked { background: #16675c; color: #b5ffee; }
QDockWidget::title { background: #373d43; padding: 5px; font-weight: bold; }
QTreeWidget, QListWidget, QTableWidget, QPlainTextEdit { background: #172330; border: 0; outline: 0; }
QTreeWidget::item, QListWidget::item { padding: 8px 5px; }
QTreeWidget::item:selected, QListWidget::item:selected { background: #284a60; }
QLineEdit { background: #20262c; border: 1px solid #52616d; border-radius: 3px; padding: 5px; margin: 3px; }
QHeaderView::section { background: #223244; color: #9eb4c5; border: 0; padding: 8px; }
QTabBar::tab { background: #343a40; padding: 6px 13px; color: #b7c2cb; }
QTabBar::tab:selected { color: #65dec2; border-bottom: 2px solid #65dec2; }
QStatusBar { background: #1c2a39; color: #a9becf; padding: 3px; }
QMenuBar, QMenu { background: #1c2a39; } QMenu::item:selected { background: #35516b; }
QSplitter::handle { background: #101923; }
QGroupBox { border: 1px solid #596168; margin-top: 10px; }
QGroupBox::title { subcontrol-origin: margin; left: 6px; padding: 0 3px; }
QComboBox { background: #343b42; border: 1px solid #596772; padding: 4px; }
QPushButton { background: #3b444d; border: 1px solid #606d78; border-radius: 2px; padding: 5px; }
QPushButton:hover { background: #4c5b67; }
QWidget#displayPanel, QWidget#displayPanel QWidget { background: #404345; color: #f0f2f4; font-size: 11px; }
QWidget#displayPanel QGroupBox { border: 1px solid #686c70; border-radius: 2px; margin-top: 9px; font-weight: bold; }
QWidget#displayPanel QGroupBox::title { subcontrol-origin: margin; left: 8px; color: #ffffff; }
QWidget#displayPanel QToolButton { border: 1px solid #777d82; padding: 2px 4px; border-radius: 1px; background: #565b60; }
QWidget#displayPanel QToolButton:checked { background: #0079cc; border-color: #379de5; }
QWidget#displayPanel QToolButton[partial="true"] { border-bottom: 2px solid #f0c574; }
QWidget#displayPanel QToolButton:disabled { color: #93989d; background: #484b4e; }
QWidget#displayPanel QPushButton { padding: 3px 5px; background: #555b61; border: 1px solid #727a80; }
QWidget#displayPanel QPushButton:hover { background: #626f7b; }
QWidget#displayPanel QLineEdit { margin: 0; padding: 4px; background: #35393c; border: 1px solid #71777c; }
QWidget#displayPanel QComboBox { padding: 3px; background: #35393c; border: 1px solid #71777c; }
QWidget#displayPanel QTreeWidget, QWidget#displayPanel QTableWidget { background: #404345; gridline-color: #565d61; }
QWidget#displayPanel QTreeWidget::item { padding: 2px 3px; height: 19px; }
QWidget#displayPanel QTreeWidget::item:selected { background: #316b91; }
QWidget#displayPanel QTableWidget::item:focus { border: 1px solid #a8d8ff; }
QWidget#displayPanel QHeaderView::section { padding: 3px 1px; font-size: 9px; background: #353a3e; color: #cbd5dd; }
QWidget#displayPanel QLabel#displayHint { font-size: 10px; color: #bdc9cf; }
QWidget#displayPanel QTabBar::tab { padding: 5px 9px; background: #353a3e; }
QWidget#displayPanel QSplitter::handle { background: #72777a; height: 3px; }
"""
STYLE += f"""
QTreeWidget#layerTree::indicator {{ width: 20px; height: 16px; }}
QTreeWidget#layerTree::indicator:checked {{ image: url("{resource_file("assets/eye-on.svg").as_posix()}"); }}
QTreeWidget#layerTree::indicator:unchecked {{ image: url("{resource_file("assets/eye-off.svg").as_posix()}"); }}
"""


def configure_fonts(app):
    # Entry points, tools and standalone windows all use this helper. In
    # particular Qt's offscreen Windows plugin has no usable system fallback.
    # Register once per QApplication, not once per newly opened workspace.
    if sys.platform == "win32" and not app.property("viewbrdFontsRegistered"):
        fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        for name in ("segoeui.ttf", "segoeuib.ttf", "msyh.ttc", "msyhbd.ttc"):
            if (fonts / name).is_file():
                QFontDatabase.addApplicationFont(str(fonts / name))
        app.setProperty("viewbrdFontsRegistered", True)
    font = QFont()
    font.setFamilies(["Segoe UI", "Microsoft YaHei", "Noto Sans CJK SC", "sans-serif"])
    font.setPointSize(10)
    app.setFont(font)
