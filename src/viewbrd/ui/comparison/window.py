"""Revision workspace: async jobs, linked native canvases, navigation and reports."""

from collections import Counter
import json
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetricsF
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFileDialog, QFormLayout,
    QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow, QPlainTextEdit, QProgressBar, QPushButton,
    QSizePolicy, QSplitter, QStackedWidget, QTabWidget, QTableWidget, QTableWidgetItem, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from ...comparison.model import ComparisonOptions, RigidAlignment
from ...comparison.normalize import suggest_layer_mapping
from ...comparison.insights import finding, overview_text, readable_detail
from ...rendering.native import NativeRenderer
from ...comparison.layers import layer_pairs, difference_on_layer, difference_numbers
from ...services.comparison_worker import ComparisonLoader, ComparisonWorker, ComparisonExportWorker
from .canvas import ComparisonCanvas
from .dialogs import AlignmentDialog, LayerMappingDialog
from ..theme import configure_fonts
from .style import REVIEW_STYLE

STATUS = {"added": "新增", "deleted": "删除", "modified": "修改", "unresolved": "待确认", "unsupported": "不可判定", "region": "几何区域"}
KINDS = {"component": "元件", "pad": "焊盘/开窗", "via": "物理过孔", "track": "走线", "polygon": "铜区/形状", "outline": "板框", "silk": "丝印/图形", "text": "文字", "layer": "图层", "copper": "实际占用铜面（导入子集）"}
FIELDS = {"position": "位置", "rotation": "旋转", "layer": "图层", "net": "网络", "package": "封装", "side": "正反面",
          "drill": "孔径", "width": "宽度/线宽", "height": "高度", "text": "文字内容", "geometry": "轮廓",
          "padstack": "焊盘栈", "plated": "金属化", "start_layer": "起始层", "end_layer": "终止层", "via_type": "孔类型",
          "justify": "对齐方式", "mirrored": "镜像", "owner_placement": "随所属元件变化", "occupied_geometry": "几何占用区域"}


