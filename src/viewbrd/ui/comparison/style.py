"""A separate engineering-review workspace theme, not a certification badge."""

REVIEW_STYLE = """
QMainWindow#revisionReview, QMainWindow#revisionReview QWidget {
  background: #f2f5f8; color: #21364a; font-family: 'Segoe UI','Microsoft YaHei'; font-size: 12px;
}
QMainWindow#revisionReview QLabel#reviewHeading { font-size: 20px; font-weight: 700; color: #163c58; }
QMainWindow#revisionReview QLabel#reviewSubtitle { color: #607488; }
QMainWindow#revisionReview QGroupBox { background: #ffffff; border: 1px solid #d4dee7; border-radius: 5px; margin-top: 12px; padding: 12px 8px 6px; }
QMainWindow#revisionReview QGroupBox::title { subcontrol-origin: margin; left: 12px; color: #1b4d6c; font-weight: 600; padding: 0 5px; }
QMainWindow#revisionReview QLineEdit, QMainWindow#revisionReview QComboBox, QMainWindow#revisionReview QDoubleSpinBox {
  background: #ffffff; border: 1px solid #b7c7d5; border-radius: 3px; padding: 5px; margin: 0; color: #18364c;
}
QMainWindow#revisionReview QLineEdit:focus, QMainWindow#revisionReview QComboBox:focus { border: 1px solid #197cbd; }
QMainWindow#revisionReview QPushButton { background: #ffffff; border: 1px solid #b9c9d6; border-radius: 4px; padding: 6px 10px; color: #24465e; }
QMainWindow#revisionReview QPushButton:hover { background: #e6f1f8; border-color: #4e92bb; }
QMainWindow#revisionReview QPushButton#primaryButton { background: #166d9e; color: white; border-color: #166d9e; font-weight: 600; }
QMainWindow#revisionReview QPushButton#exportButton { background: #147a59; color: white; border-color: #147a59; font-weight: 600; }
QMainWindow#revisionReview QPushButton:disabled { color: #96a7b4; background: #e8edf1; border-color: #d1dce4; }
QMainWindow#revisionReview QLabel#reviewSummary { background: #e8f0f7; border-left: 4px solid #2f7eae; padding: 7px 10px; color: #173b55; }
QMainWindow#revisionReview QLabel#reviewState { color: #735a15; background: #fff3d7; padding: 6px 10px; border-radius: 3px; }
QMainWindow#revisionReview QLabel#reviewLegend { color: #536f83; font-size: 11px; }
QMainWindow#revisionReview QTreeWidget, QMainWindow#revisionReview QTableWidget, QMainWindow#revisionReview QPlainTextEdit {
  background: #ffffff; alternate-background-color: #f1f6fa; border: 1px solid #d4dfe8; color: #233d51; selection-background-color: #d3e8f6; selection-color: #11334b;
}
QMainWindow#revisionReview QTreeWidget::item { padding: 5px 4px; }
QMainWindow#revisionReview QTreeWidget::item:selected { background: #cce6f6; color: #123c56; }
QMainWindow#revisionReview QHeaderView::section { background: #e4edf4; color: #214960; padding: 7px 5px; border: 0; border-right: 1px solid #d0dce5; font-weight: 600; }
QMainWindow#revisionReview QTabBar::tab { background: #e5ecf2; color: #4b6579; padding: 7px 12px; }
QMainWindow#revisionReview QTabBar::tab:selected { background: #ffffff; color: #155c85; border-bottom: 2px solid #197eb3; }
QMainWindow#revisionReview QSplitter::handle { background: #d0dbe4; width: 5px; height: 5px; }
QMainWindow#revisionReview QStatusBar { background: #e1eaf1; color: #3a5970; padding: 3px; }
QMainWindow#revisionReview QProgressBar { border: 1px solid #bed0de; background: #e5edf4; max-height: 10px; }
QMainWindow#revisionReview QProgressBar::chunk { background: #2587b4; }
"""
