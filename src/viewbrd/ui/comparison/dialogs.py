"""Explicit one-to-one layer mapping and confirmable target registration."""

from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from ...comparison.alignment import fit_anchors
from ...comparison.model import RigidAlignment
from ...comparison.normalize import suggest_layer_mapping, validate_mapping
from ...domain.errors import BoardError


class LayerMappingDialog(QDialog):
    def __init__(self, baseline, target, mapping=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("确认图层映射（不按层序猜测）")
        self.resize(780, 540)
        self.baseline, self.target = baseline, target
        layout = QVBoxLayout(self)
        text = QLabel("仅同类型、唯一名称自动建议。未映射层仍会列为待确认；新增/删除/改名不自动认定。颜色、可见性不参与核对。")
        text.setWordWrap(True)
        layout.addWidget(text)
        self.table = QTableWidget(len(baseline.layers), 2)
        self.table.setHorizontalHeaderLabels(["基准图层（原顺序）", "对应目标图层"])
        suggested = suggest_layer_mapping(baseline, target) if mapping is None else mapping
        self.combos = []
        for row, layer in enumerate(baseline.layers):
            item = QTableWidgetItem(f"{row + 1}. {layer.name} [{layer.kind}]")
            self.table.setItem(row, 0, item)
            combo = QComboBox()
            combo.addItem("未映射 / 待确认", "")
            for index, other in enumerate(target.layers):
                if layer.kind == other.kind:
                    combo.addItem(f"{index + 1}. {other.name}", other.id)
            combo.setCurrentIndex(max(0, combo.findData(suggested.get(layer.id, ""))))
            self.table.setCellWidget(row, 1, combo)
            self.combos.append(combo)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.resizeColumnToContents(0)
        layout.addWidget(self.table)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def mapping(self):
        return {layer.id: combo.currentData() for layer, combo in zip(self.baseline.layers, self.combos) if combo.currentData()}

    def accept(self):
        try:
            validate_mapping(self.baseline, self.target, self.mapping())
        except BoardError as exc:
            QMessageBox.warning(self, "映射无效", str(exc))
            return
        super().accept()


class AlignmentDialog(QDialog):
    def __init__(self, baseline, target, current, parent=None):
        super().__init__(parent)
        self.setWindowTitle("显式坐标对齐 · 目标 → 基准")
        self.resize(680, 350)
        self.baseline, self.target = baseline, target
        self.result_alignment = current
        self.proposal = None
        layout = QVBoxLayout(self)
        text = QLabel("不自动缩放或镜像。输入至少两个对应锚点（逗号分隔）：唯一元件位号，或 @对象下标（从 0 开始，支持孔中心/板框顶点）。只有点击确认才应用。")
        text.setWordWrap(True)
        layout.addWidget(text)
        form = QFormLayout()
        self.base_anchors = QLineEdit()
        self.target_anchors = QLineEdit()
        form.addRow("基准锚点，如 J1,J2", self.base_anchors)
        form.addRow("目标对应锚点", self.target_anchors)
        self.values = []
        for label, value in (("目标平移 X (mm)", current.dx), ("目标平移 Y (mm)", current.dy), ("目标旋转角 (°)", current.angle)):
            spin = QDoubleSpinBox()
            spin.setRange(-1_000_000, 1_000_000)
            spin.setDecimals(8)
            spin.setValue(value)
            form.addRow(label, spin)
            self.values.append(spin)
        layout.addLayout(form)
        row = QHBoxLayout()
        fit = QPushButton("计算锚点建议（未应用）")
        fit.clicked.connect(self.fit)
        reset = QPushButton("恢复原始坐标（确认后生效）")
        reset.clicked.connect(self.reset)
        row.addWidget(fit)
        row.addWidget(reset)
        layout.addLayout(row)
        self.residual = QLabel("当前：" + (f"RMS 残差 {current.residual_mm:.6f} mm" if current.residual_mm is not None else "原始/手动坐标，无已验证残差"))
        layout.addWidget(self.residual)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @staticmethod
    def anchors(board, text):
        names = [name.strip() for name in text.split(",") if name.strip()]
        if len(names) != len(set(names)):
            raise BoardError("不能重复使用同一个锚点")
        points = []
        for name in names:
            if name.startswith("@"):
                try:
                    index = int(name[1:])
                    if not 0 <= index < len(board.objects):
                        raise ValueError()
                    obj = board.objects[index]
                except ValueError:
                    raise BoardError("锚点对象下标无效：" + name) from None
                point = obj.points[0] if obj.kind == "outline" and obj.points else (obj.x, obj.y)
            else:
                matches = [o for o in board.components if o.refdes == name]
                if len(matches) != 1:
                    raise BoardError("锚点位号不存在或重复：" + name)
                point = matches[0].x, matches[0].y
            points.append(point)
        return names, points

    def fit(self):
        try:
            an, ap = self.anchors(self.baseline, self.base_anchors.text())
            bn, bp = self.anchors(self.target, self.target_anchors.text())
            result = fit_anchors(ap, bp, tuple(zip(an, bn)))
            for spin, value in zip(self.values, (result.dx, result.dy, result.angle)):
                spin.setValue(value)
            self.proposal = result
            self.residual.setText(f"建议 RMS 残差：{result.residual_mm:.6f} mm。请核对后确认；高残差可能是锚点错误或真实设计变化。")
        except BoardError as exc:
            QMessageBox.warning(self, "不能计算对齐", str(exc))

    def reset(self):
        for spin in self.values:
            spin.setValue(0)
        self.proposal = None
        self.residual.setText("待确认：不对齐，使用原始板坐标")

    def accept(self):
        values = tuple(spin.value() for spin in self.values)
        proposal = self.proposal
        if proposal and all(abs(a - b) <= 1e-7 for a, b in zip(values, (proposal.dx, proposal.dy, proposal.angle))):
            self.result_alignment = RigidAlignment(*values, proposal.anchors, proposal.residual_mm)
        else:
            self.result_alignment = RigidAlignment(*values)
        self.result_alignment.validate()
        super().accept()
