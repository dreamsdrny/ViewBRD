"""UI integration: prepare native scene before committing a core transaction."""

import hashlib
from pathlib import Path

from PySide6.QtCore import QObject, Qt
from PySide6.QtWidgets import QFileDialog, QMessageBox, QToolBar, QScrollArea, QProgressDialog

from ...adapters import default_registry
from ...design import DesignDocument
from ...domain.errors import BoardError
from ...editing import Editor
from ...editing.commands import SetPlacement, SetLocked, AddTrack, DeleteTrack
from ...rendering.native import NativeRenderer
from ...services.queries import BoardIndex
from ...services.measurement import MeasurementEngine
from ..tools.layout import LayoutTool
from .panel import LayoutPanel
from .features_panel import FeatureController
from ...runtime.branding import APP_NAME


class LayoutController(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.registry = default_registry()
        self.editor = None
        self.project_path = ""
        self.native_worker = None
        self.native_progress = None
        self._native_error = ""
        self.close_after_native = False
        self.tool = LayoutTool(self)
        window.canvas.layout_tool = self.tool
        self.panel = LayoutPanel()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(self.panel)
        self.tab_index = window.explorer_tabs.addTab(scroll, "Layout")
        self.features = FeatureController(self)
        toolbar = QToolBar("Layout 编辑")
        toolbar.setObjectName("layoutToolbar")
        toolbar.setMovable(False)
        window.addToolBarBreak()
        window.addToolBar(toolbar)
        self.edit_action = window.action("布局编辑", self.set_enabled, "Ctrl+E", True)
        self.route_action = window.action("45° 布线", self.set_route, "T", True)
        self.rotate_action = window.action("旋转 90°", self.rotate, "R")
        self.undo_action = window.action("撤销", lambda: self.travel(False), "Ctrl+Z")
        self.redo_action = window.action("重做", lambda: self.travel(True), "Ctrl+Y")
        self.save_action = window.action("保存工程", self.save, "Ctrl+S")
        self.save_as_action = window.action(
            "工程另存为…", lambda: self.save(save_as=True), "Ctrl+Shift+S"
        )
        self.native_save_action = window.action("另存原生 BRD（独立实验性子集）…", self.save_native)
        self.delete_action = window.action("删除新增走线", self.delete_route, "Delete")
        for action in (
            self.edit_action,
            self.route_action,
            self.rotate_action,
            self.undo_action,
            self.redo_action,
            self.save_action,
        ):
            toolbar.addAction(action)
        menu = window.menuBar().addMenu("Layout")
        for action in (
            self.edit_action,
            self.route_action,
            self.rotate_action,
            self.delete_action,
            self.undo_action,
            self.redo_action,
            self.save_action,
            self.save_as_action,
        ):
            menu.addAction(action)
        menu.addAction(window.action("导出修改集…", self.export_changes))
        menu.addAction(window.action("表面开窗 / 铜区 / 盲埋孔", self.show_features))
        menu.addAction(self.native_save_action)
        self.panel.apply.clicked.connect(self.apply_position)
        self.panel.lock.clicked.connect(self.toggle_locked)
        window.canvas.selected.connect(self.selection_changed)
        self.update_actions()

    @property
    def enabled(self):
        return self.edit_action.isChecked() and self.editor is not None

    def bind(self, board, document=None):
        self.tool.cancel()
        self.edit_action.setChecked(False)
        self.route_action.setChecked(False)
        self.project_path = ""
        try:
            self.editor = Editor(document or DesignDocument(board))
            skipped = len(self.editor.document.uneditable_components)
            self.panel.state.setText(
                f"工程未修改；{skipped} 个空/重复位号元件不可编辑。导入几何存在近似，非制造数据库。"
            )
        except BoardError as exc:
            self.editor = None
            self.panel.state.setText("仅查看：" + str(exc))
        self.panel.layer.clear()
        for layer in board.layers:
            if layer.kind == "copper" and layer.id not in board.import_report.get(
                "negative_layers", []
            ):
                self.panel.layer.addItem(layer.name, layer.id)
        self.panel.net.clear()
        self.panel.net.addItems(board.nets)
        self.features.bind(board)
        self.selection_changed(-1)
        self.update_actions()

    def remember_source(self, path):
        if not self.editor:
            return
        path = Path(path).resolve()
        if path.suffix.lower() == ".evpcb":
            self.project_path = str(path)
        elif not self.editor.document.source_sha256:
            self.editor.document.source_path = str(path)
            self.editor.document.source_sha256 = hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
        self.update_actions()

    def set_enabled(self, enabled):
        if not self.editor:
            self.edit_action.setChecked(False)
            return
        if enabled and (self.window.loader or self.window.measure_worker or self.native_worker):
            self.edit_action.setChecked(False)
            self.error("导入/测量进行中，请稍后编辑")
            return
        self.edit_action.setChecked(enabled)
        self.tool.cancel()
        if enabled:
            self.window.measure_action.setChecked(False)
            self.window.edge_action.setChecked(False)
            self.window.set_point_mode(False)
            self.window.set_edge_mode(False)
            self.window.visibility_dock.show()
            self.window.explorer_tabs.setCurrentIndex(self.tab_index)
        else:
            self.route_action.setChecked(False)
        self.update_actions()
        self.window.canvas.update()
        self.window.statusBar().showMessage(
            "Layout：拖动元件 / R 旋转 / T 基础布线 / Ctrl+S 保存工程；未进行 DRC"
            if self.enabled
            else "查看模式；原始 BRD 不修改，Layout 菜单可开启编辑"
        )

    def set_route(self, enabled):
        self.set_enabled(True)
        self.route_action.setChecked(bool(enabled and self.enabled))
        self.tool.cancel()

    def show_features(self):
        self.set_enabled(True)
        self.route_action.setChecked(False)
        self.tool.cancel()
        self.window.explorer_tabs.setCurrentIndex(self.features.index)

    def selected_owner(self):
        index = self.window.canvas.selection
        if (
            self.editor
            and self.window.board
            and 0 <= index < len(self.window.board.objects)
        ):
            return self.editor.document.owner(self.window.board.objects[index].id)
        return None

    def selection_changed(self, index):
        owner = self.selected_owner()
        if owner:
            pose = self.editor.document.placements[owner]
            self.panel.selection.setText(
                f"{pose.refdes} · {'已锁定' if pose.locked else '可布局'}"
            )
            for spin, value in (
                (self.panel.x, pose.x),
                (self.panel.y, pose.y),
                (self.panel.angle, pose.rotation),
            ):
                spin.setValue(value)
        else:
            self.panel.selection.setText("选择元件或其焊盘；只有明确归属的子对象才联动")
        self.panel.apply.setEnabled(bool(owner and self.enabled))
        self.panel.lock.setEnabled(bool(owner and self.enabled))

    def prepare(self, document):
        board = document.to_board()
        for layer in board.layers:
            display = self.window.layer_by_id.get(layer.id)
            if display:
                layer.color, layer.visible = display.color, display.visible
        from ...importers.board_json import board_from_dict, board_to_dict

        board = board_from_dict(board_to_dict(board))
        renderer = NativeRenderer()
        try:
            renderer.set_board(board)
            old = self.window.canvas.renderer
            for layer in board.layers:
                if layer.id not in old.layer_ids:
                    continue
                renderer.set_layer(layer.id, bool(old.visible[old.layer_ids[layer.id]]))
                renderer.set_layer_opacity(layer.id, old.layer_opacity[layer.id])
                renderer.set_layer_kinds(layer.id, old.layer_masks[layer.id])
                renderer.recolor(layer.id, self.window.layer_by_id[layer.id].color)
            renderer.set_style(
                active_layer=old.active_layer,
                pour_mode=old.pour_mode,
                opacity=old.pour_opacity,
            )
            renderer.set_pick_filter(self.window.pick_mask)
            return board, renderer
        except Exception:
            renderer.close()
            raise

    def present(self, prepared):
        if prepared is None:
            return
        board, renderer = prepared
        win, canvas = self.window, self.window.canvas
        view = canvas.cx, canvas.cy, canvas.scale, canvas.bottom_view
        selected = (
            win.board.objects[canvas.selection].id if canvas.selection >= 0 else None
        )
        old_masks = dict(win.display_panel.masks)
        old_layers = set(win.layer_by_id)
        canvas.set_board(board, renderer)
        canvas.cx, canvas.cy, canvas.scale, canvas.bottom_view = view
        win.board = board
        win.board_index = BoardIndex(board)
        win.net_indices = win.board_index.net_indices
        win.bounds_cache = [None] * len(board.objects)
        win.measure_engine = MeasurementEngine(board)
        win.measurements = []
        win.edge_summary.hide()
        win.notes.setPlainText(
            "来源：" + board.source + "\n\n" + "\n".join(board.warnings)
        )
        a, b, c, d = board.bounds()
        win.summary.setText(
            f"{board.name}\n\n{c - a:.2f} × {d - b:.2f} mm\n"
            f"{sum(l.kind == 'copper' for l in board.layers)} copper layers · {len(board.objects):,} objects\n"
            f"{len(board.components)} components · {len(board.nets)} nets"
        )
        win.find_objects()
        # Opening creation can add a previously absent mask layer; undo can remove it.
        if old_layers != {l.id for l in board.layers}:
            from PySide6.QtWidgets import QTreeWidgetItem
            from PySide6.QtCore import Qt

            win.layers.blockSignals(True)
            win.layers.clear()
            for layer in board.layers:
                item = QTreeWidgetItem([layer.name, ""])
                item.setData(0, Qt.ItemDataRole.UserRole, layer.id)
                item.setToolTip(0, layer.name)
                item.setCheckState(
                    0,
                    Qt.CheckState.Checked
                    if renderer.visible[renderer.layer_ids[layer.id]]
                    else Qt.CheckState.Unchecked,
                )
                win.layers.addTopLevelItem(item)
                win.layer_defaults.setdefault(layer.id, (layer.visible, layer.color))
            win.display_panel.bind_board(board)
            win.layers.blockSignals(False)
            win._last_display = None
            win.update_layer_controls(None)
        win.layer_by_id = {layer.id: layer for layer in board.layers}
        win.display_panel.board = board
        from collections import Counter

        win.display_panel.counts = Counter((o.layer, o.kind) for o in board.objects)
        from ...services.display import ALL_TYPES

        win.display_panel.masks = {
            l.id: old_masks.get(l.id, ALL_TYPES) for l in board.layers
        }
        win.display_panel.sync_matrix()
        counts = Counter(o.layer for o in board.objects)
        for row, layer in enumerate(board.layers):
            win.layers.topLevelItem(row).setText(1, str(counts[layer.id]))
        canvas.selection = next(
            (i for i, o in enumerate(board.objects) if o.id == selected), -1
        )
        win.inspect(canvas.selection)
        self.selection_changed(canvas.selection)
        self.update_actions()
        canvas.invalidate()

    def execute(self, command):
        if not self.enabled or self.window.loader or self.window.measure_worker or self.native_worker:
            self.error("请先开启布局编辑，并等待导入/测量结束")
            return False
        try:
            prepared = self.editor.execute(command, self.prepare)
            self.present(prepared)
            self.panel.state.setText(
                "已修改布局/几何；未自动避让、连接或填铜，盲埋孔工艺未验证。不是 DRC 通过。"
            )
            return True
        except (BoardError, OSError, RuntimeError) as exc:
            self.error(str(exc))
            return False

    def place(self, owner, x, y, rotation=None):
        if not self.editor or owner not in self.editor.document.placements:
            self.error("未选择可编辑元件")
            return False
        pose = self.editor.document.placements[owner]
        return self.execute(
            SetPlacement(owner, x, y, pose.rotation if rotation is None else rotation)
        )

    def apply_position(self):
        owner = self.selected_owner()
        if owner:
            self.place(
                owner,
                self.panel.x.value(),
                self.panel.y.value(),
                self.panel.angle.value(),
            )

    def rotate(self):
        self.tool.cancel()
        owner = self.selected_owner()
        if owner:
            pose = self.editor.document.placements[owner]
            self.place(owner, pose.x, pose.y, pose.rotation + 90)

    def toggle_locked(self):
        self.tool.cancel()
        owner = self.selected_owner()
        if owner:
            self.execute(
                SetLocked(owner, not self.editor.document.placements[owner].locked)
            )

    def add_route(self, start, end):
        layer = self.panel.layer.currentData()
        renderer = self.window.canvas.renderer
        from ...services.display import TYPE_BITS

        if (
            not layer
            or not renderer.visible[renderer.layer_ids[layer]]
            or renderer.layer_opacity[layer] <= 0
            or not renderer.layer_masks[layer] & TYPE_BITS["track"]
        ):
            self.error(
                "请先在显示面板打开目标铜层、走线显示及不透明度，避免添加不可见走线"
            )
            return False
        return self.execute(
            AddTrack(
                self.panel.layer.currentData(),
                self.panel.net.currentText(),
                start,
                end,
                self.panel.width.value(),
            )
        )

    def delete_route(self):
        index = self.window.canvas.selection
        if self.editor and index >= 0:
            self.execute(DeleteTrack(self.window.board.objects[index].id))

    def travel(self, redo):
        if not self.editor or self.window.loader or self.window.measure_worker or self.native_worker:
            return
        self.tool.cancel()
        try:
            self.present((self.editor.redo if redo else self.editor.undo)(self.prepare))
        except (BoardError, OSError, RuntimeError) as exc:
            self.error(str(exc))

    def save(self, checked=False, *, save_as=False):
        if not self.editor:
            return False
        path = self.project_path if not save_as else ""
        if not path:
            path, _ = QFileDialog.getSaveFileName(
                self.window, "保存布局工程（不写回 BRD）", self.window.board.name + ".evpcb", "Evan Layout (*.evpcb)",
            )
        if not path:
            return False
        try:
            self.registry.save("evan-project", self.editor.document, path)
            self.project_path = str(Path(path).resolve())
            self.editor.mark_saved()
            self.update_actions()
            self.window.statusBar().showMessage("布局工程已保存：" + str(path))
            return True
        except (BoardError, OSError) as exc:
            self.error(str(exc))
            return False

    def save_native(self):
        if not self.editor or self.native_worker or self.window.loader or self.window.measure_worker:
            self.error("请打开原生 BRD，完成导入/测量后再保存")
            return
        source = self.editor.document.source_path
        if not source or Path(source).suffix.lower() != ".brd":
            self.error("独立保存需要原始 BRD 与哈希，演示板/显示 JSON 无法重建完整 BRD")
            return
        if not self.editor.document.has_geometry_edits() and not self.editor.document.moved():
            self.error("没有几何修改，无需另存实验性 BRD；普通备份请复制原文件")
            return
        answer = QMessageBox.warning(
            self.window, "独立 BRD 写入 · 实验性",
            "不调用 Cadence。当前仅支持受限的 Allegro 17.x 静态正片铜皮、以及源板已存在完全匹配 padstack 的孔。\n"
            "动态填铜/负片/任意新焊盘栈/移动元件/新增走线等不支持，遇到会拒绝保存，绝不忽略。\n"
            "只通过本软件重新解析及几何核验，尚未验证其他 CAD 的数据库完整性或制造有效性。\n"
            "请只作实验并保留 .evpcb 工程，不用于生产。确认另存新文件？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        path, _ = QFileDialog.getSaveFileName(self.window, "另存实验性原生 BRD（不覆盖原板）", Path(source).stem + "_edited.brd", "Allegro BRD (*.brd)")
        if not path:
            return
        from ...services.native_save_worker import NativeSaveWorker

        self.tool.cancel()
        self.edit_action.setChecked(False)
        self.route_action.setChecked(False)
        self._native_error = ""
        self.native_progress = QProgressDialog("读取原板并核验支持的操作…", "取消", 0, 0, self.window)
        self.native_progress.setWindowTitle("独立 BRD 实验写入")
        self.native_progress.setWindowModality(Qt.WindowModality.WindowModal)
        self.native_progress.setMinimumDuration(0)
        worker = NativeSaveWorker(self.editor.document, path, self.window)
        self.native_worker = worker
        self.native_progress.canceled.connect(worker.requestInterruption)
        worker.progress.connect(self.native_progress.setLabelText)
        worker.ready.connect(lambda saved: self.window.statusBar().showMessage("已另存实验性 BRD：" + saved + "；未完成数据库/制造认证"))
        worker.failed.connect(self.native_save_failed)
        worker.finished.connect(self.native_save_finished)
        self.update_actions()
        worker.start()

    def native_save_failed(self, message):
        self._native_error = message
        self.error("未发布 BRD：" + message)

    def native_save_finished(self):
        if self.native_progress:
            self.native_progress.close()
            self.native_progress.deleteLater()
        self.native_progress = None
        worker, self.native_worker = self.native_worker, None
        worker.deleteLater()
        self.update_actions()
        if self.close_after_native:
            self.close_after_native = False
            self.window.close()
        elif self.window._closing:
            self.window.close()
        elif self._native_error:
            QMessageBox.warning(self.window, "原生保存未完成，原板保持不变", self._native_error)

    def export_changes(self):
        if not self.editor:
            return
        path, _ = QFileDialog.getSaveFileName(
            self.window,
            "导出修改集（不是 BRD）",
            "layout.changes.json",
            "Change set (*.changes.json)",
        )
        if path:
            try:
                self.registry.save("change-set", self.editor.document, path)
            except (BoardError, OSError) as exc:
                self.error(str(exc))

    def confirm_discard(self):
        if not self.editor or not self.editor.dirty:
            return True
        answer = QMessageBox.warning(
            self.window,
            "布局尚未保存",
            "保存布局工程后再继续？原 BRD 不会被修改。",
            QMessageBox.StandardButton.Save
            | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Save:
            return self.save()
        return answer == QMessageBox.StandardButton.Discard

    def error(self, text):
        self.panel.state.setText(text)
        self.features.status.setText(text)
        self.window.statusBar().showMessage(text)

    def update_actions(self):
        available = self.editor is not None and self.native_worker is None
        for action in (
            self.edit_action,
            self.route_action,
            self.save_action,
            self.save_as_action,
        ):
            action.setEnabled(available)
        self.undo_action.setEnabled(available and self.editor.can_undo)
        self.redo_action.setEnabled(available and self.editor.can_redo)
        self.rotate_action.setEnabled(available and self.enabled)
        self.delete_action.setEnabled(available and self.enabled)
        self.native_save_action.setEnabled(available and not self.window.loader and not self.window.measure_worker)
        if self.window.board:
            dirty = " *" if available and self.editor.dirty else ""
            self.window.setWindowTitle(f"{APP_NAME} · {self.window.board.name}{dirty}")
        from ... import __version__

        self.window.badge.setText(
            f"  {'LAYOUT' if self.enabled else 'VIEW'} / v{__version__} / 原 BRD 只读  "
        )
        self.selection_changed(self.window.canvas.selection)
