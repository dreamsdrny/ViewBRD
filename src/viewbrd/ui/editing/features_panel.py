"""Explicit numeric geometry editor; all mutations go through core commands."""

import json

from PySide6.QtCore import QObject, Qt
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QFormLayout,
    QLabel,
    QDoubleSpinBox,
    QComboBox,
    QPushButton,
    QPlainTextEdit,
    QTabWidget,
    QScrollArea, QCheckBox, QDialog, QDialogButtonBox, QHBoxLayout, QTableWidget, QTableWidgetItem,
    QMessageBox,
)

from ...domain.errors import BoardError
from ...design.features import mask_layer
from ...editing.features import (
    SetOpening,
    SetCopper,
    ResizeCopper,
    SetVia,
    DeleteFeature,
    BooleanCopper, SetCopperContour,
)


def spin(value=0, minimum=-1_000_000, maximum=1_000_000):
    widget = QDoubleSpinBox()
    widget.setDecimals(4)
    widget.setRange(minimum, maximum)
    widget.setValue(value)
    widget.setSuffix(" mm")
    return widget


class ShapeForm(QWidget):
    def __init__(self, opening):
        super().__init__()
        layout = QVBoxLayout(self)
        note = QLabel(
            "开窗是阻焊层开口，不是钻孔/挖铜。圆半径 0.5 mm 即直径 1 mm。"
            if opening
            else "正片铜皮编辑：新增覆盖铜、修改顶点/孔洞、合并/挖空/裁切。不会自动避让、连通或重新填铜。"
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        form = QFormLayout()
        self.layer, self.net, self.shape = QComboBox(), QComboBox(), QComboBox()
        if opening:
            self.layer.addItem("Top · 顶面阻焊", "top")
            self.layer.addItem("Bottom · 底面阻焊", "bottom")
        form.addRow("表面" if opening else "铜层", self.layer)
        if not opening:
            form.addRow("网络", self.net)
        for text, key in (
            ("圆形（半径）", "circle"),
            ("矩形（宽×高）", "rect"),
            ("自定义多边形", "polygon"),
        ):
            self.shape.addItem(text, key)
        self.x, self.y = spin(), spin()
        self.radius, self.width, self.height = (
            spin(0.5, 0.0001, 10_000),
            spin(1 if opening else 5, 0.0001, 20_000),
            spin(1 if opening else 5, 0.0001, 20_000),
        )
        for label, widget in (
            ("形状", self.shape),
            ("中心 X", self.x),
            ("中心 Y", self.y),
            ("半径（不是直径）", self.radius),
            ("宽", self.width),
            ("高", self.height),
        ):
            form.addRow(label, widget)
        layout.addLayout(form)
        label = QLabel("自定义绝对板坐标（mm），JSON 数组；例如 [[0,0],[2,0],[1,1]]")
        label.setWordWrap(True)
        layout.addWidget(label)
        self.points = QPlainTextEdit("[[0,0],[2,0],[1,1]]")
        self.points.setMaximumHeight(90)
        layout.addWidget(self.points)
        self.target = QLabel("未读取选中对象；可新增")
        self.target.setTextFormat(Qt.TextFormat.PlainText)
        self.target.setWordWrap(True)
        layout.addWidget(self.target)
        self.load = QPushButton(
            "读取选中开窗 / 铜焊盘中心" if opening else "读取选中铜区"
        )
        self.add = QPushButton("新增开窗" if opening else "新增铜区")
        self.apply = QPushButton(
            "替换选中开窗" if opening else "替换选中铜区外轮廓（无孔洞）"
        )
        for button in (self.load, self.add, self.apply):
            layout.addWidget(button)
        self.resize = QPushButton("按宽高缩放选中铜区（保留孔洞）")
        if not opening:
            layout.addWidget(self.resize)
            self.contour_edit = QPushButton("编辑铜皮顶点 / 孔洞…")
            layout.addWidget(self.contour_edit)
            self.boolean_mode = QComboBox()
            for title, key in (("合并覆盖到选中铜皮（保留未覆盖孔洞）", "union"),
                               ("从选中铜皮挖空", "difference"), ("仅保留与选中铜皮重叠部分", "intersection")):
                self.boolean_mode.addItem(title, key)
            layout.addWidget(self.boolean_mode)
            self.boolean_apply = QPushButton("用上方圆/矩形/多边形执行铜皮操作")
            layout.addWidget(self.boolean_apply)
        layout.addStretch(1)
        self.shape.currentIndexChanged.connect(self.update_shape_controls)
        self.update_shape_controls()

    def update_shape_controls(self):
        shape = self.shape.currentData()
        for widget in (self.x, self.y):
            widget.setEnabled(shape != "polygon")
        self.radius.setEnabled(shape == "circle")
        self.points.setEnabled(shape == "polygon")
        # Copper resize uses width/height independent of replacement shape.
        self.width.setToolTip("矩形尺寸；铜区缩放也使用此宽度")
        self.height.setToolTip("矩形尺寸；铜区缩放也使用此高度")

    def geometry(self):
        points = ()
        if self.shape.currentData() == "polygon":
            try:
                points = json.loads(self.points.toPlainText())
                if not isinstance(points, list):
                    raise ValueError("顶点需为数组")
            except (ValueError, RecursionError) as exc:
                raise BoardError(f"自定义轮廓 JSON 无效：{exc}") from exc
        return dict(
            x=self.x.value(),
            y=self.y.value(),
            shape=self.shape.currentData(),
            radius=self.radius.value(),
            width=self.width.value(),
            height=self.height.value(),
            points=points,
        )


class ViaForm(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        note = QLabel(
            "盲孔：外层→内层或内层→外层；埋孔：内层→内层。仅实际跨度铜层显示，不自动开阻焊、不校验压合/激光工艺。"
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        form = QFormLayout()
        self.x, self.y = spin(), spin()
        self.diameter, self.drill = spin(0.6, 0.0001, 100), spin(0.3, 0.0001, 100)
        self.start, self.end, self.net, self.kind = (
            QComboBox(),
            QComboBox(),
            QComboBox(),
            QComboBox(),
        )
        for text, key in (("盲孔", "blind"), ("埋孔", "buried"), ("通孔", "through")):
            self.kind.addItem(text, key)
        for label, widget in (
            ("孔类型", self.kind),
            ("X", self.x),
            ("Y", self.y),
            ("铜焊盘直径", self.diameter),
            ("钻孔直径", self.drill),
            ("起始铜层（上）", self.start),
            ("终止铜层（下）", self.end),
            ("网络", self.net),
        ):
            form.addRow(label, widget)
        layout.addLayout(form)
        self.target = QLabel("只修改本程序新增孔；原板 padstack 不猜测")
        self.target.setWordWrap(True)
        self.target.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.target)
        self.load, self.add, self.apply = (
            QPushButton("读取孔参数 / 对象中心（原板孔仅作模板）"),
            QPushButton("新增孔"),
            QPushButton("修改选中新增孔"),
        )
        for button in (self.load, self.add, self.apply):
            layout.addWidget(button)
        self.place_on_canvas = QCheckBox("画布点选放孔（按当前参数，Esc 取消）")
        layout.addWidget(self.place_on_canvas)
        self.span_summary = QLabel("指定真实起止铜层；孔类型必须与层跨度一致。")
        self.span_summary.setWordWrap(True)
        layout.addWidget(self.span_summary)
        for combo in (self.start, self.end, self.kind):
            combo.currentIndexChanged.connect(self.update_span_summary)
        layout.addStretch(1)

    def update_span_summary(self):
        start, end = self.start.currentIndex(), self.end.currentIndex()
        total = self.start.count()
        if start < 0 or end < 0 or start >= end:
            self.span_summary.setText("无效跨度：起始铜层必须位于终止铜层之前。")
            return
        actual = "through" if start == 0 and end == total - 1 else "blind" if start == 0 or end == total - 1 else "buried"
        title = {"through": "通孔", "blind": "盲孔", "buried": "埋孔"}[actual]
        self.span_summary.setText(f"实际跨度 {end-start+1} 个铜层，属于{title}。" + ("参数有效；工艺及连接未验证。" if self.kind.currentData() == actual else "所选孔类型不符，请修改。"))


class CopperContourDialog(QDialog):
    """Numeric ring editor, retaining every original void until explicitly edited."""

    def __init__(self, entity, parent=None):
        super().__init__(parent)
        self.setWindowTitle("铜皮轮廓 / 孔洞顶点（mm）")
        self.resize(660, 560)
        self.rings = [[tuple(p) for p in entity.points], *[[tuple(p) for p in ring] for ring in entity.holes]]
        self.current_ring = 0
        self.validated = None
        layout = QVBoxLayout(self)
        note = QLabel("外轮廓与每个孔洞分别编辑；自交、越界孔洞、空轮廓不能提交。不自动避让/重新填铜，不修改原 BRD。")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.ring_combo = QComboBox()
        self.ring_combo.currentIndexChanged.connect(self.change_ring)
        layout.addWidget(self.ring_combo)
        self.table = QTableWidget(0, 2)
        self.table.setHorizontalHeaderLabels(["X (mm)", "Y (mm)"])
        self.table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table, 1)
        row = QHBoxLayout()
        for title, callback in (("增加顶点", self.add_vertex), ("删除顶点", self.remove_vertex),
                                ("增加孔洞", self.add_hole), ("删除当前孔洞", self.remove_hole)):
            button = QPushButton(title)
            button.clicked.connect(callback)
            row.addWidget(button)
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.refresh()

    def read_ring(self):
        points = []
        try:
            for row in range(self.table.rowCount()):
                points.append(tuple(float(self.table.item(row, col).text()) for col in (0, 1)))
        except (AttributeError, ValueError):
            raise BoardError("顶点的 X/Y 必须都是数字") from None
        return points

    def save_ring(self):
        self.rings[self.current_ring] = self.read_ring()

    def refresh(self):
        self.ring_combo.blockSignals(True)
        self.ring_combo.clear()
        self.ring_combo.addItems(["外轮廓"] + [f"孔洞 {i}" for i in range(1, len(self.rings))])
        self.ring_combo.setCurrentIndex(self.current_ring)
        self.ring_combo.blockSignals(False)
        self.table.setRowCount(len(self.rings[self.current_ring]))
        for row, point in enumerate(self.rings[self.current_ring]):
            for col, value in enumerate(point):
                self.table.setItem(row, col, QTableWidgetItem(repr(float(value))))

    def change_ring(self, index):
        if index < 0 or index == self.current_ring:
            return
        try:
            self.save_ring()
        except BoardError as exc:
            self.ring_combo.blockSignals(True)
            self.ring_combo.setCurrentIndex(self.current_ring)
            self.ring_combo.blockSignals(False)
            QMessageBox.warning(self, "不能切换轮廓", str(exc))
            return
        self.current_ring = index
        self.refresh()

    def add_vertex(self):
        row = self.table.currentRow() + 1 if self.table.currentRow() >= 0 else self.table.rowCount()
        self.table.insertRow(row)
        for col in (0, 1):
            self.table.setItem(row, col, QTableWidgetItem("0"))
        self.table.setCurrentCell(row, 0)

    def remove_vertex(self):
        selected = sorted({item.row() for item in self.table.selectedItems()}, reverse=True)
        for row in selected:
            self.table.removeRow(row)

    def add_hole(self):
        try:
            self.save_ring()
        except BoardError as exc:
            QMessageBox.warning(self, "不能新增孔洞", str(exc))
            return
        self.rings.append([])
        self.current_ring = len(self.rings) - 1
        self.refresh()

    def remove_hole(self):
        if self.current_ring == 0:
            QMessageBox.warning(self, "不能删除", "外轮廓不可删除，只能删除孔洞")
            return
        del self.rings[self.current_ring]
        self.current_ring = 0
        self.refresh()

    def accept(self):
        from ...design.features import check_polygon

        try:
            self.save_ring()
            check_polygon(self.rings[0], self.rings[1:])
        except BoardError as exc:
            QMessageBox.warning(self, "轮廓无效，未提交", str(exc))
            return
        self.validated = self.rings[0], self.rings[1:]
        super().accept()

    def contours(self):
        if self.validated is None:
            raise BoardError("尚未确认有效的铜皮轮廓")
        return self.validated


class FeatureController(QObject):
    def __init__(self, layout_controller):
        super().__init__(layout_controller)
        self.control = layout_controller
        self.tabs = QTabWidget()
        self.opening, self.copper, self.via = (
            ShapeForm(True),
            ShapeForm(False),
            ViaForm(),
        )
        for widget, title in (
            (self.opening, "表面开窗"),
            (self.copper, "铜皮/覆盖/挖空"),
            (self.via, "盲孔/埋孔/通孔"),
        ):
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setWidget(widget)
            self.tabs.addTab(scroll, title)
        self.page = QWidget()
        box = QVBoxLayout(self.page)
        box.setContentsMargins(2, 2, 2, 2)
        note = QLabel(
            "Ctrl+E 开启编辑。当前页单击只选择，Tab 循环重叠对象；参数全部使用 mm。"
        )
        note.setWordWrap(True)
        box.addWidget(note)
        box.addWidget(self.tabs)
        self.delete = QPushButton("删除选中新增图形/孔，或恢复原始轮廓")
        box.addWidget(self.delete)
        self.status = QLabel("操作结果显示在这里；新增后可 Ctrl+Z 撤销")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setStyleSheet("color:#ffd773;")
        box.addWidget(self.status)
        self.index = self.control.window.explorer_tabs.addTab(self.page, "开窗/铜/孔")
        self.targets = {"opening": "", "copper": "", "via": ""}
        self.opening.load.clicked.connect(lambda: self.load("opening"))
        self.copper.load.clicked.connect(lambda: self.load("copper"))
        self.via.load.clicked.connect(lambda: self.load("via"))
        self.opening.add.clicked.connect(lambda: self.shape_command(True, False))
        self.opening.apply.clicked.connect(lambda: self.shape_command(True, True))
        self.copper.add.clicked.connect(lambda: self.shape_command(False, False))
        self.copper.apply.clicked.connect(lambda: self.shape_command(False, True))
        self.copper.resize.clicked.connect(self.resize_copper)
        self.copper.contour_edit.clicked.connect(self.edit_copper_contour)
        self.copper.boolean_apply.clicked.connect(self.boolean_copper)
        self.via.add.clicked.connect(lambda: self.via_command(False))
        self.via.apply.clicked.connect(lambda: self.via_command(True))
        self.delete.clicked.connect(self.delete_selected)
        self.via.place_on_canvas.toggled.connect(self.place_mode_changed)

    def bind(self, board):
        self.via.place_on_canvas.setChecked(False)
        self.targets = {"opening": "", "copper": "", "via": ""}
        for combo in (self.copper.layer, self.via.start, self.via.end):
            combo.clear()
            for layer in board.layers:
                if layer.kind == "copper":
                    if (
                        combo is self.copper.layer
                        and layer.id in board.import_report.get("negative_layers", [])
                    ):
                        continue
                    combo.addItem(layer.name, layer.id)
        self.via.end.setCurrentIndex(min(1, self.via.end.count() - 1))
        self.via.update_span_summary()
        for combo in (self.copper.net, self.via.net):
            combo.clear()
            combo.addItems(board.nets)
        for form in (self.opening, self.copper, self.via):
            form.target.setText("尚未读取对象；新增可直接设置参数")

    def place_mode_changed(self, enabled):
        if enabled:
            self.control.set_enabled(True)
            if not self.control.enabled:
                self.via.place_on_canvas.setChecked(False)
                return
            # set_enabled cancels existing tools, including this checkbox;
            # restore only this explicitly requested placement mode afterwards.
            self.via.place_on_canvas.blockSignals(True)
            self.via.place_on_canvas.setChecked(True)
            self.via.place_on_canvas.blockSignals(False)
            self.control.route_action.setChecked(False)
            self.control.window.explorer_tabs.setCurrentIndex(self.index)
            self.tabs.setCurrentIndex(2)
        self.control.window.canvas.update()

    def boolean_copper(self):
        from ...design.features import shape_entity

        target = self.targets["copper"]
        if not target:
            self.control.error("先读取选中的目标铜皮，再选择覆盖/挖空区域")
            return
        try:
            shape = shape_entity("brush", "polygon", self.copper.layer.currentData(),
                                 **self.copper.geometry(), net=self.copper.net.currentText())
            original = self.control.editor.document.overrides.get(target) or self.control.editor.document.shapes.get(target) or self.control.editor.document._by_id.get(target)
            if original is None:
                raise BoardError("目标铜皮不存在，请重新读取")
            if original.layer != shape.layer or original.net != shape.net:
                raise BoardError("覆盖操作必须与目标铜皮同层同网络；不允许借覆盖更换网络或跨层")
            if self.control.execute(BooleanCopper(target, tuple(shape.points), tuple(tuple(r) for r in shape.holes), self.copper.boolean_mode.currentData())):
                self.reveal(target)
        except (BoardError, TypeError, ValueError) as exc:
            self.control.error(str(exc))

    def edit_copper_contour(self):
        target = self.targets["copper"]
        if not target:
            self.control.error("先读取选中的铜皮")
            return
        doc = self.control.editor.document
        obj = doc.overrides.get(target) or doc.shapes.get(target) or doc._by_id.get(target)
        if obj is None:
            self.control.error("目标铜皮已不存在，请重新读取")
            return
        dialog = CopperContourDialog(obj, self.control.window)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            points, holes = dialog.contours()
            if self.control.execute(SetCopperContour(target, tuple(points), tuple(tuple(r) for r in holes))):
                self.reveal(target)

    def selected(self):
        win = self.control.window
        index = win.canvas.selection
        if not win.board or not 0 <= index < len(win.board.objects):
            raise BoardError("请在画布选择对象，或用查找定位对象")
        return win.board.objects[index]

    def load(self, kind):
        try:
            obj = self.selected()
            form = getattr(self, kind)
            self.targets[kind] = ""
            form.x.setValue(obj.x)
            form.y.setValue(obj.y)
            if kind == "via":
                key = obj.properties.get("via_id")
                via = (
                    self.control.editor.document.vias.get(key)
                    if self.control.editor
                    else None
                )
                if via:
                    self.targets[kind] = key
                    for spin_widget, value in (
                        (form.x, via.x),
                        (form.y, via.y),
                        (form.diameter, via.diameter),
                        (form.drill, via.drill),
                    ):
                        spin_widget.setValue(value)
                    form.start.setCurrentIndex(form.start.findData(via.start_layer))
                    form.end.setCurrentIndex(form.end.findData(via.end_layer))
                    form.kind.setCurrentIndex(form.kind.findData(via.via_type))
                    form.net.setCurrentText(via.net)
                elif obj.kind == "via":
                    props = obj.properties
                    start, end = props.get("start_layer"), props.get("end_layer")
                    if form.start.findData(start) < 0 or form.end.findData(end) < 0:
                        raise BoardError("原板孔缺少完整层跨度，只能读中心；不能猜测成盲孔或通孔")
                    form.diameter.setValue(obj.width)
                    form.drill.setValue(obj.drill)
                    form.start.setCurrentIndex(form.start.findData(start))
                    form.end.setCurrentIndex(form.end.findData(end))
                    a, b, count = form.start.currentIndex(), form.end.currentIndex(), form.start.count()
                    kind = "through" if a == 0 and b == count - 1 else "blind" if a == 0 or b == count - 1 else "buried"
                    form.kind.setCurrentIndex(form.kind.findData(kind))
                    if obj.net:
                        form.net.setCurrentText(obj.net)
                    form.target.setText("已读取原板孔参数，原孔不修改；改变中心后点新增。原生保存仍需验证完整 padstack。")
                    return
                elif obj.net:
                    form.net.setCurrentText(obj.net)
            else:
                layers = {l.id: l for l in self.control.window.board.layers}
                if kind == "opening":
                    for side in ("top", "bottom"):
                        if (
                            mask_layer(self.control.window.board, side).id == obj.layer
                            and obj.kind == "pad"
                        ):
                            form.layer.setCurrentIndex(form.layer.findData(side))
                            self.targets[kind] = obj.id
                    if not self.targets[kind] and obj.kind != "pad":
                        raise BoardError("请选择阻焊开窗或铜焊盘中心")
                    if not self.targets[kind] and obj.layer.startswith("B."):
                        form.layer.setCurrentIndex(form.layer.findData("bottom"))
                elif obj.kind == "polygon" and layers[obj.layer].kind == "copper":
                    if form.layer.findData(obj.layer) < 0:
                        raise BoardError("该铜层为负片或不支持编辑，不能绑定到其他层")
                    form.layer.setCurrentIndex(form.layer.findData(obj.layer))
                    form.net.setCurrentText(obj.net)
                    self.targets[kind] = obj.id
                else:
                    raise BoardError("请选择铜层上的 polygon 铜区")
                if self.targets[kind]:
                    a, b, c, d = obj.bounds()
                    form.width.setValue(c - a)
                    form.height.setValue(d - b)
                    form.radius.setValue((c - a) / 2)
                    form.x.setValue((a + c) / 2)
                    form.y.setValue((b + d) / 2)
                    form.shape.setCurrentIndex(
                        form.shape.findData(
                            obj.properties.get("geometry_shape", "polygon")
                        )
                    )
                    form.points.setPlainText(json.dumps(obj.points, ensure_ascii=False))
                    if not obj.points and obj.kind == "pad":
                        form.points.setPlainText(
                            json.dumps(obj.contour(), ensure_ascii=False)
                        )
                        if obj.shape == "circle":
                            form.shape.setCurrentIndex(form.shape.findData("circle"))
            form.target.setText(
                "目标：" + (self.targets[kind] or "仅取中心，未绑定可替换目标")
            )
        except BoardError as exc:
            self.targets[kind] = ""
            getattr(self, kind).target.setText("无法绑定选中对象，请重新读取")
            self.control.error(str(exc))

    def shape_command(self, opening, replace):
        kind = "opening" if opening else "copper"
        form = getattr(self, kind)
        try:
            target = self.targets[kind] if replace else ""
            if replace and not target:
                raise BoardError("先读取选中的目标开窗/铜区")
            args = form.geometry()
            command = (
                SetOpening(form.layer.currentData(), **args, target_id=target)
                if opening
                else SetCopper(
                    form.layer.currentData(),
                    form.net.currentText(),
                    **args,
                    target_id=target,
                )
            )
            before_ids = (
                set(self.control.editor.document.shapes)
                if self.control.editor
                else set()
            )
            if self.control.execute(command):
                new_ids = set(self.control.editor.document.shapes) - before_ids
                key = target or next(iter(new_ids))
                self.reveal(key)
        except (BoardError, TypeError, KeyError) as exc:
            self.control.error(str(exc))

    def resize_copper(self):
        target = self.targets["copper"]
        if not target:
            self.control.error("先读取选中的铜区")
            return
        if self.control.execute(
            ResizeCopper(target, self.copper.width.value(), self.copper.height.value())
        ):
            self.reveal(target)

    def via_command(self, replace):
        form = self.via
        target = self.targets["via"] if replace else ""
        if replace and not target:
            self.control.error("先读取本程序新增的过孔")
            return
        before = (
            set(self.control.editor.document.vias) if self.control.editor else set()
        )
        if self.control.execute(
            SetVia(
                form.x.value(),
                form.y.value(),
                form.diameter.value(),
                form.drill.value(),
                form.start.currentData(),
                form.end.currentData(),
                form.net.currentText(),
                form.kind.currentData(),
                target,
            )
        ):
            key = target or next(iter(set(self.control.editor.document.vias) - before))
            self.reveal(key)

    def reveal(self, key):
        win = self.control.window
        index = next(
            (
                i
                for i, o in enumerate(win.board.objects)
                if o.id == key or o.properties.get("via_id") == key
            ),
            -1,
        )
        if index >= 0:
            if (
                win.board.objects[index].kind == "polygon"
                and win.pour_combo.currentIndex() == 2
            ):
                win.pour_combo.setCurrentIndex(0)
            win.locate_index(index)
        self.control.error("已提交几何编辑（可撤销）；未验证避让、连接或制造工艺")

    def delete_selected(self):
        try:
            obj = self.selected()
            self.control.execute(DeleteFeature(obj.properties.get("via_id", obj.id)))
        except BoardError as exc:
            self.control.error(str(exc))
