from __future__ import annotations

from collections import Counter
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QSettings, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QIcon, QPixmap, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QDockWidget,
    QFileDialog,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QToolBar,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
    QComboBox,
    QPushButton,
    QProgressDialog,
    QColorDialog,
    QDialog,
    QGroupBox,
)

from .canvas import BoardCanvas
from .display_panel import DisplayPanel
from ..demo import demo_board
from ..domain.errors import BoardError
from ..services.board_io import save_board
from ..services.loading import BoardLoader
from ..services.queries import BoardIndex, describe_entity
from ..services.quality import quality_text
from ..services.measurement import MeasurementEngine
from ..services.measurement_worker import MeasurementWorker
from ..services.connectivity import build_connectivity, write_connectivity_svg
from ..services.exports import (
    export_components,
    export_net_objects,
    export_measurements,
    export_quality,
)
from ..runtime.resources import resource_file
from ..runtime.branding import APP_NAME
from .. import __version__
from .theme import configure_fonts, STYLE


class MainWindow(QMainWindow):
    loadFinished = Signal(bool)

    def __init__(
        self, renderer, settings=None, restore_session=True, report_errors=True
    ):
        app = QApplication.instance()
        if app is not None:
            configure_fonts(app)
        super().__init__()
        if app is not None and not app.styleSheet():
            # Initialize once for direct embedding/screenshot entry points.
            # A second copy on every window causes expensive nested Qt style
            # re-polishing when global appearance changes.
            app.setStyleSheet(STYLE)
        self.board = None
        self.settings = settings or QSettings("ViewBRD", "Viewer")
        self.restore_session = restore_session
        self.report_errors = report_errors
        self._loaded_ok = False
        self.current_file = ""
        self.loader = None
        self.progress_dialog = None
        self._closing = False
        self._pending_load = None
        self._error = ""
        self.object_search_index = []
        self.layer_defaults = {}
        self.layer_by_id = {}
        self.measure_worker = None
        self.measurements = []
        self._last_display = None
        self._display_batch = False
        self.comparison_window = None
        self.width_query_window = None
        self.setWindowTitle(f"{APP_NAME} · PCB 查看器")
        self.setWindowIcon(QIcon(str(resource_file("Cedric.ico"))))
        self.resize(1440, 900)
        self.setAcceptDrops(True)
        self.canvas = BoardCanvas(renderer)
        self.setCentralWidget(self.canvas)
        self._toolbar()
        self._panels()
        # Sync persisted annotation toggles (view menu) onto the canvas.
        self.canvas.show_pin_labels = self.pin_label_action.isChecked()
        self.canvas.show_net_labels = self.net_label_action.isChecked()
        from .editing.controller import LayoutController

        self.layout_editor = LayoutController(self)
        compare_action = self.action("版本核对（双文件）…", self.open_comparison, "Ctrl+Shift+D")
        compare_menu = self.menuBar().addMenu("版本核对")
        compare_menu.addAction(compare_action)
        self.findChild(QToolBar, "mainToolbar").addAction(compare_action)
        self.coordinates = QLabel("X 0.000   Y 0.000 mm")
        self.performance = QLabel("C++ Rasterizer")
        self.active_status = QLabel("当前层：无")
        self.statusBar().addPermanentWidget(self.active_status)
        self.statusBar().addPermanentWidget(self.coordinates)
        self.statusBar().addPermanentWidget(self.performance)
        self.canvas.selected.connect(self.inspect)
        self.canvas.measured.connect(self.show_measurement)
        self.canvas.candidatesChanged.connect(self.show_candidates)
        self.canvas.edgePairRequested.connect(self.start_edge_measurement)
        self.canvas.hoverChanged.connect(self.show_hover)
        self.canvas.edgeFirstChanged.connect(self.edge_first_changed)
        self.canvas.frameRendered.connect(
            lambda ms: self.performance.setText(f"视图绘制 · {ms:.1f} ms")
        )
        self.canvas.netRequested.connect(self.select_net)
        self.canvas.cursorMoved.connect(
            lambda x, y: self.coordinates.setText(
                f"X {self.canvas.length(x)}   Y {self.canvas.length(y)}"
            )
        )
        self.show_properties(
            [
                ("状态", "等待打开 PCB"),
                ("BRD 引擎", "项目内独立 C++ 解析器"),
                ("外部 EDA", "不需要 Cadence / KiCad"),
            ]
        )
        self.summary.setText(f"{APP_NAME}\n\n打开真实 PCB 开始查看\n不会自动加载演示板")
        self.notes.setPlainText(
            "原生 BRD 由 ViewBRD 项目内 C++ 解析代码读取；不调用 Cadence、不检查许可、不使用旧 Extracta 缓存。原板只读。"
        )
        self.units_combo.setCurrentText(self.settings.value("units", "mm"))
        if restore_session and self.settings.contains("geometry"):
            self.restoreGeometry(self.settings.value("geometry"))
        if restore_session and self.settings.contains("window_state"):
            self.restoreState(self.settings.value("window_state"))

    def open_comparison(self):
        from .comparison.window import ComparisonWindow

        if self.comparison_window is None:
            self.comparison_window = ComparisonWindow(self)
        window = self.comparison_window
        # The workspace is file-based and never silently compares unsaved Layout changes.
        if self.current_file and not window.base_path.text():
            window.base_path.setText(self.current_file)
        window.show()
        window.raise_()
        window.activateWindow()

    def open_width_query(self):
        """Open the modeless width/spacing query dialog (W)."""
        if not self.board:
            self.statusBar().showMessage("请先打开 PCB 再查询线宽/线距")
            return
        if self.width_query_window is None:
            from .width_spacing_dialog import WidthSpacingDialog

            self.width_query_window = WidthSpacingDialog(self)
        self.width_query_window.show()
        self.width_query_window.raise_()
        self.width_query_window.activateWindow()

    def action(self, label, slot, shortcut=None, checkable=False):
        action = QAction(label, self)
        action.setCheckable(checkable)
        action.triggered.connect(slot)
        if shortcut:
            action.setShortcut(shortcut)
        self.addAction(action)
        return action

    def _toolbar(self):
        toolbar = QToolBar("主工具栏")
        toolbar.setObjectName("mainToolbar")
        toolbar.setMovable(False)
        self.addToolBar(toolbar)
        brand = QLabel("  Qiao<span style='color:#64dec2'>_Layout</span>  ")
        brand.setStyleSheet("font-size:17px;font-weight:bold;padding:0 4px;")
        toolbar.addWidget(brand)
        open_action = self.action(
            "打开文件", self.choose_file, QKeySequence.StandardKey.Open
        )
        toolbar.addAction(open_action)
        toolbar.addSeparator()
        toolbar.addAction(self.action("适合窗口", self.canvas.fit, "F"))
        toolbar.addAction(self.action("＋", lambda: self.canvas.zoom(1.3), "+"))
        toolbar.addAction(self.action("－", lambda: self.canvas.zoom(1 / 1.3), "-"))
        self.measure_action = self.action("两点测量", self.set_point_mode, "M", True)
        toolbar.addAction(self.measure_action)
        self.edge_action = self.action("边缘距离", self.set_edge_mode, "D", True)
        toolbar.addAction(self.edge_action)
        self.width_query_action = self.action("线宽/线距查询…", self.open_width_query, "W")
        toolbar.addAction(self.width_query_action)
        grid = self.action("网格", self.toggle_grid, "G", True)
        grid.setChecked(True)
        toolbar.addAction(grid)
        toolbar.addAction(self.action("清除高亮", self.clear_highlight, "Ctrl+H"))
        self.highlight_action = self.action("选中 Net", self.highlight_selected, "H")
        self.bottom_action = self.action("底面视图", self.set_bottom_view, "B", True)
        toolbar.addAction(self.bottom_action)
        self.units_combo = QComboBox()
        self.units_combo.addItems(["mm", "mil"])
        self.units_combo.currentTextChanged.connect(self.set_units)
        toolbar.addWidget(self.units_combo)
        spacer = QWidget()
        from PySide6.QtWidgets import QSizePolicy

        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        toolbar.addWidget(spacer)
        badge = self.badge = QLabel(f"  VIEW / v{__version__} / 原 BRD 只读  ")
        badge.setStyleSheet("color: #64dec2;")
        toolbar.addWidget(badge)
        file_menu = self.menuBar().addMenu("文件")
        file_menu.addAction(open_action)
        file_menu.addAction(self.action("打开 Gerber 文件夹…", self.choose_gerber_folder))
        file_menu.addAction(self.action("打开合成演示板", self.open_demo))
        self.recent_menu = file_menu.addMenu("最近打开")
        self.update_recents()
        file_menu.addAction(self.action("重新导入原文件", self.reload_file, "Ctrl+R"))
        file_menu.addAction(self.action("另存为查看数据…", self.save_json))
        file_menu.addAction(self.action("导出视图 PNG…", self.save_image))
        export_menu = file_menu.addMenu("导出检查数据")
        export_menu.addAction(
            self.action("器件表 CSV…", lambda: self.export_csv("components"))
        )
        export_menu.addAction(
            self.action("网络对象 CSV…", lambda: self.export_csv("nets"))
        )
        export_menu.addAction(
            self.action("边缘测量 CSV…", lambda: self.export_csv("measurements"))
        )
        export_menu.addAction(self.action("质量报告 JSON…", self.save_quality))
        export_menu.addAction(
            self.action("全板连接图 SVG…", self.save_connectivity)
        )
        file_menu.addSeparator()
        file_menu.addAction(
            self.action("退出", self.close, QKeySequence.StandardKey.Quit)
        )
        settings_menu = self.menuBar().addMenu("设置")
        settings_menu.addAction(self.action("独立 BRD 解析引擎说明", self.parser_info))
        pick_menu = settings_menu.addMenu("选择过滤")
        self.pick_group = QActionGroup(self)
        self.pick_group.setExclusive(True)
        self.pick_mask = 31
        for label, mask in [
            ("全部对象", 31),
            ("仅焊盘 / 过孔", 16),
            ("仅走线", 8),
            ("仅器件", 2),
            ("仅铜皮", 1),
            ("仅板框 / 图形线", 4),
        ]:
            pick = self.action(
                label,
                lambda checked=False, m=mask: self.set_pick_filter(m),
                checkable=True,
            )
            self.pick_group.addAction(pick)
            pick_menu.addAction(pick)
            if mask == 31:
                pick.setChecked(True)
        view_menu = self.view_menu = self.menuBar().addMenu("视图")
        view_menu.addAction(self.highlight_action)
        view_menu.addAction(self.width_query_action)
        self.pin_label_action = self.action(
            "引脚编号标注", self.set_pin_labels, checkable=True
        )
        self.pin_label_action.setChecked(self.settings.value("pin_labels", True, type=bool))
        view_menu.addAction(self.pin_label_action)
        self.net_label_action = self.action(
            "网络名标注（焊盘/选中网络）", self.set_net_labels, checkable=True
        )
        self.net_label_action.setChecked(self.settings.value("net_labels", True, type=bool))
        view_menu.addAction(self.net_label_action)
        view_menu.addAction(
            self.action("顶面预设", lambda: self.side_preset(False), "Ctrl+1")
        )
        view_menu.addAction(
            self.action("底面预设", lambda: self.side_preset(True), "Ctrl+2")
        )
        view_menu.addAction(
            self.action("仅当前铜层", lambda: self.layer_preset("solo"), "Ctrl+3")
        )
        view_menu.addAction(self.action("查找对象", self.focus_search, "Ctrl+F"))
        view_menu.addAction(self.action("设置选中图层颜色…", self.choose_layer_color))
        view_menu.addAction(self.action("恢复默认显示", self.reset_layer_display))
        view_menu.addAction(self.action("导入质量报告", self.show_quality, "Ctrl+I"))
        self.snap_action = self.action(
            "测量吸附焊盘/过孔中心", self.toggle_snap, checkable=True
        )
        self.snap_action.setChecked(True)
        settings_menu.addAction(self.snap_action)
        help_menu = self.menuBar().addMenu("帮助")
        help_menu.addAction(self.action("开源许可与来源", self.license_info))
        help_menu.addAction(self.action("Allegro BRD 导入方法", self.export_help))
        help_menu.addAction(
            self.action(
                "操作说明",
                lambda: QMessageBox.information(
                    self,
                    "操作说明",
                    "滚轮：以光标为中心缩放\n中键 / 右键拖动 / 空格+拖动：平移\n左键：选择对象\nF：适合窗口  M：测量  G：网格  Esc：清除选择/测量\n"
                    "H：高亮选中对象网络  B：底面镜像\n"
                    "引脚编号标注默认开启（焊盘放大后显示）；点击走线或高亮网络时沿线显示网络名；两者均可在视图菜单开关。\n"
                    "网络双击：定位整条网络；图层双击：仅显示该铜层\n"
                    "D：边缘距离；点击对象，Tab 切换重叠候选，Enter 确认 A/B。\n"
                    "W：线宽/线距查询；选铜层和线宽档位（或输入 5.5mil 等目标值），"
                    "匹配走线画布高亮定位；线距按目标值查对象对。\n"
                    "Ctrl+I：质量报告；文件菜单导出器件/Net/测量 CSV。\n"
                    "文件菜单「全板连接图 SVG」：按焊盘网络自动重建连接图，非原原理图。\n"
                    "测量默认吸附焊盘/过孔中心，Alt 临时关闭。不是铜边精确间距。\n原板只读，未实现 DRC/DFM 判定。",
                ),
            )
        )

    def _panels(self):
        left = self.visibility_dock = QDockWidget("Visibility · 显示控制", self)
        left.setObjectName("design_explorer")
        left.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable)
        tabs = self.explorer_tabs = QTabWidget()
        self.display_panel = DisplayPanel()
        for name in (
            "layers",
            "active_layer",
            "layer_search",
            "layer_opacity",
            "layer_opacity_label",
            "pour_combo",
            "opacity",
        ):
            setattr(self, name, getattr(self.display_panel, name))
        self.active_layer.addItem("当前铜层：无", "")
        self.active_layer.currentIndexChanged.connect(self.change_active_layer)
        self.layers.itemChanged.connect(self.change_layer)
        self.layers.currentItemChanged.connect(self.update_layer_controls)
        self.layers.itemClicked.connect(self.select_display_layer)
        self.layers.soloRequested.connect(self.solo_layer)
        self.layers.itemDoubleClicked.connect(
            lambda item, col: self.solo_layer(item.data(0, Qt.ItemDataRole.UserRole))
        )
        self.layer_opacity.valueChanged.connect(self.change_layer_opacity)
        self.pour_combo.currentIndexChanged.connect(self.change_pours)
        self.opacity.valueChanged.connect(self.change_pours)
        self.display_panel.presetRequested.connect(self.display_preset)
        self.display_panel.masksChanged.connect(self.apply_object_masks)
        self.display_panel.colorRequested.connect(self.choose_layer_color)
        self.display_panel.resetRequested.connect(self.reset_layer_display)
        tabs.addTab(self.display_panel, "显示")
        net_page = QWidget()
        net_layout = QVBoxLayout(net_page)
        net_layout.setContentsMargins(0, 0, 0, 0)
        self.net_search = QLineEdit()
        self.net_search.setPlaceholderText("搜索 Net 名称…")
        self.nets = QListWidget()
        self.net_search.textChanged.connect(self.filter_nets)
        self.nets.currentItemChanged.connect(self.highlight_net)
        self.nets.itemDoubleClicked.connect(lambda item: self.fit_net(item.text()))
        net_layout.addWidget(self.net_search)
        net_layout.addWidget(self.nets)
        tabs.addTab(net_page, "网络")
        component_page = QWidget()
        component_layout = QVBoxLayout(component_page)
        component_layout.setContentsMargins(0, 0, 0, 0)
        self.component_search = QLineEdit()
        self.component_search.setPlaceholderText("搜索位号 / 封装…")
        self.component_search.textChanged.connect(self.filter_components)
        component_layout.addWidget(self.component_search)
        self.components = QTreeWidget()
        self.components.setHeaderLabels(["位号", "封装"])
        self.components.setRootIsDecorated(False)
        self.components.header().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )
        self.components.itemClicked.connect(self.locate_component)
        component_layout.addWidget(self.components)
        tabs.addTab(component_page, "器件")
        objects_page = QWidget()
        object_layout = QVBoxLayout(objects_page)
        object_layout.setContentsMargins(0, 0, 0, 0)
        self.object_search = QLineEdit()
        self.object_search.setPlaceholderText("查找位号、引脚、Net、对象 ID…")
        self.object_kind = QComboBox()
        for text, key in [
            ("全部类型", ""),
            ("焊盘", "pad"),
            ("过孔", "via"),
            ("走线", "track"),
            ("铜皮", "polygon"),
            ("器件", "component"),
            ("板框", "outline"),
        ]:
            self.object_kind.addItem(text, key)
        self.object_search_timer = QTimer(self)
        self.object_search_timer.setSingleShot(True)
        self.object_search_timer.setInterval(150)
        self.object_search_timer.timeout.connect(self.find_objects)
        self.object_search.textChanged.connect(lambda: self.object_search_timer.start())
        self.object_kind.currentIndexChanged.connect(self.find_objects)
        self.object_results = QTreeWidget()
        self.object_results.setHeaderLabels(["对象", "网络", "层"])
        self.object_results.setRootIsDecorated(False)
        self.object_results.itemClicked.connect(
            lambda item, col: self.locate_index(item.data(0, Qt.ItemDataRole.UserRole))
        )
        self.object_count = QLabel("输入关键词进行查找")
        for widget in (
            self.object_search,
            self.object_kind,
            self.object_results,
            self.object_count,
        ):
            object_layout.addWidget(widget)
        tabs.addTab(objects_page, "查找")
        left.setWidget(tabs)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, left)
        right = self.inspector_dock = QDockWidget("Find / Inspector · 查找与属性", self)
        right.setObjectName("inspector")
        right.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable)
        panel = QWidget()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(6, 6, 6, 6)
        find_group = QGroupBox("Find · 拾取过滤（不隐藏对象）")
        find_layout = QVBoxLayout(find_group)
        find_layout.setContentsMargins(6, 8, 6, 6)
        self.pick_combo = QComboBox()
        for action in self.pick_group.actions():
            self.pick_combo.addItem(action.text())
        self.pick_combo.currentIndexChanged.connect(
            lambda index: self.pick_group.actions()[index].trigger()
        )
        self.pick_combo.setToolTip(
            "只影响鼠标拾取和预选；左侧显示控制影响绘制、拾取和吸附"
        )
        find_layout.addWidget(self.pick_combo)
        find_button = QPushButton("按位号 / 引脚 / Net 查找…  Ctrl+F")
        find_button.clicked.connect(self.focus_search)
        find_layout.addWidget(find_button)
        layout.addWidget(find_group)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        self.summary.setStyleSheet("padding: 8px; background: #343a40; color: #d5dfe6;")
        self.properties = QTableWidget(0, 2)
        self.properties.setHorizontalHeaderLabels(["属性", "值"])
        self.properties.verticalHeader().hide()
        self.properties.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.properties.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self.properties.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
        self.properties.addAction(
            self.action("复制属性", self.copy_properties, "Ctrl+C")
        )
        self.properties.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        self.properties.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self.notes = QPlainTextEdit()
        self.notes.setReadOnly(True)
        self.notes.setMaximumHeight(210)
        self.candidates = QTreeWidget()
        self.candidates.setHeaderLabels(["重叠候选 · Tab 切换", "层 / Net"])
        self.candidates.setRootIsDecorated(False)
        self.candidates.setMaximumHeight(160)
        self.candidates.hide()
        self.candidates.itemClicked.connect(
            lambda item, col: self.canvas.choose_candidate(
                item.data(0, Qt.ItemDataRole.UserRole)
            )
        )
        self.confirm_edge = QPushButton("确认测量对象（Enter）")
        self.confirm_edge.clicked.connect(self.canvas.use_edge_candidate)
        self.confirm_edge.hide()
        self.edge_summary = QLabel()
        self.edge_summary.setWordWrap(True)
        self.edge_summary.setTextFormat(Qt.TextFormat.PlainText)
        self.edge_summary.setStyleSheet("color:#ffda79;background:#223244;padding:8px;")
        self.edge_summary.hide()
        self.quality_label = QLabel("导入质量：等待文件")
        self.quality_label.setWordWrap(True)
        quality_button = QPushButton("查看导入质量报告")
        quality_button.clicked.connect(self.show_quality)
        layout.addWidget(self.summary)
        layout.addWidget(self.edge_summary)
        layout.addWidget(self.properties, 1)
        layout.addWidget(self.candidates)
        layout.addWidget(self.confirm_edge)
        layout.addWidget(self.quality_label)
        layout.addWidget(quality_button)
        layout.addWidget(QLabel("IMPORT NOTES · 导入说明"))
        layout.addWidget(self.notes)
        right.setWidget(panel)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, right)
        self.resizeDocks([left, right], [380, 280], Qt.Orientation.Horizontal)
        self.view_menu.addSeparator()
        for dock in (left, right):
            self.view_menu.addAction(dock.toggleViewAction())
        self.view_menu.addAction(self.action("恢复工作区布局", self.reset_workspace))

    def reset_workspace(self):
        for dock in (self.visibility_dock, self.inspector_dock):
            dock.show()
        self.resizeDocks(
            [self.visibility_dock, self.inspector_dock],
            [380, 280],
            Qt.Orientation.Horizontal,
        )
        self.explorer_tabs.setCurrentIndex(0)

    def display_snapshot(self):
        renderer = self.canvas.renderer
        return (
            {
                lid: bool(renderer.visible[index])
                for lid, index in renderer.layer_ids.items()
            },
            dict(renderer.layer_masks),
        )

    def remember_display(self):
        if self.board and not self._display_batch:
            self._last_display = self.display_snapshot()
            self.display_panel.last_button.setEnabled(True)

    def restore_last_display(self):
        if not self.board or self._last_display is None:
            return
        previous, self._last_display = self._last_display, self.display_snapshot()
        visible, masks = previous
        self.layers.blockSignals(True)
        for index, layer in enumerate(self.board.layers):
            layer.visible = visible[layer.id]
            self.canvas.renderer.set_layer(layer.id, layer.visible)
            self.layers.topLevelItem(index).setCheckState(
                0, Qt.CheckState.Checked if layer.visible else Qt.CheckState.Unchecked
            )
            self.canvas.renderer.set_layer_kinds(layer.id, masks[layer.id])
        self.layers.blockSignals(False)
        self.display_panel.masks = dict(masks)
        self.display_panel.sync_matrix()
        self.canvas.selection = -1
        self.canvas.reset_candidates()
        self.inspect(-1)
        self.canvas.invalidate()
        self.statusBar().showMessage(
            "已恢复上一次的图层及对象显示开关（再次点击可切回）"
        )

    def set_board(self, board, prepared_renderer=None, fit=True):
        self.canvas.set_board(board, prepared_renderer, fit=fit)
        if prepared_renderer is None:
            self.current_file = ""
        self.board = board
        self._last_display = None
        self.set_point_mode(False)
        self.set_edge_mode(False)
        self.measure_action.setChecked(False)
        self.edge_action.setChecked(False)
        self.bottom_action.setChecked(False)
        self.set_bottom_view(False)
        self.layer_by_id = {layer.id: layer for layer in board.layers}
        self.layer_defaults = {
            layer.id: (layer.visible, layer.color) for layer in board.layers
        }
        if self.measure_worker:
            self.measure_worker.requestInterruption()
        self.measurements = []
        self.edge_summary.hide()
        if self.width_query_window is not None:
            self.width_query_window.bind_board()
        self.measure_engine = MeasurementEngine(board)
        self.layers.blockSignals(True)
        self.active_layer.blockSignals(True)
        self.active_layer.clear()
        self.active_layer.addItem("当前铜层：无", "")
        self.layers.clear()
        counts = Counter(obj.layer for obj in board.objects)
        for layer in board.layers:
            item = QTreeWidgetItem([layer.name, str(counts[layer.id])])
            item.setData(0, Qt.ItemDataRole.UserRole, layer.id)
            item.setToolTip(0, layer.name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(
                0, Qt.CheckState.Checked if layer.visible else Qt.CheckState.Unchecked
            )
            item.setForeground(0, QColor(layer.color))
            self.layers.addTopLevelItem(item)
            if layer.kind == "copper":
                self.active_layer.addItem(layer.name, layer.id)
        self.display_panel.bind_board(board)
        self.active_status.setText("当前层：无")
        self.layers.blockSignals(False)
        self.update_layer_controls(self.layers.currentItem())
        self.filter_layers(self.layer_search.text())
        self.active_layer.blockSignals(False)
        if str(board.import_report.get("origin", "")).startswith("gerber-rs274x"):
            # Gerber copper is the image itself: render it solid, not a faint
            # 25% pour, so artwork reads clearly like the layered BRD view.
            self.pour_combo.blockSignals(True)
            self.pour_combo.setCurrentIndex(0)
            self.pour_combo.blockSignals(False)
            self.opacity.blockSignals(True)
            self.opacity.setValue(100)
            self.opacity.blockSignals(False)
        self.canvas.renderer.set_style(
            pour_mode=self.pour_combo.currentIndex(), opacity=self.opacity.value() / 100
        )
        self.canvas.renderer.set_pick_filter(self.pick_mask)
        self.nets.blockSignals(True)
        self.nets.clear()
        for net in board.nets:
            item = QListWidgetItem(net)
            self.nets.addItem(item)
        self.nets.blockSignals(False)
        self.filter_nets(self.net_search.text())
        self.components.clear()
        self.board_index = BoardIndex(board)
        self.net_indices = self.board_index.net_indices
        self.object_search_index = self.board_index.search_text
        self.bounds_cache = [None] * len(board.objects)
        for idx, obj in enumerate(board.objects):
            if obj.kind == "component":
                item = QTreeWidgetItem([obj.refdes, obj.package])
                item.setData(0, Qt.ItemDataRole.UserRole, idx)
                self.components.addTopLevelItem(item)
        self.components.sortItems(0, Qt.SortOrder.AscendingOrder)
        self.filter_components(self.component_search.text())
        self.find_objects()
        a, b, c, d = board.bounds()
        self.summary.setText(
            f"{board.name}\n\n{c - a:.2f} × {d - b:.2f} mm\n"
            f"{sum(l.kind == 'copper' for l in board.layers)} copper layers · {len(board.objects):,} objects\n"
            f"{len(board.components)} components  ·  {len(board.nets)} nets"
        )
        self.notes.setPlainText(
            "来源：" + board.source + "\n\n" + "\n".join(board.warnings)
        )
        issues = board.import_report.get("issues", [])
        self.quality_label.setText(
            f"导入质量：{len(issues)} 类适配事件，{len(board.warnings)} 条说明\n未完成制造级验证 · Ctrl+I 查看"
        )
        self.quality_label.setStyleSheet("color:#ffd773;padding:4px;")
        self.setWindowTitle(f"{APP_NAME} · {board.name}")
        self.inspect(-1)
        self.statusBar().showMessage("只读查看 · 滚轮缩放 / 中键或右键平移 / 左键选择")
        self.layout_editor.bind(
            board, getattr(prepared_renderer, "edit_document", None)
        )

    def _fit_on_open(self, board):
        # Re-opening Gerber artwork over an existing board keeps the current
        # viewport, so comparing layers of the same board at a zoomed-in region
        # is not reset to the whole panel on every load. First load still fits.
        if (
            board.import_report.get("origin") == "gerber-rs274x"
            and self.board is not None
        ):
            return False
        return True

    def open_file(self, path):
        """Synchronous API for scripts/tests; the interactive UI uses start_open."""
        if self.layout_editor.native_worker:
            return False
        if not self.layout_editor.confirm_discard():
            return False
        try:
            document = self.layout_editor.registry.load(path, native_brd=True)
            board = document.to_board()
            self.set_board(board, fit=self._fit_on_open(board))
            self.layout_editor.bind(self.board, document)
            self.remember_file(path)
        except (BoardError, OSError, RuntimeError) as exc:
            QMessageBox.warning(self, "无法打开 PCB", str(exc))
            return False
        return True

    def open_demo(self):
        if self.layout_editor.confirm_discard():
            self.set_board(demo_board())

    def start_open(self, path, refresh=False):
        if self.layout_editor.native_worker:
            self.statusBar().showMessage("正在验证原生 BRD 保存，请等待或取消后再打开文件")
            return
        if self.measure_worker:
            self.statusBar().showMessage("正在测量，请等待结束后再加载文件")
            return
        if not self.layout_editor.confirm_discard():
            return
        self.layout_editor.set_enabled(False)
        if self.loader is not None:
            self._pending_load = (path, refresh)
            self.loader.requestInterruption()
            return
        self._error = ""
        self._loaded_ok = False
        self.progress_dialog = QProgressDialog("正在读取 PCB…", "取消", 0, 0, self)
        self.progress_dialog.setWindowTitle("打开 PCB")
        self.progress_dialog.setWindowModality(Qt.WindowModality.WindowModal)
        self.progress_dialog.setMinimumDuration(0)
        self.loader = BoardLoader(
            path, refresh=refresh, parent=self, registry=self.layout_editor.registry
        )
        loader = self.loader
        self.progress_dialog.canceled.connect(loader.requestInterruption)
        loader.progress.connect(self.progress_dialog.setLabelText)
        loader.ready.connect(
            lambda board, renderer: self.finish_open(path, board, renderer)
        )
        loader.failed.connect(self.load_failed)
        loader.cancelled.connect(
            lambda: self.statusBar().showMessage("导入已取消，原视图保留")
        )
        loader.finished.connect(self.loader_done)
        loader.start()

    def finish_open(self, path, board, renderer):
        if self._closing or self.loader.isInterruptionRequested():
            renderer.close()
            return
        try:
            self.set_board(board, renderer, fit=self._fit_on_open(board))
            self.remember_file(path)
            self._loaded_ok = True
        except Exception as exc:
            self.load_failed(str(exc))

    def load_failed(self, message):
        self._error = message
        self.statusBar().showMessage("导入失败，原视图保留")

    def loader_done(self):
        if self.progress_dialog:
            self.progress_dialog.close()
            self.progress_dialog.deleteLater()
        self.progress_dialog = None
        loader, self.loader = self.loader, None
        loader.deleteLater()
        if self._closing:
            self.close()
            return
        if self._pending_load:
            path, refresh = self._pending_load
            self._pending_load = None
            self.start_open(path, refresh)
        else:
            self.loadFinished.emit(self._loaded_ok)
            if self._error and self.report_errors:
                QMessageBox.warning(self, "无法打开 PCB", self._error)

    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "打开 PCB",
            self.settings.value("last_directory", ""),
            "PCB / 布局工程 (*.brd *.evpcb *.pcb.json *.json *.kicad_pcb);;"
            "Gerber 光绘 (*.gbr *.ger *.pho *.art *.gtl *.gbl *.gts *.gbs *.gto *.gbo *.gtp *.gbp *.gml *.drl);;"
            "所有文件 (*)",
        )
        if path:
            self.start_open(path)

    def choose_gerber_folder(self):
        folder = QFileDialog.getExistingDirectory(
            self,
            "打开 Gerber 文件夹（合并为多图层）",
            self.settings.value("last_directory", ""),
        )
        if folder:
            self.settings.setValue("last_directory", folder)
            self.start_open(folder)

    def change_layer(self, item, column):
        if not self.board or column != 0:
            return
        lid = item.data(0, Qt.ItemDataRole.UserRole)
        visible = item.checkState(0) == Qt.CheckState.Checked
        if visible == bool(
            self.canvas.renderer.visible[self.canvas.renderer.layer_ids[lid]]
        ):
            return  # Text/color/icon changes are not visibility operations.
        self.remember_display()
        self.canvas.renderer.set_layer(lid, visible)
        self.layer_by_id[lid].visible = visible
        if (
            self.canvas.selection >= 0
            and self.board.objects[self.canvas.selection].layer == lid
            and not visible
        ):
            self.canvas.selection = -1
            self.inspect(-1)
        self.canvas.invalidate()
        self.canvas.reset_candidates()

    def select_display_layer(self, item, column):
        lid = item.data(0, Qt.ItemDataRole.UserRole)
        index = self.active_layer.findData(lid)
        self.active_layer.blockSignals(True)
        self.active_layer.setCurrentIndex(max(index, 0))
        self.active_layer.blockSignals(False)
        self.canvas.renderer.set_style(active_layer=lid if index >= 0 else "")
        self.active_status.setText(f"当前层：{item.toolTip(0)}")
        self.canvas.reset_candidates()
        self.canvas.invalidate()

    def update_layer_controls(self, item, previous=None):
        self.layer_opacity.blockSignals(True)
        self.layer_opacity.setEnabled(bool(item and self.board))
        value = (
            round(
                self.canvas.renderer.layer_opacity[
                    item.data(0, Qt.ItemDataRole.UserRole)
                ]
                * 100
            )
            if item and self.board
            else 100
        )
        self.layer_opacity.setValue(value)
        self.layer_opacity_label.setText(f"{value}%" if item and self.board else "—")
        self.layer_opacity.blockSignals(False)

    def change_layer_opacity(self, value):
        item = self.layers.currentItem()
        if not self.board or item is None:
            return
        lid = item.data(0, Qt.ItemDataRole.UserRole)
        self.canvas.renderer.set_layer_opacity(lid, value / 100)
        self.layer_opacity_label.setText(f"{value}%")
        if (
            value == 0
            and self.canvas.selection >= 0
            and self.board.objects[self.canvas.selection].layer == lid
        ):
            self.canvas.selection = -1
            self.inspect(-1)
        self.canvas.reset_candidates()
        self.canvas.invalidate()

    def reset_layer_display(self):
        if not self.board:
            return
        self.remember_display()
        self._display_batch = True
        try:
            self._reset_layer_display()
        finally:
            self._display_batch = False

    def _reset_layer_display(self):
        self.layers.blockSignals(True)
        for i in range(self.layers.topLevelItemCount()):
            item = self.layers.topLevelItem(i)
            lid = item.data(0, Qt.ItemDataRole.UserRole)
            layer = self.board.layers[self.canvas.renderer.layer_ids[lid]]
            layer.visible, layer.color = self.layer_defaults[lid]
            item.setCheckState(
                0, Qt.CheckState.Checked if layer.visible else Qt.CheckState.Unchecked
            )
            item.setForeground(0, QColor(layer.color))
            swatch = QPixmap(12, 12)
            swatch.fill(QColor(layer.color))
            item.setIcon(0, QIcon(swatch))
            self.canvas.renderer.set_layer(lid, layer.visible)
            self.canvas.renderer.recolor(lid, layer.color)
            self.canvas.renderer.set_layer_opacity(lid, 1.0)
        self.layers.blockSignals(False)
        self.active_layer.setCurrentIndex(0)
        self.canvas.renderer.set_style(active_layer="")
        self.pour_combo.setCurrentIndex(0)
        self.opacity.setValue(25)
        self.change_pours()
        self.bottom_action.setChecked(False)
        self.set_bottom_view(False)
        self.clear_highlight()
        self.layer_search.clear()
        self.display_panel.reset_masks()
        self.display_panel.refresh_colors()
        self.canvas.selection = -1
        self.canvas.reset_candidates()
        self.inspect(-1)
        self.update_layer_controls(self.layers.currentItem())
        self.canvas.invalidate()
        self.statusBar().showMessage("已恢复此板导入时的图层显示和颜色")

    def change_active_layer(self):
        lid = self.active_layer.currentData() or ""
        self.canvas.renderer.set_style(active_layer=lid)
        self.active_status.setText(
            f"当前层：{self.active_layer.currentText() if lid else '无'}"
        )
        if lid:
            for i in range(self.layers.topLevelItemCount()):
                item = self.layers.topLevelItem(i)
                if item.data(0, Qt.ItemDataRole.UserRole) == lid:
                    self.layers.setCurrentItem(item)
                    item.setCheckState(0, Qt.CheckState.Checked)
        self.canvas.invalidate()
        self.canvas.reset_candidates()

    def layer_preset(self, mode):
        if not self.board:
            return
        copper = [layer.id for layer in self.board.layers if layer.kind == "copper"]
        outer = set(copper[:1] + copper[-1:])
        lid = self.active_layer.currentData() or ""
        if mode == "solo" and not lid:
            item = self.layers.currentItem()
            if item:
                lid = item.data(0, Qt.ItemDataRole.UserRole)
            else:
                return
        self.remember_display()
        self.layers.blockSignals(True)
        for i in range(self.layers.topLevelItemCount()):
            item = self.layers.topLevelItem(i)
            layer_id = item.data(0, Qt.ItemDataRole.UserRole)
            layer = self.layer_by_id[layer_id]
            show = (
                mode == "all"
                or (mode == "solo" and (layer_id == lid or layer.kind == "outline"))
                or (mode == "outer" and (layer_id in outer or layer.kind == "outline"))
                or (
                    mode == "inner"
                    and (
                        layer.kind == "copper"
                        and layer_id not in outer
                        or layer.kind == "outline"
                    )
                )
            )
            item.setCheckState(
                0, Qt.CheckState.Checked if show else Qt.CheckState.Unchecked
            )
            layer.visible = show
            self.canvas.renderer.set_layer(layer_id, show)
        self.layers.blockSignals(False)
        self.canvas.selection = -1
        self.canvas.reset_candidates()
        self.inspect(-1)
        self.canvas.invalidate()

    def solo_layer(self, lid):
        if not self.board:
            return
        self.remember_display()
        self._display_batch = True
        try:
            self._solo_layer(lid)
        finally:
            self._display_batch = False

    def _solo_layer(self, lid):
        index = self.active_layer.findData(lid)
        self.active_layer.setCurrentIndex(index if index >= 0 else 0)
        self.layers.setCurrentItem(
            next(
                (
                    self.layers.topLevelItem(i)
                    for i in range(self.layers.topLevelItemCount())
                    if self.layers.topLevelItem(i).data(0, Qt.ItemDataRole.UserRole)
                    == lid
                ),
                None,
            )
        )
        self.layer_preset("solo")

    def side_preset(self, bottom):
        if not self.board:
            return
        self.remember_display()
        self.bottom_action.setChecked(bottom)
        self.set_bottom_view(bottom)
        copper = [l for l in self.board.layers if l.kind == "copper"]
        target = copper[-1].id if bottom and copper else copper[0].id if copper else ""
        self.layers.blockSignals(True)
        for i in range(self.layers.topLevelItemCount()):
            item = self.layers.topLevelItem(i)
            lid = item.data(0, Qt.ItemDataRole.UserRole)
            layer = self.layer_by_id[lid]
            technical = (
                layer.kind in ("silk", "component")
                or "SILKSCREEN" in lid
                or "SilkS" in lid
            )
            side_match = (
                ("BOTTOM" in lid or lid.startswith("B."))
                if bottom
                else ("TOP" in lid or lid.startswith("F."))
            )
            show = (
                layer.kind == "outline" or lid == target or (technical and side_match)
            )
            layer.visible = show
            item.setCheckState(
                0, Qt.CheckState.Checked if show else Qt.CheckState.Unchecked
            )
            self.canvas.renderer.set_layer(lid, show)
        self.layers.blockSignals(False)
        self.active_layer.setCurrentIndex(max(0, self.active_layer.findData(target)))
        self.canvas.selection = -1
        self.canvas.reset_candidates()
        self.inspect(-1)
        self.canvas.invalidate()

    def filter_layers(self, text):
        self.display_panel.filter_rows()

    def display_preset(self, mode):
        if mode == "last":
            self.restore_last_display()
        elif mode in ("all", "none"):
            if not self.board:
                return
            self.remember_display()
            self._display_batch = True
            try:
                self.layer_preset(mode)
                from ..services.display import ALL_TYPES

                self.display_panel.masks = {
                    layer.id: ALL_TYPES if mode == "all" else 0
                    for layer in self.board.layers
                }
                self.display_panel.publish()
            finally:
                self._display_batch = False
        elif mode.startswith("layers-"):
            self.layer_preset(mode.removeprefix("layers-"))
        elif mode == "default":
            self.reset_layer_display()
        elif mode in ("top", "bottom"):
            self.side_preset(mode == "bottom")
        else:
            self.layer_preset(mode)

    def apply_object_masks(self, masks):
        if not self.board:
            return
        self.remember_display()
        for lid, mask in masks.items():
            self.canvas.renderer.set_layer_kinds(lid, mask)
        selection = self.canvas.selection
        if selection >= 0 and not self.canvas.renderer.object_visible(
            self.board.objects[selection]
        ):
            self.canvas.selection = -1
            self.inspect(-1)
        self.canvas.reset_candidates()
        self.canvas.invalidate()

    def focus_search(self):
        self.visibility_dock.show()
        self.explorer_tabs.setCurrentIndex(3)
        self.object_search.setFocus()
        self.object_search.selectAll()

    def choose_layer_color(self):
        if not self.board:
            return
        item = self.layers.currentItem()
        if item is None:
            self.statusBar().showMessage("先在图层列表选中图层")
            return
        lid = item.data(0, Qt.ItemDataRole.UserRole)
        layer = self.layer_by_id[lid]
        color = QColorDialog.getColor(
            QColor(layer.color), self, f"设置 {layer.name} 颜色"
        )
        if not color.isValid():
            return
        layer.color = color.name()
        item.setForeground(0, color)
        swatch = QPixmap(12, 12)
        swatch.fill(color)
        item.setIcon(0, QIcon(swatch))
        self.canvas.renderer.recolor(lid, layer.color)
        self.display_panel.refresh_colors()
        self.canvas.invalidate()

    def change_pours(self, *args):
        self.canvas.renderer.set_style(
            pour_mode=self.pour_combo.currentIndex(), opacity=self.opacity.value() / 100
        )
        self.canvas.invalidate()
        self.canvas.reset_candidates()

    def set_bottom_view(self, enabled):
        self.canvas.bottom_view = enabled
        self.canvas.reset_candidates()
        self.canvas.invalidate()

    def set_units(self, units):
        self.canvas.units = units
        self.settings.setValue("units", units)
        if hasattr(self, "properties"):
            if self.canvas.edge_result:
                self.present_edge_result(self.canvas.edge_result)
            else:
                self.inspect(self.canvas.selection)
        self.canvas.update()

    def toggle_snap(self, checked):
        self.canvas.snap_enabled = checked
        self.canvas.update()

    def set_pin_labels(self, checked):
        self.canvas.show_pin_labels = bool(checked)
        self.settings.setValue("pin_labels", bool(checked))
        self.canvas.update()

    def set_net_labels(self, checked):
        self.canvas.show_net_labels = bool(checked)
        self.settings.setValue("net_labels", bool(checked))
        self.canvas.update()

    def set_pick_filter(self, mask):
        self.pick_mask = mask
        self.canvas.renderer.set_pick_filter(mask)
        masks = [31, 16, 8, 2, 1, 4]
        index = masks.index(mask)
        self.pick_group.actions()[index].setChecked(True)
        if hasattr(self, "pick_combo"):
            self.pick_combo.blockSignals(True)
            self.pick_combo.setCurrentIndex(index)
            self.pick_combo.blockSignals(False)
        self.canvas.reset_candidates()
        self.statusBar().showMessage("选择过滤已更新（设置菜单可恢复全部对象）")

    def toggle_grid(self, checked):
        self.canvas.grid = checked
        self.canvas.update()

    def filter_nets(self, text):
        for i in range(self.nets.count()):
            item = self.nets.item(i)
            item.setHidden(text.casefold() not in item.text().casefold())

    def highlight_net(self, item, previous=None):
        self.canvas.net = item.text() if item else ""
        self.canvas.update()
        if item and self.board:
            count = len(self.net_indices.get(item.text(), []))
            self.statusBar().showMessage(
                f"NET {item.text()} · {count} 个对象（包括隐藏图层）"
            )

    def clear_highlight(self):
        self.nets.setCurrentRow(-1)
        self.canvas.net = ""
        self.canvas.query_indices = []
        self.canvas.query_pair = None
        self.canvas.update()

    def locate_component(self, item, column):
        index = item.data(0, Qt.ItemDataRole.UserRole)
        self.locate_index(index)

    def locate_index(self, index):
        obj = self.board.objects[index]
        lid = obj.layer
        from ..services.display import TYPE_BITS

        if not self.display_panel.masks[lid] & TYPE_BITS[obj.kind]:
            self.display_panel.masks[lid] |= TYPE_BITS[obj.kind]
            self.display_panel.publish()
        if self.canvas.renderer.layer_opacity[lid] == 0:
            self.canvas.renderer.set_layer_opacity(lid, 1.0)
            self.canvas.invalidate()
            self.update_layer_controls(self.layers.currentItem())
        for i in range(self.layers.topLevelItemCount()):
            layer_item = self.layers.topLevelItem(i)
            if layer_item.data(0, Qt.ItemDataRole.UserRole) == lid:
                layer_item.setCheckState(0, Qt.CheckState.Checked)
        self.canvas.focus_bounds(obj.bounds(), 3)
        self.canvas.selection = index
        self.inspect(index)
        self.canvas.update()

    def filter_components(self, text):
        for i in range(self.components.topLevelItemCount()):
            item = self.components.topLevelItem(i)
            item.setHidden(
                text.casefold() not in (item.text(0) + " " + item.text(1)).casefold()
            )

    def find_objects(self):
        self.object_results.clear()
        if not self.board:
            return
        kind = self.object_kind.currentData()
        indices, count = self.board_index.search(
            self.object_search.text(), kind, limit=500
        )
        for i in indices:
            obj = self.board.objects[i]
            name = f"{obj.refdes}.{obj.pin}" if obj.pin else obj.refdes or obj.id
            item = QTreeWidgetItem([f"{name} · {obj.kind}", obj.net, obj.layer])
            item.setData(0, Qt.ItemDataRole.UserRole, i)
            self.object_results.addTopLevelItem(item)
        self.object_count.setText(f"匹配 {count:,} 项 · 显示前 {min(count, 500)} 项")

    def select_net(self, name):
        matches = self.nets.findItems(name, Qt.MatchFlag.MatchExactly)
        if matches:
            self.net_search.clear()
            self.nets.setCurrentItem(matches[0])
            self.explorer_tabs.setCurrentIndex(1)

    def highlight_selected(self):
        if self.board and self.canvas.selection >= 0:
            self.select_net(self.board.objects[self.canvas.selection].net)

    def fit_net(self, name):
        if not self.board:
            return
        indices = self.net_indices.get(name, [])
        visible = [
            i
            for i in indices
            if self.canvas.renderer.object_visible(self.board.objects[i])
        ]
        if not visible:
            self.statusBar().showMessage("该网络对象都在隐藏图层，请打开相应图层")
            return
        boxes = []
        for i in visible:
            if self.bounds_cache[i] is None:
                self.bounds_cache[i] = self.board.objects[i].bounds()
            boxes.append(self.bounds_cache[i])
        self.canvas.focus_bounds(
            (
                min(b[0] for b in boxes),
                min(b[1] for b in boxes),
                max(b[2] for b in boxes),
                max(b[3] for b in boxes),
            )
        )

    def show_properties(self, rows):
        self.properties.setRowCount(len(rows))
        for row, (key, value) in enumerate(rows):
            self.properties.setItem(row, 0, QTableWidgetItem(str(key)))
            self.properties.setItem(row, 1, QTableWidgetItem(str(value)))
        self.properties.resizeRowsToContents()

    def inspect(self, index):
        if index < 0 or not self.board:
            self.show_properties(
                [
                    ("选择", "点击焊盘、过孔、走线或器件"),
                    ("单位", self.canvas.units),
                    ("编辑", "Layout 菜单 / Ctrl+E；原 BRD 只读"),
                ]
            )
            return
        obj = self.board.objects[index]
        self.show_properties(describe_entity(obj, self.canvas.units))
        for row in range(self.candidates.topLevelItemCount()):
            item = self.candidates.topLevelItem(row)
            if item.data(0, Qt.ItemDataRole.UserRole) == index:
                self.candidates.setCurrentItem(item)
                break

    def show_candidates(self, indices):
        self.candidates.clear()
        self.candidates.setVisible(bool(indices))
        self.candidates.setMaximumHeight(115)
        if not self.board:
            return
        for index in indices:
            obj = self.board.objects[index]
            name = f"{obj.refdes}.{obj.pin}" if obj.pin else obj.refdes or obj.id
            item = QTreeWidgetItem(
                [f"{name} · {obj.kind}", f"{obj.layer} · {obj.net or '—'}"]
            )
            item.setData(0, Qt.ItemDataRole.UserRole, index)
            item.setToolTip(0, f"{obj.id}\n{obj.kind}\n{obj.layer}\n{obj.net}")
            self.candidates.addTopLevelItem(item)

    def show_hover(self, index):
        if index < 0 or not self.board:
            return
        obj = self.board.objects[index]
        self.statusBar().showMessage(
            f"预选 {obj.kind} · {obj.refdes}.{obj.pin} · {obj.layer} · {obj.net or '无网络'}"
        )

    def set_point_mode(self, enabled):
        if enabled:
            self.layout_editor.set_enabled(False)
        if enabled:
            self.edge_action.setChecked(False)
            self.canvas.set_edge_mode(False)
            self.confirm_edge.hide()
            self.edge_summary.hide()
        self.canvas.set_measure(enabled)

    def set_edge_mode(self, enabled):
        if enabled:
            self.layout_editor.set_enabled(False)
        if enabled:
            self.measure_action.setChecked(False)
        self.canvas.set_edge_mode(enabled)
        self.confirm_edge.setVisible(enabled)
        self.edge_summary.setVisible(enabled)
        if enabled:
            self.edge_summary.setText(
                "A：待确认 → B：待确认\n二维导入几何距离 · 非 DRC"
            )
        if enabled:
            self.statusBar().showMessage(
                "点击对象，Tab 选择重叠候选，Enter 确认 A；再选 B 并确认。"
            )

    def start_edge_measurement(self, first, second):
        if self.measure_worker or not self.board:
            return
        self.statusBar().showMessage("正在计算二维几何最短距离…")
        worker = MeasurementWorker(self.measure_engine, first, second, self)
        self.measure_worker = worker
        worker.ready.connect(
            lambda result: (
                self.finish_edge_measurement(result)
                if worker.engine is self.measure_engine
                else None
            )
        )
        worker.failed.connect(self.edge_measurement_failed)
        worker.finished.connect(self.edge_worker_done)
        worker.start()

    def edge_first_changed(self, index):
        if not hasattr(self, "edge_summary"):
            return
        if index is None:
            if self.canvas.edge_mode:
                self.edge_summary.setText(
                    "A：待确认 → B：待确认\n二维导入几何距离 · 非 DRC"
                )
        else:
            self.edge_summary.setText(
                f"已确认 A：{self.board.objects[index].id}\n选择 B 并按 Enter 确认"
            )

    def edge_measurement_failed(self, message):
        self.show_properties([("边缘测量", "拒绝计算"), ("原因", message)])
        self.edge_summary.setText("测量拒绝：" + message)
        self.edge_summary.show()
        self.statusBar().showMessage("测量拒绝：" + message)

    def finish_edge_measurement(self, result):
        if self._closing:
            return
        self.measurements.append(result)
        self.canvas.edge_result = result
        self.present_edge_result(result)

    def present_edge_result(self, result):
        self.edge_summary.setText(
            f"最短距离 ≈ {self.canvas.length(result.distance_mm, 4)}\n"
            f"A {result.first_id} → B {result.second_id}\n"
            "二维导入几何，近似结果，非 DRC/DFM"
        )
        self.edge_summary.show()
        self.show_properties(
            [
                ("模式", "二维导入几何边缘距离 · 非 DRC"),
                ("最短距离 ≈", self.canvas.length(result.distance_mm, 4)),
                ("对象 A", result.first_id),
                ("对象 B", result.second_id),
                ("层 A / B", f"{result.first_layer} / {result.second_layer}"),
                ("Net A / B", f"{result.first_net} / {result.second_net}"),
                (
                    "最近点 A",
                    f"{result.first_point[0]:.6f}, {result.first_point[1]:.6f} mm",
                ),
                (
                    "最近点 B",
                    f"{result.second_point[0]:.6f}, {result.second_point[1]:.6f} mm",
                ),
                ("精度与限制", "\n".join(result.notes)),
            ]
        )
        self.statusBar().showMessage(
            f"二维边缘距离 ≈ {self.canvas.length(result.distance_mm, 4)} · 测量已记录，可导出 CSV"
        )
        self.canvas.update()

    def edge_worker_done(self):
        worker, self.measure_worker = self.measure_worker, None
        worker.deleteLater()
        if self._closing:
            self.close()

    def show_quality(self):
        if not self.board:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("导入质量报告 · 非制造完整性认证")
        dialog.resize(820, 620)
        layout = QVBoxLayout(dialog)
        text = QPlainTextEdit()
        text.setReadOnly(True)
        text.setPlainText(quality_text(self.board))
        layout.addWidget(text)
        close = QPushButton("关闭")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        dialog.exec()

    def export_csv(self, kind):
        if not self.board:
            return
        if kind == "measurements" and not self.measurements:
            self.statusBar().showMessage("尚无边缘测量记录")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "导出检查数据（非制造 BOM）", f"{kind}.csv", "CSV (*.csv)"
        )
        if not path:
            return
        try:
            if kind == "components":
                export_components(self.board, path)
            elif kind == "nets":
                export_net_objects(self.board, path, self.canvas.net)
            else:
                export_measurements(self.measurements, path)
            self.statusBar().showMessage("CSV 已保存（mm 单位）：" + path)
        except (OSError, BoardError) as exc:
            QMessageBox.warning(self, "导出失败", str(exc))

    def save_quality(self):
        if not self.board:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "保存质量报告", "import-quality.json", "JSON (*.json)"
        )
        if path:
            try:
                export_quality(self.board, path)
            except (OSError, BoardError) as exc:
                QMessageBox.warning(self, "导出失败", str(exc))

    def save_connectivity(self):
        if not self.board:
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "全板连接图（自动重建连接关系，不是原原理图）",
            "connectivity.svg",
            "SVG (*.svg)",
        )
        if not path:
            return
        try:
            conn = build_connectivity(self.board)
            stats = write_connectivity_svg(conn, path, source=self.board.name)
            self.statusBar().showMessage(
                f"连接图已保存：{stats['components']} 器件 / {stats['nets']} 网络 / "
                f"{stats['pins']} 引脚 · {path}"
            )
            if stats["warnings"]:
                QMessageBox.information(
                    self,
                    "连接图已生成（含提示）",
                    "本图由导入焊盘网络自动重建，仅供连接关系核对，不是原原理图。\n\n"
                    + "\n".join(conn.warnings[:10]),
                )
        except (OSError, BoardError) as exc:
            QMessageBox.warning(self, "导出失败", str(exc))

    def show_measurement(self, distance, dx, dy):
        self.show_properties(
            [
                ("模式", "两点测量 · 可吸附中心，非铜边间距"),
                ("距离", self.canvas.length(distance, 4)),
                ("ΔX", self.canvas.length(dx, 4)),
                ("ΔY", self.canvas.length(dy, 4)),
            ]
        )
        self.statusBar().showMessage(
            f"距离 {self.canvas.length(distance, 4)} · 再点击开始新测量"
        )

    def copy_properties(self):
        rows = sorted(
            {index.row() for index in self.properties.selectedIndexes()}
        ) or range(self.properties.rowCount())
        QApplication.clipboard().setText(
            "\n".join(
                "\t".join(self.properties.item(r, c).text() for c in range(2))
                for r in rows
            )
        )

    def remember_file(self, path):
        self.current_file = str(Path(path).resolve())
        self.layout_editor.remember_source(path)
        self.settings.setValue("last_directory", str(Path(path).resolve().parent))
        recent = self.settings.value("recent_files", []) or []
        if isinstance(recent, str):
            recent = [recent]
        recent = [self.current_file] + [p for p in recent if p != self.current_file]
        self.settings.setValue("recent_files", recent[:10])
        self.update_recents()

    def update_recents(self):
        self.recent_menu.clear()
        recent = self.settings.value("recent_files", []) or []
        if isinstance(recent, str):
            recent = [recent]
        for path in recent:
            action = self.recent_menu.addAction(str(path))
            action.triggered.connect(lambda checked=False, p=path: self.start_open(p))
        self.recent_menu.setEnabled(bool(recent))

    def reload_file(self):
        if self.current_file:
            self.start_open(self.current_file, refresh=True)

    def parser_info(self):
        QMessageBox.information(
            self,
            "独立 BRD 解析引擎",
            "BRD 读取代码位于 third_party/kicad_allegro/convert 和 native/allegro。\n"
            "Python 适配位于 src/viewbrd/importers/allegro_geometry.py。\n"
            "编译：uv run python scripts/build_allegro.py\n\n"
            "不安装/调用 Cadence 或 KiCad，不需要其许可。\n"
            "基于 KiCad GPL 独立逆向解析源码；当前查看子集和复杂焊盘仍需验证。\n"
            "16.0 前及未知版本文件明确报错，不借助外部工具转换。",
        )

    def license_info(self):
        QMessageBox.information(
            self,
            "开源许可与来源",
            f"{APP_NAME} {__version__} · GPL-3.0-or-later\n\n"
            "独立 Allegro 解析核心来自 KiCad，Copyright Quilter / KiCad Developers。\n"
            "项目保留原版权、许可证与固定版本来源；不是 Cadence 源码。\n"
            "ViewBRD 渲染、Python 业务与适配代码为本项目开发。\n"
            "软件按现状提供，无任何担保。允许按 GPL 条款使用、修改和分发；分发时须提供对应源码。\n\n"
            f"许可证：{resource_file('LICENSE')}\n来源与修改：{resource_file('THIRD_PARTY.md')}",
        )

    def save_json(self):
        if not self.board:
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "保存查看数据（不修改原板）",
            "board.pcb.json",
            "PCB JSON (*.pcb.json)",
        )
        if path:
            try:
                save_board(self.board, path)
            except (OSError, BoardError) as exc:
                QMessageBox.warning(self, "保存失败", str(exc))

    def save_image(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "导出当前视图", "pcb-view.png", "PNG (*.png)"
        )
        if path and not self.canvas.grab().save(path):
            QMessageBox.warning(self, "保存失败", path)

    def export_help(self):
        script = resource_file("skill/export_viewbrd.il").as_posix()
        QMessageBox.information(
            self,
            "BRD 导入",
            "正常使用：直接打开 .brd，由项目内独立 C++ 解析代码读取。\n"
            "不调用 Cadence 或 KiCad，不需要 EDA 许可。Ctrl+R 强制重新解析。\n\n"
            "可选数据交换 SKILL 脚本（仅在用户另行使用 Allegro 时运行；不是查看器依赖）：\n\n"
            f'skill load("{script}")\n'
            'skill vbExport("D:/your-board.brd.pcb.json")\n\n'
            "在本软件显式打开导出的 .pcb.json，原生 .brd 不会回退旁路文件。\n"
            "SKILL 导出桥接尚需你的 Allegro 版本和真实板验证；不是原生二进制解析器。\n"
            "详见 README.md 和 skill/README.md。",
        )

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and any(
            url.isLocalFile() for url in event.mimeData().urls()
        ):
            event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            if url.isLocalFile():
                self.start_open(url.toLocalFile())
                event.acceptProposedAction()
                break

    def closeEvent(self, event):
        if self.layout_editor.native_worker:
            self.layout_editor.close_after_native = True
            self.layout_editor.native_worker.requestInterruption()
            event.ignore()
            return
        if not self._closing and not self.layout_editor.confirm_discard():
            event.ignore()
            return
        if self.comparison_window is not None:
            if self.comparison_window.worker:
                self._closing = True
                self.comparison_window.close()
                event.ignore()
                return
            self.comparison_window.close()
            for canvas in self.comparison_window.canvases.values():
                canvas.renderer.close()
        if self.width_query_window is not None:
            if self.width_query_window.worker:
                self._closing = True
                self.width_query_window.worker.requestInterruption()
                event.ignore()
                return
            self.width_query_window.close()
        if self.measure_worker:
            self._closing = True
            self.measure_worker.requestInterruption()
            event.ignore()
            return
        if self.loader is not None:
            self._closing = True
            self.loader.requestInterruption()
            event.ignore()
            return
        if self.restore_session:
            self.settings.setValue("geometry", self.saveGeometry())
            self.settings.setValue("window_state", self.saveState())
        self.canvas.renderer.close()
        super().closeEvent(event)