class ComparisonWindow(QMainWindow):
    def __init__(self, parent=None):
        app = QApplication.instance()
        if app is not None:
            configure_fonts(app)
        super().__init__(parent)
        self.setWindowFlag(Qt.WindowType.Window, True)
        self.setObjectName("revisionReview")
        self.setStyleSheet(REVIEW_STYLE)
        self.setWindowTitle("Qiao_Layout · BRD 工程版本核对")
        self.resize(1600, 1000)
        self.setMinimumSize(1100, 760)
        self.baseline = self.target = self.result = None
        self.sources, self.scenes = {}, {}
        self.worker = None
        self._job_failed = False
        self._committed_configuration = None
        self._closing = self._syncing = False
        self._loaded = None
        self.mapping = None
        self.alignment = RigidAlignment()
        self.alignment_history = []
        self.visible_entries = []
        self.readable_report = None
        self.object_search = {}
        self.difference_search = {}
        self.review_numbers = {}
        self.layer_pairs = []
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(7)
        heading = QHBoxLayout()
        title = QLabel("BRD 工程版本核对")
        title.setObjectName("reviewHeading")
        heading.addWidget(title)
        subtitle = QLabel("只读分析  /  差异定位  /  逐层复核与交付")
        subtitle.setObjectName("reviewSubtitle")
        heading.addWidget(subtitle, 1)
        self.review_state = QLabel("待核对 · 未认证")
        self.review_state.setObjectName("reviewState")
        heading.addWidget(self.review_state)
        layout.addLayout(heading)
        input_group = QGroupBox("01  输入文件与核对参数")
        files = QGridLayout(input_group)
        files.setContentsMargins(8, 14, 8, 6)
        self.base_path, self.target_path = QLineEdit(), QLineEdit()
        self.browse_buttons = []
        for row, (label, edit) in enumerate((("基准版本 A", self.base_path), ("目标版本 B", self.target_path))):
            files.addWidget(QLabel(label), row, 0)
            edit.setPlaceholderText("选择 BRD 文件；不包含未保存的 Layout 修改")
            files.addWidget(edit, row, 1)
            button = QPushButton("浏览…")
            button.clicked.connect(lambda checked=False, edit=edit: self.choose(edit))
            files.addWidget(button, row, 2)
            self.browse_buttons.append(button)
        files.setColumnStretch(1, 1)
        self.run_button = QPushButton("开始核对")
        self.run_button.setObjectName("primaryButton")
        self.run_button.clicked.connect(self.start)
        self.cancel_button = QPushButton("取消任务")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self.cancel)
        files.addWidget(self.run_button, 0, 3)
        files.addWidget(self.cancel_button, 1, 3)
        options = QHBoxLayout()
        self.mapping_button = QPushButton("图层映射…")
        self.mapping_button.clicked.connect(self.edit_mapping)
        self.align_button = QPushButton("坐标对齐…")
        self.align_button.clicked.connect(self.edit_alignment)
        self.undo_align = QPushButton("撤销对齐")
        self.undo_align.clicked.connect(self.undo_alignment)
        self.precision_button = QPushButton("精度/容差…")
        self.precision_button.clicked.connect(self.edit_precision)
        self.export_button = QPushButton("导出 Excel…")
        self.export_button.setObjectName("exportButton")
        self.export_button.clicked.connect(self.export_report)
        self.svg_button = QPushButton("当前层 SVG…")
        self.svg_button.clicked.connect(self.export_current_svg)
        self.package_button = QPushButton("逐层交付包…")
        self.package_button.clicked.connect(self.export_package)
        self.priority_button = QPushButton("定位重点变化")
        self.priority_button.clicked.connect(self.locate_priority)
        self.reset_filters_button = QPushButton("清除筛选")
        self.reset_filters_button.clicked.connect(self.reset_filters)
        for button in (self.mapping_button, self.align_button, self.undo_align, self.precision_button):
            options.addWidget(button)
        self.options = ComparisonOptions()
        self.coordinates = QLabel("原始板坐标 · 无自动对齐")
        options.addWidget(self.coordinates, 1)
        files.addLayout(options, 2, 0, 1, 4)
        layout.addWidget(input_group)
        commands = QHBoxLayout()
        commands.addWidget(self.priority_button)
        commands.addStretch(1)
        commands.addWidget(self.export_button)
        commands.addWidget(self.svg_button)
        commands.addWidget(self.package_button)
        layout.addLayout(commands)
        self.summary = QLabel("选择两个版本。显示状态不影响计算；负片及未导入数据会列为限制，不报告为整板一致。")
        self.summary.setObjectName("reviewSummary")
        self.summary.setWordWrap(True)
        self.summary.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.summary)
        filters = QHBoxLayout()
        self.mode = QComboBox()
        self.mode.addItems(["左右联动", "叠加：红旧 / 绿新"])
        self.mode.currentIndexChanged.connect(self.change_mode)
        self.only_changes = QCheckBox("仅显示差异")
        self.only_changes.toggled.connect(self.filter_scene)
        self.layer_filter, self.kind_filter, self.status_filter = QComboBox(), QComboBox(), QComboBox()
        self.layer_filter.addItem("全部图层", "")
        self.layer_filter.setMinimumWidth(180)
        self.layer_filter.setMaximumWidth(300)
        self.layer_filter.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.layer_filter.setMinimumContentsLength(18)
        self.kind_filter.addItem("全部对象", "")
        for kind, label in KINDS.items():
            self.kind_filter.addItem(label, kind)
        self.status_filter.addItem("全部变化", "")
        for status, label in STATUS.items():
            self.status_filter.addItem(label, status)
        self.search = QLineEdit()
        self.search.setPlaceholderText("筛选位号 / 引脚 / 网络 / 文字")
        self.search_timer = QTimer(self)
        self.search_timer.setSingleShot(True)
        self.search_timer.setInterval(180)
        self.search_timer.timeout.connect(self.filters_changed)
        self.pours = QComboBox()
        self.pours.addItems(["铜区：淡填充", "铜区：轮廓", "铜区：隐藏"])
        self.pours.currentIndexChanged.connect(self.filter_scene)
        for widget in (self.mode, self.only_changes, self.layer_filter, self.kind_filter, self.status_filter, self.search):
            filters.addWidget(widget)
        for combo in (self.layer_filter, self.kind_filter, self.status_filter):
            combo.currentIndexChanged.connect(self.filters_changed)
        self.search.textChanged.connect(lambda: self.search_timer.start())
        prev, next_button = QPushButton("上一处"), QPushButton("下一处")
        prev.clicked.connect(lambda: self.navigate(-1))
        next_button.clicked.connect(lambda: self.navigate(1))
        filters.addWidget(prev)
        filters.addWidget(next_button)
        filters.addWidget(self.reset_filters_button)
        layout.addLayout(filters)
        self.filter_count = QLabel("未载入核对结果")
        self.filter_count.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.filter_count)
        appearance = QHBoxLayout()
        appearance.addWidget(self.pours)
        hint = QLabel("图例：灰＝未变　红＝旧/删除　绿＝新/新增　黄＝修改　紫＝待确认　橙＝不可判定")
        hint.setObjectName("reviewLegend")
        hint.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        appearance.addWidget(hint, 1)
        layout.addLayout(appearance)
        self.stack = QStackedWidget()
        self.split = QSplitter()
        self.canvases = {}
        for name in ("baseline", "target", "overlay"):
            canvas = ComparisonCanvas(NativeRenderer())
            canvas.viewChanged.connect(lambda name=name: self.sync_views(name))
            canvas.selected.connect(lambda index, name=name: self.pick_object(name, index))
            self.canvases[name] = canvas
            if name != "overlay":
                page = QWidget()
                page_layout = QVBoxLayout(page)
                page_layout.setContentsMargins(0, 0, 0, 0)
                title = QLabel("基准（旧）" if name == "baseline" else "目标（新，显式对齐后）")
                title.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
                page_layout.addWidget(title)
                page_layout.addWidget(canvas, 1)
                self.split.addWidget(page)
        self.stack.addWidget(self.split)
        self.stack.addWidget(self.canvases["overlay"])
        vertical = QSplitter(Qt.Orientation.Vertical)
        drawing = QSplitter(Qt.Orientation.Horizontal)
        layer_page = QWidget()
        layer_layout = QVBoxLayout(layer_page)
        layer_layout.setContentsMargins(0, 0, 0, 0)
        layer_layout.addWidget(QLabel("02  图层复核目录"))
        self.layer_tree = QTreeWidget()
        self.layer_tree.setHeaderLabels(["图层 / 配对", "结果"])
        self.layer_tree.setRootIsDecorated(False)
        self.layer_tree.setAlternatingRowColors(True)
        self.layer_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.layer_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.layer_tree.currentItemChanged.connect(self.select_layer_item)
        layer_layout.addWidget(self.layer_tree)
        self.layer_context = QLabel("点击图层：仅显示并筛选本层；Excel 与 SVG 按相同配对导出。")
        self.layer_context.setWordWrap(True)
        layer_layout.addWidget(self.layer_context)
        drawing.addWidget(layer_page)
        drawing.addWidget(self.stack)
        drawing.setSizes([220, 1350])
        drawing.setStretchFactor(0, 0)
        drawing.setStretchFactor(1, 1)
        vertical.addWidget(drawing)
        bottom = QSplitter()
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["变化", "类型", "对象 / 区域", "修改字段", "图层", "修改前", "修改后", "定位 mm / 说明"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setUniformRowHeights(True)
        self.tree.currentItemChanged.connect(self.select_difference)
        bottom.addWidget(self.tree)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.info_tabs = QTabWidget()
        self.overview = QPlainTextEdit()
        self.overview.setReadOnly(True)
        self.raw_details = QPlainTextEdit()
        self.raw_details.setReadOnly(True)
        self.value_table = QTableWidget(0, 3)
        self.value_table.setHorizontalHeaderLabels(["字段", "基准 A / 修改前", "目标 B / 修改后"])
        self.value_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.value_table.setAlternatingRowColors(True)
        self.value_table.verticalHeader().hide()
        self.value_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        detail_page = QSplitter(Qt.Orientation.Vertical)
        detail_page.addWidget(self.details)
        detail_page.addWidget(self.value_table)
        detail_page.setSizes([140, 180])
        self.info_tabs.addTab(self.overview, "核对结论")
        self.info_tabs.addTab(detail_page, "前后字段")
        self.info_tabs.addTab(self.raw_details, "技术明细")
        bottom.addWidget(self.info_tabs)
        bottom.setSizes([950, 600])
        vertical.addWidget(bottom)
        vertical.setSizes([450, 300])
        layout.addWidget(vertical, 1)
        self.setCentralWidget(root)
        self.statusBar().showMessage("原板只读；支持范围内的一致不代表完整 BRD 一致")
        self.busy_progress = QProgressBar()
        self.busy_progress.setRange(0, 0)
        self.busy_progress.setMaximumWidth(180)
        self.busy_progress.setTextVisible(False)
        self.busy_progress.hide()
        self.statusBar().addPermanentWidget(self.busy_progress)
        self.update_actions()

    def choose(self, edit):
        path, _ = QFileDialog.getOpenFileName(self, "选择核对文件", edit.text(), "PCB (*.brd *.pcb.json *.json *.kicad_pcb)")
        if path:
            edit.setText(path)

    def update_actions(self):
        busy = self.worker is not None
        self.run_button.setEnabled(not busy)
        self.cancel_button.setEnabled(busy)
        if busy:
            self.review_state.setText("任务运行中 · 可取消")
        for button in (self.mapping_button, self.align_button, self.undo_align, self.precision_button):
            button.setEnabled(not busy and self.baseline is not None)
        self.undo_align.setEnabled(not busy and bool(self.alignment_history))
        self.export_button.setEnabled(self.result is not None and not busy)
        self.package_button.setEnabled(self.result is not None and not busy)
        self.svg_button.setEnabled(self.result is not None and bool(self.layer_filter.currentData()) and not busy)
        self.priority_button.setEnabled(self.result is not None and not busy)
        self.base_path.setEnabled(not busy)
        self.target_path.setEnabled(not busy)
        for button in self.browse_buttons:
            button.setEnabled(not busy)
        self.busy_progress.setVisible(busy)

    def start(self):
        if self.worker:
            return
        paths = (self.base_path.text().strip(), self.target_path.text().strip())
        if not all(Path(p).is_file() for p in paths) or not all(paths):
            self.error("请选择存在的基准及目标 PCB 文件")
            return
        # Reload explicit inputs to verify hashes even when paths did not change.
        worker = ComparisonLoader(*paths, parent=self)
        self._loaded = None
        worker.ready.connect(self.loaded)
        self.launch(worker, self.load_done)

    def launch(self, worker, done):
        self.worker = worker
        self._job_failed = False
        worker.progress.connect(self.statusBar().showMessage)
        worker.failed.connect(self.error)
        worker.finished.connect(done)
        self.update_actions()
        self.review_state.setText("任务运行中 · 可取消")
        worker.start()

    def loaded(self, baseline, target, sources):
        if not self._closing and not self.worker.isInterruptionRequested():
            self._loaded = baseline, target, sources

    def finish_worker(self):
        interrupted = self.worker.isInterruptionRequested()
        worker, self.worker = self.worker, None
        if isinstance(worker, ComparisonWorker) and (self._job_failed or interrupted):
            self.restore_committed_configuration()
        worker.deleteLater()
        self.update_actions()
        if self._job_failed:
            self.review_state.setText("任务失败 · 原结果保留")
        elif interrupted:
            self.review_state.setText("任务已取消 · 原结果保留")
        else:
            self.update_review_state()
        if self._closing:
            self.close()

    def restore_committed_configuration(self):
        if self._committed_configuration is None:
            return
        (self.baseline, self.target, sources, mapping, self.alignment,
         history, self.options) = self._committed_configuration
        from copy import deepcopy

        self.sources, self.mapping = deepcopy(sources), dict(mapping)
        self.alignment_history = list(history)
        self.base_path.setText(self.sources.get("baseline", {}).get("path", self.base_path.text()))
        self.target_path.setText(self.sources.get("target", {}).get("path", self.target_path.text()))

    def load_done(self):
        interrupted = self.worker.isInterruptionRequested()
        self.finish_worker()
        if self._closing or interrupted or not self._loaded:
            return
        baseline, target, sources = self._loaded
        same_inputs = self.sources == sources
        self._loaded = None
        proposed_mapping = self.mapping if same_inputs else suggest_layer_mapping(baseline, target)
        dialog = LayerMappingDialog(baseline, target, proposed_mapping, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.baseline, self.target, self.sources = baseline, target, sources
            if not same_inputs:
                self.alignment = RigidAlignment()
                self.alignment_history.clear()
            self.mapping = dialog.mapping()
            self.compare()
        elif self.result is not None:
            self.restore_committed_configuration()
            self.statusBar().showMessage("已取消图层确认；保留原核对结果与输入")
        self.update_actions()

    def compare(self):
        if self.worker or self.baseline is None:
            return
        from dataclasses import replace

        options = replace(self.options, alignment=self.alignment, layer_mapping=dict(self.mapping))
        worker = ComparisonWorker(self.baseline, self.target, options, self.sources, self)
        worker.ready.connect(self.present)
        self.launch(worker, self.finish_worker)

    def present(self, result, scenes):
        if self._closing or self.worker.isInterruptionRequested():
            for board, renderer, metadata in scenes.values():
                renderer.close()
            return
        self.result, self.scenes = result, scenes
        from copy import deepcopy

        # Store ORIGINAL unaligned inputs, not result.target (which may already
        # be registered). A failed rerun must not cause double registration or
        # display new source paths next to an old report.
        self._committed_configuration = (
            getattr(self.worker, "baseline", self.baseline), getattr(self.worker, "target", self.target),
            deepcopy(result.sources or self.sources), dict(result.layer_mapping), result.options.alignment,
            list(self.alignment_history), self.options,
        )
        if result.sources:
            self.base_path.setText(result.sources.get("baseline", {}).get("path", self.base_path.text()))
            self.target_path.setText(result.sources.get("target", {}).get("path", self.target_path.text()))
        self.readable_report = result.report()
        self.layer_pairs = layer_pairs(result)
        self.review_numbers = difference_numbers(result)
        self.difference_search = {d.id: " ".join(
            [d.label] + [str(snapshot.get(key, "")) for snapshot in (d.before, d.after)
                         for key in ("refdes", "pin", "nets", "text", "layers", "layer")]
        ).casefold() for d in result.differences}
        self._syncing = True
        try:
            for name, (board, renderer, metadata) in scenes.items():
                canvas = self.canvases[name]
                canvas.difference_regions = []
                canvas.review_markers = []
                canvas.set_board(board, renderer)
                self.object_search[name] = [" ".join((obj.refdes, obj.pin, obj.net, obj.text)).casefold() for obj in board.objects]
            bounds_a, bounds_b = result.baseline.bounds(), result.target.bounds()
            bounds = (min(bounds_a[0], bounds_b[0]), min(bounds_a[1], bounds_b[1]), max(bounds_a[2], bounds_b[2]), max(bounds_a[3], bounds_b[3]))
            for canvas in self.canvases.values():
                canvas.focus_bounds(bounds)
        finally:
            self._syncing = False
        self.sync_views("baseline")
        counts = Counter(d.status for d in result.differences if not d.parent_id)
        overview = self.readable_report["overview"]
        emphasis = next((f["change_summary"] for f in self.readable_report["findings"] if f["priority"] == "重点"), "")
        self.summary.setText(overview["headline"] + ("\n重点：" + emphasis if emphasis else "\n" + (" · ".join(f"{STATUS[s]} {n}" for s, n in counts.items()) or "仅针对已比较范围")))
        self.coordinates.setText(f"目标→基准：ΔX={result.options.alignment.dx:.6f} mm，ΔY={result.options.alignment.dy:.6f} mm，θ={result.options.alignment.angle:.6f}°")
        self.layer_filter.blockSignals(True)
        self.layer_filter.clear()
        self.layer_filter.addItem("全部图层", "")
        for pair in self.layer_pairs:
            self.layer_filter.addItem(pair.label, pair.key)
        self.layer_filter.blockSignals(False)
        self.fill_layer_tree()
        self.fill_tree()
        self.filter_scene()
        self.overview.setPlainText(overview_text(self.readable_report))
        self.details.setPlainText("选择左侧差异查看完整文字、修改前后值及位置。制造说明可能在板外，不能只检查板内铜面。")
        self.info_tabs.setCurrentIndex(0)
        self.statusBar().showMessage("核对完成；点击差异查看前后值。Gerber/钻孔文件未自动参与。")
        self.update_actions()

    def update_review_state(self):
        if self.result is None:
            self.review_state.setText("待核对 · 未认证")
            return
        pending = sum(d.status in ("unresolved", "unsupported") for d in self.result.differences)
        self.review_state.setText(f"分析完成 · {pending} 项需复核 · 未认证" if pending else "分析完成 · 待人工复核 · 未认证")

    def fill_layer_tree(self):
        self.layer_tree.blockSignals(True)
        self.layer_tree.clear()
        item = QTreeWidgetItem(["全部图层", str(len(self.result.differences))])
        item.setData(0, Qt.ItemDataRole.UserRole, "")
        self.layer_tree.addTopLevelItem(item)
        for pair in self.layer_pairs:
            count = sum(difference_on_layer(d, pair) for d in self.result.differences)
            item = QTreeWidgetItem([pair.label, str(count)])
            item.setData(0, Qt.ItemDataRole.UserRole, pair.key)
            item.setToolTip(0, pair.label)
            self.layer_tree.addTopLevelItem(item)
        self.layer_tree.setCurrentItem(self.layer_tree.topLevelItem(0))
        self.layer_tree.blockSignals(False)

    def select_layer_item(self, item, previous=None):
        if item is not None:
            index = self.layer_filter.findData(item.data(0, Qt.ItemDataRole.UserRole))
            self.layer_filter.setCurrentIndex(max(0, index))

    def change_mode(self, index):
        self.stack.setCurrentIndex(index)
        self.sync_views("baseline" if index == 0 else "overlay")

    def sync_views(self, name):
        if self._syncing:
            return
        self._syncing = True
        try:
            source = self.canvases[name]
            for key, canvas in self.canvases.items():
                if key != name:
                    canvas.cx, canvas.cy, canvas.scale = source.cx, source.cy, source.scale
                    canvas.invalidate()
        finally:
            self._syncing = False

    def matches(self, difference):
        if self.kind_filter.currentData() and difference.kind != self.kind_filter.currentData():
            return False
        if self.status_filter.currentData() and difference.status != self.status_filter.currentData():
            return False
        text = self.search.text().strip().casefold()
        if text and text not in self.difference_search.get(difference.id, difference.label.casefold()):
            return False
        lid = self.layer_filter.currentData()
        if lid:
            pair = next((p for p in self.layer_pairs if p.key == lid), None)
            return pair is not None and difference_on_layer(difference, pair)
        return True

    def fill_tree(self):
        self.tree.blockSignals(True)
        self.tree.clear()
        parents, self.visible_entries = {}, []
        if self.result:
            wanted = {d.id for d in self.result.differences if self.matches(d)}
            wanted.update(d.parent_id for d in self.result.differences if d.id in wanted and d.parent_id)
            def priority(index):
                d = self.result.differences[index]
                f = self.readable_report["findings"][index] if self.readable_report else finding(vars(d))
                return 0 if f["priority"] == "重点" else 1 if d.status in ("modified", "added", "deleted") else 2 if d.status == "region" else 3
            # Keep each parent's children immediately after it, but show confirmed
            # fabrication/object changes before unsupported layers and ambiguity.
            indices = sorted(range(len(self.result.differences)), key=priority)
            by_id = {d.id: i for i, d in enumerate(self.result.differences)}
            ordered, visited = [], set()
            def include(index):
                if index in visited:
                    return
                visited.add(index)
                parent = self.result.differences[index].parent_id
                if parent in by_id:
                    include(by_id[parent])
                ordered.append(index)
            for index in indices:
                if self.result.differences[index].id in wanted:
                    include(index)
            for index in ordered:
                d = self.result.differences[index]
                if d.id not in wanted:
                    continue
                f = self.readable_report["findings"][index] if self.readable_report else finding(vars(d))
                item = QTreeWidgetItem([("★ " if f["priority"] == "重点" else "") + STATUS[d.status], KINDS.get(d.kind, d.kind), self.review_numbers.get(d.id, "") + " " + d.label,
                                       ", ".join(FIELDS.get(field, field) for field in d.fields), " / ".join(f["layers"]),
                                       f["before_display"][:240], f["after_display"][:240], f["location"] + " · " + f["change_summary"]])
                item.setData(0, Qt.ItemDataRole.UserRole, index)
                for column, text in ((2, d.note), (5, f["before_display"]), (6, f["after_display"]), (7, f["change_summary"])):
                    item.setToolTip(column, text)
                if f["priority"] == "重点":
                    item.setForeground(0, QColor("#9a5b00"))
                elif d.status in ("unresolved", "unsupported"):
                    item.setForeground(0, QColor("#744b98" if d.status == "unresolved" else "#a35e00"))
                if d.parent_id in parents:
                    parents[d.parent_id].addChild(item)
                else:
                    self.tree.addTopLevelItem(item)
                parents[d.id] = item
                self.visible_entries.append(item)
        self.tree.blockSignals(False)
        for column in (0, 1):
            self.tree.resizeColumnToContents(column)
        for column, width in ((2, 130), (3, 140), (4, 220), (5, 320), (6, 320), (7, 320)):
            self.tree.setColumnWidth(column, width)
        if self.result:
            total = len(self.result.differences)
            shown = len(self.visible_entries)
            self.filter_count.setText(f"当前筛选显示 {shown} / {total} 项（含子项）；" + ("还有结果被筛选隐藏，可点“清除筛选”。" if shown < total else "对象变化、文字资料和不可判定项分别列出。"))

    def reset_filters(self):
        for combo in (self.layer_filter, self.kind_filter, self.status_filter):
            combo.blockSignals(True)
            combo.setCurrentIndex(0)
            combo.blockSignals(False)
        self.search.clear()
        self.only_changes.setChecked(False)
        self.filters_changed()

    def locate_priority(self):
        if not self.result:
            return
        self.reset_filters()
        # fill_tree orders confirmed engineering findings first.
        if self.visible_entries:
            item = self.visible_entries[0]
            self.tree.setCurrentItem(item)
            self.tree.scrollToItem(item)

    def filters_changed(self, *args):
        self.search_timer.stop()
        for canvas in self.canvases.values():
            canvas.difference_regions = []
            canvas.review_markers = []
        self.fill_tree()
        self.filter_scene()
        lid = self.layer_filter.currentData()
        self.layer_tree.blockSignals(True)
        for i in range(self.layer_tree.topLevelItemCount()):
            item = self.layer_tree.topLevelItem(i)
            if item.data(0, Qt.ItemDataRole.UserRole) == lid:
                self.layer_tree.setCurrentItem(item)
                break
        self.layer_tree.blockSignals(False)
        self.layer_context.setText("当前：" + (self.layer_filter.currentText() if lid else "全部图层") + "\n导出按层保留配对关系，不混叠不同层。")
        self.update_actions()

    def filter_scene(self, *args):
        if not self.result:
            return
        lid, kind = self.layer_filter.currentData(), self.kind_filter.currentData()
        pair = next((p for p in self.layer_pairs if p.key == lid), None) if lid else None
        from ...services.display import ALL_TYPES, TYPE_BITS

        for name, (board, renderer, metadata) in self.scenes.items():
            for layer in board.layers:
                info = metadata[layer.id]
                source = info["source_layer"]
                expected = (pair.target if info["side"] == "target" else pair.baseline) if pair else None
                visible = (not lid or source == expected) and (not self.only_changes.isChecked() or info["status"] != "unchanged")
                if kind == "copper":
                    visible = visible and info.get("source_kind") == "copper"
                if self.status_filter.currentData() and self.status_filter.currentData() != "region":
                    visible = visible and info["status"] == self.status_filter.currentData()
                renderer.set_layer(layer.id, visible)
                renderer.set_layer_kinds(layer.id, TYPE_BITS.get(kind, ALL_TYPES))
            renderer.set_style(pour_mode=self.pours.currentIndex(), opacity=0.14)
            text = self.search.text().strip().casefold()
            renderer.set_object_visibility([text in value for value in self.object_search[name]] if text else None)
            self.canvases[name].invalidate()

    def select_difference(self, item, previous=None):
        if not item or not self.result:
            return
        d = self.result.differences[item.data(0, Qt.ItemDataRole.UserRole)]
        def preview(snapshot):
            # Full coordinates are retained in exported JSON, not dumped in the
            # inspector for a 100k-vertex copper region on every navigation click.
            result = dict(snapshot)
            result["instances"] = []
            for instance in snapshot.get("instances", []):
                value = dict(instance)
                for key in ("points_mm", "holes_mm"):
                    coordinates = value.get(key, [])
                    if len(coordinates) > 16:
                        value[key] = {"count": len(coordinates), "preview": coordinates[:4], "note": "完整定位标注见 Excel 与对应图层 SVG"}
                result["instances"].append(value)
            return result
        self.details.setPlainText(readable_detail(vars(d)))
        f = finding(vars(d))
        self.value_table.setRowCount(0)
        values = f["changed_values"] or [{"field": "对象", "before": f["before_display"], "after": f["after_display"]}]
        values += [{"field": "图层", "before": d.before.get("layers", d.before.get("layer", "—")), "after": d.after.get("layers", d.after.get("layer", "—"))},
                   {"field": "标注编号", "before": self.review_numbers.get(d.id, ""), "after": self.review_numbers.get(d.id, "")}]
        for row, value in enumerate(values):
            self.value_table.insertRow(row)
            for col, key in enumerate(("field", "before", "after")):
                cell = QTableWidgetItem(str(value[key]))
                cell.setToolTip(str(value[key]))
                self.value_table.setItem(row, col, cell)
        self.value_table.resizeRowsToContents()
        self.info_tabs.setCurrentIndex(1)
        self.raw_details.setPlainText(json.dumps({"变化": STATUS[d.status], "对象": d.label, "字段": [FIELDS.get(f, f) for f in d.fields], "说明": d.note,
                                              "基准（修改前）": preview(d.before), "目标（修改后，基准坐标系）": preview(d.after),
                                              "定位范围_mm": d.bounds, "几何区域": {"pieces": len(d.regions), "added_area_mm2": sum(r.get("area_mm2", 0) for r in d.regions if r["status"] == "added"),
                                                                                                  "deleted_area_mm2": sum(r.get("area_mm2", 0) for r in d.regions if r["status"] == "deleted")},
                                              "精度说明": self.result.ignored, "范围限制": self.result.limitations}, ensure_ascii=False, indent=2))
        for name, canvas in self.canvases.items():
            canvas.difference_regions = [r for r in d.regions if name == "overlay" or r["status"] == ("deleted" if name == "baseline" else "added")]
            focus = self.text_focus_bounds(d) if d.kind == "text" else d.bounds
            canvas.review_markers = [(self.review_numbers.get(d.id, d.id), focus)] if focus else []
            if focus:
                canvas.focus_bounds(focus, 1.35 if d.kind == "text" else 2)
            desired = {f"baseline:{i}" for i in d.before_indices} | {f"target:{i}" for i in d.after_indices}
            canvas.selection = next((i for i, obj in enumerate(canvas.board.objects) if obj.id in desired), -1) if canvas.board else -1
            if canvas.selection >= 0:
                obj = canvas.board.objects[canvas.selection]
                canvas.renderer.set_layer(obj.layer, True)
                canvas.renderer.set_layer_opacity(obj.layer, 1)
                from ...services.display import TYPE_BITS

                canvas.renderer.set_layer_kinds(obj.layer, canvas.renderer.layer_masks[obj.layer] | TYPE_BITS[obj.kind])
                if canvas.renderer.object_mask is not None:
                    mask = list(canvas.renderer.object_mask)
                    mask[canvas.selection] = True
                    canvas.renderer.set_object_visibility(mask)
            canvas.invalidate()

    def text_focus_bounds(self, difference):
        """Qt metrics for substituted display font, not original EDA text geometry."""
        import math

        font = QFont("Segoe UI")
        font.setPixelSize(100)
        metrics = QFontMetricsF(font)
        points = []
        for snapshot in (difference.before, difference.after):
            if not snapshot:
                continue
            instances = snapshot.get("instances") or [{}]
            height = instances[0].get("height_mm", 0) or 1
            width = metrics.horizontalAdvance(snapshot.get("text", "")) * height / 100
            props = instances[0].get("properties", {})
            offset = -width / 2 if props.get("justify") == "CENTER" else -width if props.get("justify") == "RIGHT" else 0
            angle = math.radians(snapshot.get("rotation_deg", 0))
            c, s = math.cos(angle), math.sin(angle)
            for x, y in ((offset, -height * .4), (offset + width, -height * .4), (offset, height * 1.4), (offset + width, height * 1.4)):
                if props.get("mirrored"):
                    x = -x
                points.append((snapshot["x_mm"] + x * c - y * s, snapshot["y_mm"] + x * s + y * c))
        return (min(p[0] for p in points), min(p[1] for p in points), max(p[0] for p in points), max(p[1] for p in points)) if points else difference.bounds

    def pick_object(self, name, index):
        canvas = self.canvases[name]
        if not canvas.board or index < 0:
            return
        obj = canvas.board.objects[index]
        side, raw = obj.id.split(":")
        source_index = int(raw)
        for item in self.visible_entries:
            d = self.result.differences[item.data(0, Qt.ItemDataRole.UserRole)]
            if source_index in (d.before_indices if side == "baseline" else d.after_indices):
                self.tree.setCurrentItem(item)
                self.tree.scrollToItem(item)
                return
        self.details.setPlainText(f"{side} 原模型对象下标 @{source_index}\n" + json.dumps({"kind": obj.kind, "refdes": obj.refdes, "pin": obj.pin, "net": obj.net,
                                                                                         "x_mm": obj.x, "y_mm": obj.y}, ensure_ascii=False, indent=2))

    def navigate(self, direction):
        if not self.visible_entries:
            return
        try:
            index = self.visible_entries.index(self.tree.currentItem())
        except ValueError:
            index = -1 if direction > 0 else 0
        item = self.visible_entries[(index + direction) % len(self.visible_entries)]
        self.tree.setCurrentItem(item)
        self.tree.scrollToItem(item)

    def edit_mapping(self):
        dialog = LayerMappingDialog(self.baseline, self.target, self.mapping, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.mapping = dialog.mapping()
            self.compare()

    def edit_alignment(self):
        dialog = AlignmentDialog(self.baseline, self.target, self.alignment, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.alignment_history.append(self.alignment)
            self.alignment = dialog.result_alignment
            self.compare()

    def undo_alignment(self):
        if self.alignment_history:
            self.alignment = self.alignment_history.pop()
            self.compare()

    def edit_precision(self):
        from dataclasses import replace

        dialog = QDialog(self)
        dialog.setWindowTitle("精度和用户容差分别记录")
        layout = QVBoxLayout(dialog)
        note = QLabel("数值计算：双精度 GEOS，不量化坐标判等。\n源坐标分辨率及离散误差见导入报告；约 0.025 mm 路径采样步长不是曲线最大误差。\n下方仅为用户忽略阈值；容差内忽略计数会写入报告。")
        note.setWordWrap(True)
        layout.addWidget(note)
        form = QFormLayout()
        values = {}
        for key, label in (("position_tolerance_mm", "位置 mm"), ("dimension_tolerance_mm", "尺寸/孔径 mm"), ("geometry_tolerance_mm", "几何 mm"),
                           ("angle_tolerance_deg", "旋转角 °"), ("match_radius_mm", "候选搜索半径 mm")):
            spin = QDoubleSpinBox()
            spin.setDecimals(7)
            spin.setRange(0.0000001 if key == "match_radius_mm" else 0, 1000)
            spin.setValue(getattr(self.options, key))
            form.addRow(label, spin)
            values[key] = spin
        layout.addLayout(form)
        region = QCheckBox("计算局部几何区域增删（较慢）")
        region.setChecked(self.options.region_diff)
        layout.addWidget(region)
        from PySide6.QtWidgets import QDialogButtonBox

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.options = replace(self.options, **{key: spin.value() for key, spin in values.items()}, region_diff=region.isChecked())
            self.compare()

    def export_report(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出 Excel 多工作表核对报告", "BRD版本核对.xlsx", "Excel 工作簿 (*.xlsx)")
        if path:
            self.start_export(path)

    def export_current_svg(self):
        if not self.layer_filter.currentData():
            self.error("先选择一个图层，再导出当前层 SVG；也可导出包含全部单层图的逐层交付包。")
            return
        path, _ = QFileDialog.getSaveFileName(self, "导出当前单层矢量标注图", "BRD单层对比.svg", "SVG 矢量图 (*.svg)")
        if path:
            self.start_export(path, self.layer_filter.currentData())

    def export_package(self):
        path, _ = QFileDialog.getSaveFileName(self, "导出 Excel + 全部逐层 SVG 交付包", "BRD逐层核对包.zip", "逐层核对包 (*.zip)")
        if path:
            self.start_export(path)

    def start_export(self, path, layer_key=None):
        if self.worker is not None or self.result is None:
            return
        worker = ComparisonExportWorker(self.result, path, layer_key, self)
        worker.ready.connect(lambda filename: self.statusBar().showMessage("已保存：" + filename))
        self.launch(worker, self.finish_worker)

    def error(self, text):
        self._job_failed = True
        self.statusBar().showMessage(text)
        self.review_state.setText("任务失败 · 请检查说明")
        self.details.setPlainText("任务未完成；原核对结果保留。\n" + text)
        self.info_tabs.setCurrentIndex(1)

    def cancel(self):
        if self.worker:
            self.worker.requestInterruption()

    def showEvent(self, event):
        self._closing = False
        super().showEvent(event)

    def closeEvent(self, event):
        if self.worker:
            self._closing = True
            self.worker.requestInterruption()
            event.ignore()
            return
        # Keep scenes alive when the user hides this reusable workspace. Destroy
        # handles only with the owner, so reopening doesn't render freed scenes.
        # Hiding this reusable window must never free scenes that may repaint
        # when reopened; NativeRenderer/owner destruction releases the handles.
        event.accept()
        if self.parent() and getattr(self.parent(), "_closing", False):
            QTimer.singleShot(0, self.parent().close)
