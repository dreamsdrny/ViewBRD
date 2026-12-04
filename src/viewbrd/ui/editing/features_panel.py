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
    QScrollArea,
)

from ...domain.errors import BoardError
from ...design.features import mask_layer
from ...editing.features import (
    SetOpening,
    SetCopper,
    ResizeCopper,
    SetVia,
    DeleteFeature,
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
            else "正片铜区边界编辑，不自动避让/连接/填铜。含孔洞铜区请用宽高缩放保留孔洞。"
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
            QPushButton("读取选中新增孔 / 对象中心"),
            QPushButton("新增孔"),
            QPushButton("修改选中新增孔"),
        )
        for button in (self.load, self.add, self.apply):
            layout.addWidget(button)
        layout.addStretch(1)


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
            (self.copper, "铜区大小"),
            (self.via, "盲孔/埋孔"),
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
        self.via.add.clicked.connect(lambda: self.via_command(False))
        self.via.apply.clicked.connect(lambda: self.via_command(True))
        self.delete.clicked.connect(self.delete_selected)

    def bind(self, board):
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
        for combo in (self.copper.net, self.via.net):
            combo.clear()
            combo.addItems(board.nets)
        for form in (self.opening, self.copper, self.via):
            form.target.setText("尚未读取对象；新增可直接设置参数")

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
