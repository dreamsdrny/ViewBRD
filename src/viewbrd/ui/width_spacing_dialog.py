"""Modeless width / spacing query dialog over the currently loaded board.

Width tab: per-layer width table (manual pick or typed value) -> matched
track list with canvas highlight and locate. Spacing tab: same-layer
copper pairs matching a target distance, located on the canvas. All
results refer to the imported 2D model, never design rules or DRC.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressDialog,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..domain.errors import BoardError
from ..services.spacing_worker import SpacingWorker
from ..services.width_spacing import (
    MIL_MM,
    SpacingHit,
    WidthRow,
    find_width_matches,
    track_length_mm,
    width_table,
)

DISPLAY_CAP = 500
HIGHLIGHT_CAP = 2000


class WidthSpacingDialog(QDialog):
    def __init__(self, main_window):
        super().__init__(main_window)
        self.main = main_window
        self.setWindowTitle("线宽 / 线距查询 · 基于导入几何，非设计规则")
        self.setModal(False)
        self.resize(780, 600)
        self.worker = None
        self.progress = None
        self._worker_board = None
        self._board = None
        self._width_rows: list[WidthRow] = []
        self._width_matches: list[int] = []
        self._spacing_hits: list[SpacingHit] = []

        layout = QVBoxLayout(self)
        header = QHBoxLayout()
        header.addWidget(QLabel("单位："))
        self.unit = QComboBox()
        self.unit.addItems(["mm", "mil"])
        self.unit.setCurrentText(getattr(main_window.canvas, "units", "mm"))
        self._unit = self.unit.currentText()
        header.addWidget(self.unit)
        header.addStretch(1)
        layout.addLayout(header)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_width_tab(), "线宽查询")
        self.tabs.addTab(self._build_spacing_tab(), "线距查询")
        layout.addWidget(self.tabs)
        # Connected after the tabs exist: the handler rewrites every spin box.
        self.unit.currentTextChanged.connect(self.unit_changed)
        note = QLabel(
            "查询基于当前导入的二维几何近似，非 DRC/DFM，也不是原设计规则数值；"
            "画布高亮随文件切换自动清除，Esc 或 Ctrl+H 也可清除。"
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self.bind_board()

    # ---------- shared helpers ----------

    def _to_mm(self, value: float) -> float:
        return value * (MIL_MM if self._unit == "mil" else 1.0)

    def _from_mm(self, value: float) -> float:
        return value / (MIL_MM if self._unit == "mil" else 1.0)

    def _fmt(self, mm: float, precision=4) -> str:
        return f"{self._from_mm(mm):.{precision}f} {self._unit}"

    def _fmt_both(self, mm: float) -> str:
        return f"{mm:.4g} mm · {mm / MIL_MM:.4g} mil"

    def _spin(self, value: float, maximum=500.0) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setMaximum(maximum)
        self._style_spin(spin)
        spin.setValue(value)
        return spin

    def _style_spin(self, spin: QDoubleSpinBox):
        if self._unit == "mil":
            spin.setDecimals(2)
            spin.setSingleStep(0.1)
            spin.setSuffix(" mil")
        else:
            spin.setDecimals(4)
            spin.setSingleStep(0.01)
            spin.setSuffix(" mm")

    def unit_changed(self, unit):
        old = self._unit
        self._unit = unit
        for spin in (
            self.width_value,
            self.width_tolerance,
            self.spacing_value,
            self.spacing_tolerance,
        ):
            mm = spin.value() * (MIL_MM if old == "mil" else 1.0)
            self._style_spin(spin)
            spin.setValue(mm / (MIL_MM if unit == "mil" else 1.0))
        self.refresh_width_table()
        self.refresh_width_results()
        self.refresh_spacing_results()

    @staticmethod
    def _configure_table(table: QTableWidget):
        table.verticalHeader().hide()
        table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents
        )

    @staticmethod
    def _add_result_row(table: QTableWidget, cells, user_data):
        table.insertRow(table.rowCount())
        row = table.rowCount() - 1
        for column, cell in enumerate(cells):
            cell.setData(Qt.ItemDataRole.UserRole, user_data)
            cell.setFlags(cell.flags() & ~Qt.ItemFlag.ItemIsEditable)
            table.setItem(row, column, cell)

    # ---------- board binding ----------

    def bind_board(self):
        board = self.main.board
        if board is self._board:
            return
        self._board = board
        if self.worker is not None:
            self.worker.requestInterruption()
        self._width_matches = []
        self._spacing_hits = []
        self._width_rows = width_table(board) if board else []
        track_counts = {}
        if board:
            for obj in board.objects:
                if obj.kind == "track":
                    track_counts[obj.layer] = track_counts.get(obj.layer, 0) + 1
        for combo in (self.width_layer, self.spacing_layer):
            combo.blockSignals(True)
            combo.clear()
            combo.addItem("全部铜层", "")
            if board:
                for layer in board.layers:
                    if layer.kind == "copper":
                        count = track_counts.get(layer.id, 0)
                        combo.addItem(f"{layer.name}（{count} 段走线）", layer.id)
            combo.blockSignals(False)
        for combo in (self.net_a, self.net_b):
            combo.blockSignals(True)
            combo.clear()
            if board:
                for net in board.nets:
                    combo.addItem(net)
            combo.setEditText("")
            combo.blockSignals(False)
        self.refresh_width_table()
        self.width_results.setRowCount(0)
        self.spacing_results.setRowCount(0)
        self.width_count.setText("选择线宽档位或输入目标值后查询")
        self.spacing_count.setText("设置目标间距后查询")
        self.spacing_notes.setText("")
        self.width_layer.setCurrentIndex(0)
        self.spacing_layer.setCurrentIndex(0)

    def showEvent(self, event):
        self.bind_board()
        super().showEvent(event)

    def closeEvent(self, event):
        if self.worker is not None:
            self.worker.requestInterruption()
        if self.progress is not None:
            self.progress.reset()
            self.progress.close()
            self.progress = None
        super().closeEvent(event)

    # ---------- width tab ----------

    def _build_width_tab(self) -> QWidget:
        page = QWidget()
        form = QVBoxLayout(page)
        form.setContentsMargins(6, 6, 6, 6)
        layer_row = QHBoxLayout()
        layer_row.addWidget(QLabel("铜层："))
        self.width_layer = QComboBox()
        self.width_layer.currentIndexChanged.connect(self.refresh_width_table)
        layer_row.addWidget(self.width_layer, 1)
        form.addLayout(layer_row)

        table_group = QGroupBox("该层现有线宽档位（0.1 µm 分组，点击即查询）")
        table_layout = QVBoxLayout(table_group)
        self.width_table = QTableWidget(0, 4)
        self.width_table.setHorizontalHeaderLabels(["线宽", "段数", "总长", "层"])
        self._configure_table(self.width_table)
        self.width_table.cellClicked.connect(self.pick_width_row)
        table_layout.addWidget(self.width_table)
        form.addWidget(table_group)

        value_row = QHBoxLayout()
        value_row.addWidget(QLabel("目标线宽："))
        self.width_value = self._spin(0.0)
        value_row.addWidget(self.width_value)
        value_row.addWidget(QLabel("公差："))
        self.width_tolerance = self._spin(0.001, 10.0)
        value_row.addWidget(self.width_tolerance)
        self.width_query = QPushButton("查询")
        self.width_query.clicked.connect(self.run_width_query)
        value_row.addWidget(self.width_query)
        value_row.addStretch(1)
        form.addLayout(value_row)

        self.width_count = QLabel("选择线宽档位或输入目标值后查询")
        form.addWidget(self.width_count)

        results_group = QGroupBox("匹配走线（点击行定位画布，查询时自动全部高亮）")
        results_layout = QVBoxLayout(results_group)
        self.width_results = QTableWidget(0, 5)
        self.width_results.setHorizontalHeaderLabels(["对象", "网络", "层", "线宽", "长度"])
        self._configure_table(self.width_results)
        self.width_results.cellClicked.connect(self.locate_width_row)
        results_layout.addWidget(self.width_results)
        form.addWidget(results_group, 1)

        buttons = QHBoxLayout()
        self.width_highlight_all = QPushButton("全部高亮")
        self.width_highlight_all.clicked.connect(self.highlight_all_width)
        buttons.addWidget(self.width_highlight_all)
        self.width_clear = QPushButton("清除高亮")
        self.width_clear.clicked.connect(self.clear_query_overlays)
        buttons.addWidget(self.width_clear)
        buttons.addStretch(1)
        form.addLayout(buttons)
        return page

    def refresh_width_table(self):
        self.width_table.setRowCount(0)
        if not hasattr(self, "width_layer"):
            return
        layer = self.width_layer.currentData() or ""
        names = {l.id: l.name for l in (self._board.layers if self._board else [])}
        for row in self._width_rows:
            if layer and row.layer_id != layer:
                continue
            cells = [
                self._fmt_both(row.width_mm),
                str(row.count),
                self._fmt(row.total_mm, 3),
                row.layer_name or names.get(row.layer_id, row.layer_id),
            ]
            self._add_result_row(self.width_table, [QTableWidgetItem(c) for c in cells], None)

    def pick_width_row(self, row, column):
        layer = self.width_layer.currentData() or ""
        rows = [r for r in self._width_rows if not layer or r.layer_id == layer]
        if 0 <= row < len(rows):
            self.width_value.setValue(self._from_mm(rows[row].width_mm))
            self.run_width_query()

    def run_width_query(self):
        board = self.main.board
        if not board:
            return
        try:
            matches = find_width_matches(
                board,
                self.width_layer.currentData() or "",
                self._to_mm(self.width_value.value()),
                self._to_mm(self.width_tolerance.value()),
            )
        except BoardError as exc:
            self.width_count.setText("查询失败：" + str(exc))
            return
        self._width_matches = matches
        highlighted = self._apply_highlight(matches)
        self.refresh_width_results()
        if matches:
            extra = f"（超过 {HIGHLIGHT_CAP} 段的部分未高亮）" if highlighted < len(matches) else ""
            self.width_count.setText(f"匹配 {len(matches)} 段走线 · 已高亮 {highlighted} 段{extra}")
        else:
            self.width_count.setText("没有匹配的走线：调整目标值、公差或铜层")

    def refresh_width_results(self):
        board = self._board
        self.width_results.setRowCount(0)
        if not board:
            return
        for index in self._width_matches[:DISPLAY_CAP]:
            obj = board.objects[index]
            cells = [
                QTableWidgetItem(obj.id),
                QTableWidgetItem(obj.net or "—"),
                QTableWidgetItem(obj.layer),
                QTableWidgetItem(self._fmt(obj.width)),
                QTableWidgetItem(self._fmt(track_length_mm(obj), 3)),
            ]
            self._add_result_row(self.width_results, cells, index)
        if len(self._width_matches) > DISPLAY_CAP:
            self.width_count.setText(
                f"匹配 {len(self._width_matches)} 段 · 列表显示前 {DISPLAY_CAP} 段"
            )

    def locate_width_row(self, row, column):
        item = self.width_results.item(row, 0)
        if item is not None:
            self.main.locate_index(item.data(Qt.ItemDataRole.UserRole))

    def highlight_all_width(self):
        if self._width_matches:
            self._apply_highlight(self._width_matches)
        self.main.canvas.update()

    def _apply_highlight(self, indices) -> int:
        canvas = self.main.canvas
        canvas.query_indices = list(indices[:HIGHLIGHT_CAP])
        canvas.update()
        return len(canvas.query_indices)

    def clear_query_overlays(self):
        canvas = self.main.canvas
        canvas.query_indices = []
        canvas.query_pair = None
        canvas.update()

    # ---------- spacing tab ----------

    def _build_spacing_tab(self) -> QWidget:
        page = QWidget()
        form = QVBoxLayout(page)
        form.setContentsMargins(6, 6, 6, 6)
        layer_row = QHBoxLayout()
        layer_row.addWidget(QLabel("铜层："))
        self.spacing_layer = QComboBox()
        layer_row.addWidget(self.spacing_layer, 1)
        form.addLayout(layer_row)

        kinds_row = QHBoxLayout()
        kinds_row.addWidget(QLabel("对象类型："))
        self.kind_track = QCheckBox("走线")
        self.kind_track.setChecked(True)
        self.kind_pad = QCheckBox("焊盘")
        self.kind_via = QCheckBox("过孔")
        self.kind_polygon = QCheckBox("铜皮")
        for box in (self.kind_track, self.kind_pad, self.kind_via, self.kind_polygon):
            kinds_row.addWidget(box)
        kinds_row.addStretch(1)
        form.addLayout(kinds_row)

        nets_row = QHBoxLayout()
        nets_row.addWidget(QLabel("网络 A："))
        self.net_a = QComboBox()
        self.net_a.setEditable(True)
        self.net_a.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        nets_row.addWidget(self.net_a)
        nets_row.addWidget(QLabel("网络 B："))
        self.net_b = QComboBox()
        self.net_b.setEditable(True)
        self.net_b.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        nets_row.addWidget(self.net_b)
        form.addLayout(nets_row)

        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("模式："))
        self.spacing_mode = QComboBox()
        self.spacing_mode.addItem("等于目标值 ± 公差", "match")
        self.spacing_mode.addItem("不大于目标值（含更近的）", "max")
        mode_row.addWidget(self.spacing_mode)
        mode_row.addWidget(QLabel("目标间距："))
        self.spacing_value = self._spin(0.0)
        mode_row.addWidget(self.spacing_value)
        mode_row.addWidget(QLabel("公差："))
        self.spacing_tolerance = self._spin(0.001, 10.0)
        mode_row.addWidget(self.spacing_tolerance)
        self.spacing_query = QPushButton("查询")
        self.spacing_query.clicked.connect(self.run_spacing_query)
        mode_row.addWidget(self.spacing_query)
        form.addLayout(mode_row)

        self.spacing_count = QLabel("设置目标间距后查询")
        form.addWidget(self.spacing_count)

        results_group = QGroupBox("匹配对象对（点击行定位两对象与间隙）")
        results_layout = QVBoxLayout(results_group)
        self.spacing_results = QTableWidget(0, 5)
        self.spacing_results.setHorizontalHeaderLabels(
            ["对象 A", "网络 A", "对象 B", "网络 B", "间距"]
        )
        self._configure_table(self.spacing_results)
        self.spacing_results.cellClicked.connect(self.locate_spacing_row)
        results_layout.addWidget(self.spacing_results)
        form.addWidget(results_group, 1)

        self.spacing_notes = QLabel("")
        self.spacing_notes.setWordWrap(True)
        form.addWidget(self.spacing_notes)

        buttons = QHBoxLayout()
        self.spacing_clear = QPushButton("清除定位标记")
        self.spacing_clear.clicked.connect(self.clear_query_overlays)
        buttons.addWidget(self.spacing_clear)
        buttons.addStretch(1)
        form.addLayout(buttons)
        return page

    def run_spacing_query(self):
        board = self.main.board
        if not board or self.worker is not None:
            return
        kinds = tuple(
            kind
            for kind, box in (
                ("track", self.kind_track),
                ("pad", self.kind_pad),
                ("via", self.kind_via),
                ("polygon", self.kind_polygon),
            )
            if box.isChecked()
        )
        if not kinds:
            self.spacing_count.setText("请至少选择一种对象类型")
            return
        params = {
            "layer_id": self.spacing_layer.currentData() or "",
            "target_mm": self._to_mm(self.spacing_value.value()),
            "tolerance_mm": self._to_mm(self.spacing_tolerance.value()),
            "mode": self.spacing_mode.currentData(),
            "kinds": kinds,
            "net_a": self.net_a.currentText().strip(),
            "net_b": self.net_b.currentText().strip(),
            "limit": DISPLAY_CAP,
        }
        progress = QProgressDialog("正在计算线距…", "取消", 0, 0, self)
        progress.setWindowTitle("线距查询")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        progress.show()
        worker = SpacingWorker(board, params, self)
        worker.progressed.connect(self.spacing_progress)
        worker.ready.connect(self.spacing_done)
        worker.failed.connect(self.spacing_failed)
        worker.finished.connect(self.spacing_worker_finished)
        progress.canceled.connect(worker.requestInterruption)
        self.worker = worker
        self.progress = progress
        self._worker_board = board
        worker.start()

    def spacing_progress(self, done, total, phase):
        if self.progress is not None:
            label = "构建几何" if phase == "geometry" else "检查对象对"
            self.progress.setLabelText(f"{label} {done}/{total}…")

    def spacing_done(self, report):
        if self.progress is not None:
            self.progress.reset()
            self.progress.close()
            self.progress = None
        if self._board is not self._worker_board:
            return  # board switched while the query ran; results are stale
        self._spacing_hits = list(report.hits)
        self.refresh_spacing_results()
        if report.hits:
            skipped = f" · 跳过 {report.skipped} 个" if report.skipped else ""
            self.spacing_count.setText(
                f"匹配 {len(report.hits)} 对 · 扫描 {report.scanned} 个铜对象{skipped}"
            )
        else:
            self.spacing_count.setText(
                f"无匹配对象对（扫描 {report.scanned} 个铜对象）：调整目标值、公差或对象类型"
            )
        self.spacing_notes.setText("；".join(report.notes))

    def spacing_failed(self, message):
        if self.progress is not None:
            self.progress.reset()
            self.progress.close()
            self.progress = None
        self.spacing_count.setText("查询失败：" + message)
        self.spacing_notes.setText("")
        QMessageBox.warning(self, "线距查询失败", message)

    def spacing_worker_finished(self):
        worker, self.worker = self.worker, None
        if self.progress is not None:
            self.progress.reset()
            self.progress.close()
            self.progress = None
        if worker is not None:
            worker.deleteLater()
        if self.main._closing:
            self.main.close()

    def refresh_spacing_results(self):
        board = self._board
        self.spacing_results.setRowCount(0)
        if not board:
            return
        for position, hit in enumerate(self._spacing_hits[:DISPLAY_CAP]):
            first = board.objects[hit.first_index]
            second = board.objects[hit.second_index]
            cells = [
                QTableWidgetItem(first.id),
                QTableWidgetItem(hit.first_net or "—"),
                QTableWidgetItem(second.id),
                QTableWidgetItem(hit.second_net or "—"),
                QTableWidgetItem(self._fmt(hit.distance_mm)),
            ]
            self._add_result_row(self.spacing_results, cells, position)

    def locate_spacing_row(self, row, column):
        item = self.spacing_results.item(row, 0)
        if item is None or not self._board:
            return
        position = item.data(Qt.ItemDataRole.UserRole)
        if 0 <= position < len(self._spacing_hits):
            self.locate_hit(self._spacing_hits[position])

    def locate_hit(self, hit: SpacingHit):
        main = self.main
        board = main.board
        if not board:
            return
        # locate_index enables a hidden layer, focuses and inspects each object.
        main.locate_index(hit.first_index)
        main.locate_index(hit.second_index)
        first = board.objects[hit.first_index]
        second = board.objects[hit.second_index]
        a1, b1, c1, d1 = first.bounds()
        a2, b2, c2, d2 = second.bounds()
        main.canvas.focus_bounds((min(a1, a2), min(b1, b2), max(c1, c2), max(d1, d2)), 3)
        main.canvas.selection = hit.first_index
        main.inspect(hit.first_index)
        main.canvas.query_pair = (
            hit.first_index,
            hit.second_index,
            hit.first_point,
            hit.second_point,
            hit.distance_mm,
        )
        main.canvas.update()
