from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QLabel,
    QFormLayout,
    QDoubleSpinBox,
    QPushButton,
    QComboBox,
)


class LayoutPanel(QWidget):
    def __init__(self):
        super().__init__()
        layout = QVBoxLayout(self)
        title = QLabel("LAYOUT · 导入几何编辑")
        layout.addWidget(title)
        self.help = QLabel(
            "开启布局编辑后，拖动元件；R 旋转 90°。\n保存 .evpcb 工程保留全部编辑。Layout 菜单提供独立实验性 BRD 另存（受限子集，原板不覆盖）。\n原有走线/铜皮不跟随、不重新填铜，移动后需重新连接。\n没有完整 DRC/工艺认证，不可直接用于生产。"
        )
        self.help.setWordWrap(True)
        self.help.setTextFormat(Qt.TextFormat.PlainText)
        self.help.setStyleSheet("color:#ffd773;padding:6px;")
        layout.addWidget(self.help)
        self.selection = QLabel("未选择元件")
        self.selection.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.selection)
        form = QFormLayout()
        self.x, self.y, self.angle = (
            QDoubleSpinBox(),
            QDoubleSpinBox(),
            QDoubleSpinBox(),
        )
        for spin in (self.x, self.y):
            spin.setRange(-1_000_000, 1_000_000)
            spin.setDecimals(4)
            spin.setSuffix(" mm")
        self.angle.setRange(-360_000, 360_000)
        self.angle.setDecimals(3)
        self.angle.setSuffix("°")
        self.grid = QDoubleSpinBox()
        self.grid.setRange(0.001, 100)
        self.grid.setDecimals(3)
        self.grid.setValue(0.25)
        self.grid.setSuffix(" mm")
        self.width = QDoubleSpinBox()
        self.width.setRange(0.001, 100)
        self.width.setDecimals(3)
        self.width.setValue(0.25)
        self.width.setSuffix(" mm")
        self.layer, self.net = QComboBox(), QComboBox()
        for label, widget in (
            ("X", self.x),
            ("Y", self.y),
            ("角度", self.angle),
            ("栅格（Alt 临时关闭）", self.grid),
        ):
            form.addRow(label, widget)
        layout.addLayout(form)
        self.apply = QPushButton("应用元件位置 / 角度")
        self.lock = QPushButton("锁定 / 解锁元件")
        layout.addWidget(self.apply)
        layout.addWidget(self.lock)
        route = QFormLayout()
        route.addRow("布线铜层", self.layer)
        route.addRow("布线网络", self.net)
        route.addRow("线宽", self.width)
        layout.addLayout(route)
        layout.addWidget(
            QLabel(
                "T：基础布线；两次单击提交一段 45° 路径\nEsc：取消预览；Delete：删除选中的新增走线"
            )
        )
        self.state = QLabel("未打开设计")
        self.state.setWordWrap(True)
        self.state.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.state)
        layout.addStretch(1)
