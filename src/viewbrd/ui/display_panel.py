"""Cadence-inspired visibility controls for the normalized 2D board model."""

from collections import Counter

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap, QPen
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QTreeWidget,
    QVBoxLayout,
    QWidget,
    QStyledItemDelegate,
    QStyle,
)

from ..services.display import ALL_TYPES, OBJECT_TYPES, TYPE_BITS, layer_category


class LayerTree(QTreeWidget):
    soloRequested = Signal(str)

    def mousePressEvent(self, event):
        item = self.itemAt(event.position().toPoint())
        if item and event.modifiers() & Qt.KeyboardModifier.AltModifier:
            self.setCurrentItem(item)
            self.soloRequested.emit(item.data(0, Qt.ItemDataRole.UserRole))
            event.accept()
            return
        super().mousePressEvent(event)


class VisibilityDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        if index.column() == 0:
            super().paint(painter, option, index)
            return
        painter.save()
        if option.state & QStyle.StateFlag.State_Selected:
            painter.fillRect(option.rect, QColor("#316b91"))
        if option.state & QStyle.StateFlag.State_HasFocus:
            painter.setPen(QPen(QColor("#a8d8ff"), 1, Qt.PenStyle.DotLine))
            painter.drawRect(option.rect.adjusted(1, 1, -2, -2))
        rect = option.rect.adjusted(8, 6, -8, -6)
        size = min(rect.width(), rect.height(), 14)
        rect.setSize(rect.size().boundedTo(option.rect.size()))
        rect.setWidth(size)
        rect.setHeight(size)
        rect.moveCenter(option.rect.center())
        exists = bool(index.data(Qt.ItemDataRole.UserRole))
        brush = index.data(Qt.ItemDataRole.ForegroundRole)
        color = brush.color() if brush else QColor("#d6e0e5")
        if not exists:
            color = QColor("#62696e")
        painter.setPen(QPen(color, 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(rect)
        state = index.data(Qt.ItemDataRole.CheckStateRole)
        if exists and state == Qt.CheckState.Checked.value:
            painter.fillRect(rect.adjusted(3, 3, -2, -2), color)
        elif exists and state == Qt.CheckState.PartiallyChecked.value:
            painter.drawLine(
                rect.left() + 2, rect.center().y(), rect.right() - 2, rect.center().y()
            )
        painter.restore()


class ObjectMatrix(QTableWidget):
    """Use one toggle path for mouse and keyboard; never edit Qt check states."""

    toggleRequested = Signal(int, int)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.toggleRequested.emit(self.currentRow(), self.currentColumn())
            event.accept()
            return
        super().keyPressEvent(event)


class DisplayPanel(QWidget):
    presetRequested = Signal(str)
    masksChanged = Signal(object)
    colorRequested = Signal()
    resetRequested = Signal()

    def __init__(self):
        super().__init__()
        self.setObjectName("displayPanel")
        self.board = None
        self.masks = {}
        self.counts = Counter()
        self.categories = {}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(5)
        global_row = QHBoxLayout()
        global_row.addWidget(QLabel("全局显示"))
        self.last_button = None
        for text, mode in [("全开", "all"), ("全关", "none"), ("上次", "last")]:
            button = QPushButton(text)
            button.setToolTip(
                "恢复上一次显示操作前的图层及对象开关"
                if mode == "last"
                else "切换全部图层和对象开关；不改变颜色和不透明度"
            )
            button.clicked.connect(
                lambda checked=False, mode=mode: self.presetRequested.emit(mode)
            )
            if mode == "last":
                self.last_button = button
                button.setEnabled(False)
            global_row.addWidget(button)
        layout.addLayout(global_row)
        views = QHBoxLayout()
        views.addWidget(QLabel("Views · 视图"))
        self.views = QComboBox()
        for name, value in [
            ("选择显示预设…", ""),
            ("Top · 顶面", "top"),
            ("Bottom · 底面", "bottom"),
            ("All layers · 所有层", "all"),
            ("Single layer · 单层", "solo"),
            ("默认显示", "default"),
        ]:
            self.views.addItem(name, value)
        self.views.activated.connect(self.choose_view)
        views.addWidget(self.views, 1)
        layout.addLayout(views)
        self.control_tabs = QTabWidget()
        layer_group = QGroupBox("Layers · 板层")
        layer_layout = QVBoxLayout(layer_group)
        layer_layout.setContentsMargins(6, 8, 6, 4)
        category_row = QHBoxLayout()
        category_row.setSpacing(3)
        for key, text in [
            ("signals", "信号"),
            ("planes", "平面"),
            ("masks", "阻焊/钢网"),
            ("other", "其他"),
        ]:
            button = QToolButton()
            button.setText(text)
            button.setCheckable(True)
            button.setChecked(True)
            button.setToolTip(
                "筛选下方列表中的图层分类；不改变画布可见性。图层显示用眼睛开关控制。"
            )
            button.clicked.connect(self.filter_rows)
            category_row.addWidget(button)
            self.categories[key] = button
        dielectric = QToolButton()
        dielectric.setText("介质")
        dielectric.setEnabled(False)
        dielectric.setToolTip("当前二维导入器不提供介质厚度/材料几何，不创建虚构层。")
        category_row.addWidget(dielectric)
        layer_layout.addLayout(category_row)
        self.layer_search = QLineEdit()
        self.layer_search.setPlaceholderText("过滤图层 / Filter layers…")
        self.layer_search.textChanged.connect(self.filter_rows)
        layer_layout.addWidget(self.layer_search)
        self.layers = LayerTree()
        self.layers.setObjectName("layerTree")
        self.layers.setHeaderLabels(["显示 / 层名称", "对象", "分类"])
        self.layers.setRootIsDecorated(False)
        self.layers.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.layers.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2):
            self.layers.header().setSectionResizeMode(
                column, QHeaderView.ResizeMode.ResizeToContents
            )
        layer_layout.addWidget(self.layers, 1)
        buttons = QHBoxLayout()
        for label, mode in [("外层", "outer"), ("内层", "inner"), ("仅当前层", "solo")]:
            button = QPushButton(label)
            button.clicked.connect(
                lambda checked=False, mode=mode: self.presetRequested.emit(mode)
            )
            buttons.addWidget(button)
        layer_layout.addLayout(buttons)
        self.active_layer = QComboBox()
        layer_layout.addWidget(self.active_layer)
        hint = QLabel("Alt+单击 / 双击：单层显示（保留板框）")
        hint.setObjectName("displayHint")
        layer_layout.addWidget(hint)
        self.control_tabs.addTab(layer_group, "板层 / Layers")

        objects_group = QGroupBox("Objects & Areas · 按层控制对象")
        object_layout = QVBoxLayout(objects_group)
        object_layout.setContentsMargins(6, 8, 6, 4)
        self.global_buttons = {}
        for entries in (OBJECT_TYPES[:4], OBJECT_TYPES[4:]):
            row = QHBoxLayout()
            row.setSpacing(3)
            for kind, label, chinese in entries:
                button = QToolButton()
                button.setText(label)
                button.setToolTip(f"{chinese}：全板开关；Alt+单击仅显示此类对象")
                button.setCheckable(True)
                button.setChecked(True)
                button.clicked.connect(
                    lambda checked, kind=kind: self.toggle_kind(kind, checked)
                )
                self.global_buttons[kind] = button
                row.addWidget(button)
            object_layout.addLayout(row)
        self.matrix = ObjectMatrix(0, len(OBJECT_TYPES) + 1)
        self.matrix.setObjectName("objectMatrix")
        self.matrix.setHorizontalHeaderLabels(
            ["Layer / All"] + [entry[1] for entry in OBJECT_TYPES]
        )
        self.matrix.verticalHeader().hide()
        self.matrix.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.matrix.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self.matrix.setItemDelegate(VisibilityDelegate(self.matrix))
        self.matrix.verticalHeader().setDefaultSectionSize(25)
        self.matrix.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        for column, (_, label, chinese) in enumerate(OBJECT_TYPES, 1):
            self.matrix.setColumnWidth(column, 32)
            self.matrix.horizontalHeaderItem(column).setToolTip(f"{label} · {chinese}")
        self.matrix.cellClicked.connect(self.click_cell)
        self.matrix.toggleRequested.connect(self.click_cell)
        self.matrix.setAccessibleName("逐层对象显示矩阵")
        self.matrix.setToolTip(
            "单击或方向键定位后按空格切换；Alt+单击仅显示此层此类对象"
        )
        object_layout.addWidget(self.matrix, 1)
        groups = QHBoxLayout()
        for label, mode in [("所有板层", "layers-all"), ("关闭板层", "layers-none")]:
            button = QPushButton(label)
            button.setToolTip("仅切换板层，不改变逐层对象开关")
            button.clicked.connect(
                lambda checked=False, mode=mode: self.presetRequested.emit(mode)
            )
            groups.addWidget(button)
        object_layout.addLayout(groups)
        help_text = QLabel(
            "勾选控制显示与拾取；灰色表示该层无此类对象。\nDRC / Keepout 未导入，不提供无效开关。"
        )
        help_text.setObjectName("displayHint")
        help_text.setWordWrap(True)
        object_layout.addWidget(help_text)
        self.control_tabs.addTab(objects_group, "对象矩阵 / Objects")
        layout.addWidget(self.control_tabs, 1)

        appearance = QGroupBox("Appearance · 当前选中层")
        appearance_layout = QVBoxLayout(appearance)
        appearance_layout.setContentsMargins(6, 6, 6, 5)
        actions = QHBoxLayout()
        for label, signal in [
            ("图层颜色…", self.colorRequested),
            ("恢复默认显示", self.resetRequested),
        ]:
            button = QPushButton(label)
            button.clicked.connect(signal.emit)
            actions.addWidget(button)
        appearance_layout.addLayout(actions)
        row = QHBoxLayout()
        row.addWidget(QLabel("不透明度"))
        self.layer_opacity = QSlider(Qt.Orientation.Horizontal)
        self.layer_opacity.setRange(0, 100)
        self.layer_opacity.setValue(100)
        self.layer_opacity.setEnabled(False)
        row.addWidget(self.layer_opacity, 1)
        self.layer_opacity_label = QLabel("—")
        row.addWidget(self.layer_opacity_label)
        appearance_layout.addLayout(row)
        row = QHBoxLayout()
        self.pour_combo = QComboBox()
        self.pour_combo.addItems(["铜区：填充", "铜区：轮廓", "铜区：隐藏"])
        row.addWidget(self.pour_combo)
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(5, 100)
        self.opacity.setValue(25)
        self.opacity.setToolTip("铜区填充不透明度，与各层不透明度相乘")
        row.addWidget(self.opacity, 1)
        appearance_layout.addLayout(row)
        layout.addWidget(appearance)

    def choose_view(self, index):
        value = self.views.itemData(index)
        if value:
            self.presetRequested.emit(value)
        self.views.setCurrentIndex(0)

    def bind_board(self, board):
        self.board = board
        self.masks = {layer.id: ALL_TYPES for layer in board.layers}
        self.counts = Counter((obj.layer, obj.kind) for obj in board.objects)
        # A new design must not inherit list-only filters from the previous PCB.
        self.layer_search.clear()
        for button in self.categories.values():
            button.setChecked(True)
        self.last_button.setEnabled(False)
        for index, layer in enumerate(board.layers):
            item = self.layers.topLevelItem(index)
            item.setText(0, f"{index + 1:02d}  {layer.name}")
            pixmap = QPixmap(12, 12)
            pixmap.fill(QColor(layer.color))
            item.setIcon(0, QIcon(pixmap))
            category = layer_category(layer)
            item.setText(
                2,
                {
                    "signals": "Signal*" if not layer.role else "Signal",
                    "planes": "Plane",
                    "masks": "Mask",
                    "other": "Other",
                }.get(category, "Other"),
            )
            item.setToolTip(
                2,
                "仅明确标记为 plane 的铜层归入 Planes；其余铜层归入 Signals，不推断其电气用途。",
            )
        self.matrix.setRowCount(len(board.layers) + 1)
        self.matrix.setItem(0, 0, QTableWidgetItem("All · 全部"))
        for row, layer in enumerate(board.layers, 1):
            item = QTableWidgetItem(layer.name)
            item.setForeground(QColor(layer.color))
            item.setToolTip(layer.name)
            self.matrix.setItem(row, 0, item)
        self.sync_matrix()
        self.filter_rows()

    def sync_matrix(self):
        if not self.board:
            return
        self.matrix.blockSignals(True)
        for column, (kind, label, chinese) in enumerate(OBJECT_TYPES, 1):
            bit = TYPE_BITS[kind]
            lids = [
                layer.id for layer in self.board.layers if self.counts[(layer.id, kind)]
            ]
            states = [bool(self.masks[lid] & bit) for lid in lids]
            for row in range(len(self.board.layers) + 1):
                layer = self.board.layers[row - 1] if row else None
                exists = (
                    self.counts[(layer.id, kind)]
                    if layer
                    else sum(
                        count for (lid, k), count in self.counts.items() if k == kind
                    )
                )
                item = QTableWidgetItem()
                item.setFlags(
                    (Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                    if exists
                    else Qt.ItemFlag.NoItemFlags
                )
                item.setData(Qt.ItemDataRole.UserRole, exists)
                if exists:
                    checked = bool(self.masks[layer.id] & bit) if layer else all(states)
                    partial = not layer and any(states) and not all(states)
                    item.setCheckState(
                        Qt.CheckState.PartiallyChecked
                        if partial
                        else Qt.CheckState.Checked
                        if checked
                        else Qt.CheckState.Unchecked
                    )
                if layer:
                    item.setForeground(QColor(layer.color))
                item.setToolTip(
                    f"{layer.name if layer else '全部层'} · {chinese} · {exists:,} 个对象\nAlt+单击：仅此对象类型 / 层"
                )
                self.matrix.setItem(row, column, item)
            button = self.global_buttons[kind]
            button.setChecked(bool(states) and all(states))
            button.setProperty(
                "partial", bool(states) and any(states) and not all(states)
            )
            button.style().unpolish(button)
            button.style().polish(button)
            button.setEnabled(bool(states))
        self.matrix.blockSignals(False)

    def toggle_kind(self, kind, checked):
        bit = TYPE_BITS[kind]
        solo = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.AltModifier)
        for lid, mask in self.masks.items():
            self.masks[lid] = bit if solo else mask | bit if checked else mask & ~bit
        self.publish()

    def click_cell(self, row, column):
        if not self.board or row < 0 or column < 0:
            return
        if column == 0:
            if row:
                self.layers.setCurrentItem(self.layers.topLevelItem(row - 1))
            return
        item = self.matrix.item(row, column)
        if not item or not item.data(Qt.ItemDataRole.UserRole):
            return
        bit = TYPE_BITS[OBJECT_TYPES[column - 1][0]]
        solo = bool(QApplication.keyboardModifiers() & Qt.KeyboardModifier.AltModifier)
        kind = OBJECT_TYPES[column - 1][0]
        lids = (
            [self.board.layers[row - 1].id]
            if row
            else [
                layer.id for layer in self.board.layers if self.counts[(layer.id, kind)]
            ]
        )
        turn_on = not all(self.masks[lid] & bit for lid in lids)
        if solo:
            self.masks = {lid: bit if lid in lids else 0 for lid in self.masks}
        else:
            for lid in lids:
                self.masks[lid] = (
                    self.masks[lid] | bit if turn_on else self.masks[lid] & ~bit
                )
        self.publish()

    def publish(self):
        self.sync_matrix()
        self.masksChanged.emit(dict(self.masks))

    def refresh_colors(self):
        if not self.board:
            return
        for row, layer in enumerate(self.board.layers):
            swatch = QPixmap(12, 12)
            swatch.fill(QColor(layer.color))
            self.layers.topLevelItem(row).setIcon(0, QIcon(swatch))
            self.matrix.item(row + 1, 0).setForeground(QColor(layer.color))
        self.sync_matrix()

    def reset_masks(self):
        self.masks = {lid: ALL_TYPES for lid in self.masks}
        for button in self.categories.values():
            button.setChecked(True)
        self.publish()
        self.filter_rows()

    def filter_rows(self, *args):
        if not self.board:
            return
        text = self.layer_search.text().casefold()
        for row, layer in enumerate(self.board.layers):
            category = layer_category(layer)
            show = (
                text in layer.name.casefold()
                and category in self.categories
                and self.categories[category].isChecked()
            )
            self.layers.topLevelItem(row).setHidden(not show)
            self.matrix.setRowHidden(row + 1, not show)
