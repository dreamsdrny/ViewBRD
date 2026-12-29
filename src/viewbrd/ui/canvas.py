from __future__ import annotations

import math
import time

from PySide6.QtCore import QPointF, QRectF, Qt, Signal, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget, QMenu, QApplication

from ..rendering.native import NativeRenderer
from ..services.labels import (
    PIN_MIN_PX,
    collect_net_labels,
    collect_pad_annotations,
    declutter,
)
from ..services.queries import format_length


class BoardCanvas(QWidget):
    selected = Signal(int)
    cursorMoved = Signal(float, float)
    measured = Signal(float, float, float)
    frameRendered = Signal(float)
    netRequested = Signal(str)
    viewChanged = Signal()
    candidatesChanged = Signal(object)
    edgePairRequested = Signal(int, int)
    hoverChanged = Signal(int)
    edgeFirstChanged = Signal(object)

    def __init__(self, renderer: NativeRenderer, parent=None):
        super().__init__(parent)
        self.renderer = renderer
        self.board = None
        self.scale, self.cx, self.cy = 8.0, 50.0, 32.5
        self.selection, self.net = -1, ""
        self.grid = True
        self.measure_mode = False
        self.measure_points = []
        self.mouse_world = (0.0, 0.0)
        self.pan_start = None
        self.pan_origin = None
        self.space_down = False
        self.bottom_view = False
        self.units = "mm"
        self.snap_enabled = True
        self.snap_point = None
        self.text_objects = []
        self.snap_cells = {}
        self.net_objects = {}
        self._max_pad_size = 0.0
        self._frame_key = None
        self._image = None
        self._right_press = None
        self.zoom_box_start = None
        self.zoom_box_end = None
        self.edge_mode = False
        self.edge_first = None
        self.edgeFirstChanged.emit(None)
        self.edge_result = None
        # Bulk query overlays: matched track indices and one spacing pair.
        self.query_indices = []
        self.query_pair = None
        # Screen-space annotation labels (view-menu toggles).
        self.show_pin_labels = True
        self.show_net_labels = True
        self.candidate_indices = []
        self.candidate_point = None
        self.hover_index = -1
        self.layout_tool = None
        self.hover_timer = QTimer(self)
        self.hover_timer.setSingleShot(True)
        self.hover_timer.setInterval(100)
        self.hover_timer.timeout.connect(self.update_hover)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(400, 300)

    def set_board(self, board, prepared_renderer=None, fit=True):
        # Keep the current viewport when re-opening artwork (e.g. switching
        # Gerber layers of the same board) so a zoomed-in inspection is not
        # reset to the whole panel on every load.
        previous_view = (
            (self.scale, self.cx, self.cy) if self.board is not None else None
        )
        if prepared_renderer is not None:
            previous = self.renderer
            self.renderer = prepared_renderer
            previous.close()
        else:
            self.renderer.set_board(board)
        self.board = board
        self.selection, self.net = -1, ""
        self.measure_points = []
        self.snap_point = None
        self.edge_first = None
        self.edge_result = None
        self.query_indices = []
        self.query_pair = None
        self.reset_candidates()
        self.text_objects = [o for o in board.objects if o.kind == "text"]
        self.text_cells = {}
        for obj in self.text_objects:
            self.text_cells.setdefault(
                (math.floor(obj.x / 10), math.floor(obj.y / 10)), []
            ).append(obj)
        self.snap_cells = {}
        self.net_objects = {}
        self._max_pad_size = 0.0
        for obj in board.objects:
            if obj.kind in ("pad", "via"):
                cell = (math.floor(obj.x / 5), math.floor(obj.y / 5))
                self.snap_cells.setdefault(cell, []).append(obj)
            if obj.net:
                self.net_objects.setdefault(obj.net, []).append(obj)
            if obj.kind == "pad":
                self._max_pad_size = max(
                    self._max_pad_size, obj.width, obj.height or obj.width
                )
        self.invalidate()
        if fit or previous_view is None:
            self.fit()
        else:
            self.scale, self.cx, self.cy = previous_view
            self.update()

    def invalidate(self):
        self._frame_key = None
        self.update()

    def reset_candidates(self):
        self.candidate_indices = []
        self.candidate_point = None
        self.hover_index = -1
        self.hover_timer.stop()
        self.candidatesChanged.emit([])

    def pick_at(self, point):
        self.candidate_point = point
        self.candidate_indices = self.renderer.pick_many(*point, 5 / self.scale)
        self.candidatesChanged.emit(self.candidate_indices)
        self.choose_candidate(
            self.candidate_indices[0] if self.candidate_indices else -1
        )

    def choose_candidate(self, index):
        self.selection = index
        self.selected.emit(index)
        self.update()

    def cycle_candidate(self, backwards=False):
        if not self.candidate_indices:
            return
        try:
            position = self.candidate_indices.index(self.selection)
        except ValueError:
            position = -1
        self.choose_candidate(
            self.candidate_indices[
                (position + (-1 if backwards else 1)) % len(self.candidate_indices)
            ]
        )

    def update_hover(self):
        if not self.board or self.pan_start is not None or self.measure_mode:
            return
        index = self.renderer.pick(*self.mouse_world, 5 / self.scale)
        if index != self.hover_index:
            self.hover_index = index
            self.hoverChanged.emit(index)
            self.update()

    def key(self, event):
        if (
            event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab)
            and self.candidate_indices
        ):
            self.cycle_candidate(
                event.key() == Qt.Key.Key_Backtab
                or bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
            )
            return True
        return False

    def event(self, event):
        from PySide6.QtCore import QEvent

        if event.type() == QEvent.Type.KeyPress and self.key(event):
            return True
        return super().event(event)

    def set_edge_mode(self, enabled):
        self.edge_mode = enabled
        self.edge_first = None
        self.edge_result = None
        self.edgeFirstChanged.emit(None)
        if enabled:
            self.set_measure(False)
        self.update()

    def use_edge_candidate(self):
        if self.selection < 0:
            return
        if self.edge_first is None:
            self.edge_first = self.selection
            self.edge_result = None
        elif self.edge_first != self.selection:
            self.edgePairRequested.emit(self.edge_first, self.selection)
            self.edge_first = None
        self.edgeFirstChanged.emit(self.edge_first)
        self.update()

    def visible_texts(self):
        if not self.board:
            return []
        left, bottom = (
            self.cx - self.width() / (2 * self.scale),
            self.cy - self.height() / (2 * self.scale),
        )
        right, top = (
            self.cx + self.width() / (2 * self.scale),
            self.cy + self.height() / (2 * self.scale),
        )
        x0, x1 = math.floor((left - 30) / 10), math.floor((right + 30) / 10)
        y0, y1 = math.floor((bottom - 30) / 10), math.floor((top + 30) / 10)
        if (x1 - x0 + 1) * (y1 - y0 + 1) > len(self.text_cells) * 4:
            return self.text_objects
        return [
            o
            for x in range(x0, x1 + 1)
            for y in range(y0, y1 + 1)
            for o in self.text_cells.get((x, y), [])
        ]

    def length(self, value, precision=3):
        return format_length(value, self.units, precision)

    def _view_rect(self):
        half_w = self.width() / (2 * self.scale)
        half_h = self.height() / (2 * self.scale)
        return (
            self.cx - half_w,
            self.cy - half_h,
            self.cx + half_w,
            self.cy + half_h,
        )

    def _label_point(self, x, y, width):
        point = self.screen((x, y))
        if self.bottom_view:
            return QPointF(width - point.x(), point.y())
        return point

    def _draw_label_chip(self, painter, point, text, color):
        metrics = painter.fontMetrics()
        advance = metrics.horizontalAdvance(text)
        rect = QRectF(
            point.x() - advance / 2 - 3,
            point.y() - metrics.height() / 2 - 1,
            advance + 6,
            metrics.height() + 2,
        )
        painter.setPen(QPen(QColor("#161b20"), 1))
        painter.setBrush(QColor(18, 22, 26, 205))
        painter.drawRoundedRect(rect, 3, 3)
        painter.setPen(color)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)

    def _draw_pad_annotations(self, painter, width):
        """Pin number + net name on each pad, adaptive size, decluttered.

        Pin chips sit on the pad centre; net names run along the pad's long
        axis (vertical pads get vertical text) so narrow-pitch connectors stay
        readable. Font sizes derive from the pad size, and a greedy screen-space
        pass drops lower-priority chips in dense regions instead of piling up.
        """
        if not (self.show_pin_labels or self.show_net_labels):
            return
        # Fast path for zoomed-out views where no pad is large enough.
        if self._max_pad_size * self.scale < PIN_MIN_PX:
            return
        viewport = self._view_rect()
        cell = 5
        x0, x1 = (
            math.floor(viewport[0] / cell),
            math.floor(viewport[2] / cell),
        )
        y0, y1 = (
            math.floor(viewport[1] / cell),
            math.floor(viewport[3] / cell),
        )
        candidates = [
            obj
            for cx in range(x0, x1 + 1)
            for cy in range(y0, y1 + 1)
            for obj in self.snap_cells.get((cx, cy), ())
        ]
        annotations = collect_pad_annotations(candidates, viewport, self.scale)
        if not annotations:
            return
        # Keep the selected/hovered pad's labels on top of the declutter order.
        focus = None
        if 0 <= self.selection < len(self.board.objects):
            focus = self.board.objects[self.selection]
        if self.hover_index >= 0 and self.hover_index < len(self.board.objects):
            focus = self.board.objects[self.hover_index]
        if focus is not None:
            annotations.sort(key=lambda a: (a.source is not focus, -a.priority))

        metrics_cache: dict[int, QFontMetrics] = {}

        def metrics(px):
            if px not in metrics_cache:
                font = QFont("Segoe UI")
                font.setPixelSize(px)
                metrics_cache[px] = QFontMetrics(font)
            return metrics_cache[px]

        plans = []
        for ann in annotations:
            obj = ann.source
            if not self.renderer.object_visible(obj):
                continue
            if self.renderer.layer_opacity[obj.layer] <= 0:
                continue
            center = self._label_point(obj.x, obj.y, width)
            cx, cy = center.x(), center.y()
            has_pin = self.show_pin_labels and ann.pin
            pin_chip_w = pin_chip_h = 0.0
            if has_pin:
                m = metrics(ann.pin_font_px)
                pin_chip_w = m.horizontalAdvance(ann.pin) + 6
                pin_chip_h = m.height() + 2
                plans.append(
                    (
                        (cx - pin_chip_w / 2, cy - pin_chip_h / 2, cx + pin_chip_w / 2, cy + pin_chip_h / 2),
                        QPointF(cx, cy),
                        ann.pin,
                        ann.pin_font_px,
                        QColor("#ffd773"),
                        0.0,
                    )
                )
            if self.show_net_labels and ann.net:
                m = metrics(ann.net_font_px)
                advance = m.horizontalAdvance(ann.net)
                chip_w = advance + 6
                chip_h = m.height() + 2
                # Run the net name along the pad's long axis so narrow-pitch
                # connectors still fit a readable label (vertical pads -> vertical text).
                height = obj.height or obj.width
                extra = 0.0 if obj.width >= height else 90.0
                theta = math.radians(obj.rotation + extra)
                dx, dy = math.cos(theta), math.sin(theta)
                sx, sy = (-dx, -dy) if self.bottom_view else (dx, -dy)
                angle = math.degrees(math.atan2(sy, sx))
                if has_pin:
                    pin_extent = abs(pin_chip_w * sx) + abs(pin_chip_h * sy)
                    offset = pin_extent / 2 + advance / 2 + 8
                else:
                    offset = 0.0
                ncx, ncy = cx + sx * offset, cy + sy * offset
                aabb = self._rotated_rect_aabb(ncx, ncy, chip_w, chip_h, angle)
                plans.append(
                    (aabb, QPointF(ncx, ncy), ann.net, ann.net_font_px, QColor("#7ee2ce"), angle)
                )
        if not plans:
            return
        for index in declutter([plan[0] for plan in plans], padding=2.0):
            _, point, text, px, color, angle = plans[index]
            font = QFont("Segoe UI")
            font.setPixelSize(px)
            painter.setFont(font)
            if angle:
                painter.save()
                painter.translate(point)
                painter.rotate(angle)
                self._draw_label_chip(painter, QPointF(0, 0), text, color)
                painter.restore()
            else:
                self._draw_label_chip(painter, point, text, color)

    @staticmethod
    def _rotated_rect_aabb(cx, cy, w, h, angle_deg):
        a = math.radians(angle_deg)
        ca, sa = math.cos(a), math.sin(a)
        hw, hh = w / 2, h / 2
        xs, ys = [], []
        for x, y in ((-hw, -hh), (hw, -hh), (hw, hh), (-hw, hh)):
            xs.append(cx + x * ca - y * sa)
            ys.append(cy + x * sa + y * ca)
        return (min(xs), min(ys), max(xs), max(ys))

    def _draw_net_labels(self, painter, width):
        if not self.show_net_labels:
            return
        net = self.net
        if not net and 0 <= self.selection < len(self.board.objects):
            net = self.board.objects[self.selection].net
        if not net or net not in self.net_objects:
            return
        labels = collect_net_labels(self.net_objects[net], net, self._view_rect())
        if not labels:
            return
        font = QFont("Segoe UI")
        font.setPixelSize(12)
        painter.setFont(font)
        for label in labels:
            if not self.renderer.object_visible(label.source):
                continue
            if self.renderer.layer_opacity[label.source.layer] <= 0:
                continue
            self._draw_label_chip(
                painter,
                self._label_point(label.x, label.y, width),
                label.text,
                QColor("#7ee2ce"),
            )

    def fit(self):
        if not self.board:
            return
        a, b, c, d = self.board.bounds()
        self.cx, self.cy = (a + c) / 2, (b + d) / 2
        self.scale = max(
            0.05,
            min(
                (self.width() - 100) / max(c - a, 1),
                (self.height() - 100) / max(d - b, 1),
            ),
        )
        self.update()
        self.viewChanged.emit()

    def focus_bounds(self, bounds, padding=1.3):
        a, b, c, d = bounds
        self.cx, self.cy = (a + c) / 2, (b + d) / 2
        self.scale = max(
            0.05,
            min(
                5000,
                self.width() / max((c - a) * padding, 3),
                self.height() / max((d - b) * padding, 3),
            ),
        )
        self.update()
        self.viewChanged.emit()

    def world(self, point):
        sign = -1 if self.bottom_view else 1
        return self.cx + sign * (point.x() - self.width() / 2) / self.scale, self.cy - (
            point.y() - self.height() / 2
        ) / self.scale

    def screen(self, point):
        sign = -1 if self.bottom_view else 1
        return QPointF(
            sign * (point[0] - self.cx) * self.scale + self.width() / 2,
            (self.cy - point[1]) * self.scale + self.height() / 2,
        )

    def zoom(self, factor, anchor=None):
        anchor = anchor or QPointF(self.width() / 2, self.height() / 2)
        before = self.world(anchor)
        self.scale = max(0.05, min(5000, self.scale * factor))
        after = self.world(anchor)
        self.cx += before[0] - after[0]
        self.cy += before[1] - after[1]
        self.update()
        self.viewChanged.emit()

    def snap(self, point):
        if not self.snap_enabled:
            return point
        radius = 9 / self.scale
        # At full-board scale don't scan the entire board just to snap a cursor.
        radius = min(radius, 2.5)
        cx, cy = math.floor(point[0] / 5), math.floor(point[1] / 5)
        candidates = [
            o
            for x in range(cx - 1, cx + 2)
            for y in range(cy - 1, cy + 2)
            for o in self.snap_cells.get((x, y), [])
            if self.renderer.object_visible(o)
        ]
        nearest = min(
            candidates, key=lambda o: math.dist(point, (o.x, o.y)), default=None
        )
        if nearest and math.dist(point, (nearest.x, nearest.y)) <= radius:
            return nearest.x, nearest.y
        return point

    def set_measure(self, enabled):
        self.measure_mode = enabled
        self.measure_points = []
        self.snap_point = None
        if enabled:
            self.edge_mode = False
            self.selection = -1
            self.selected.emit(-1)
        self.setCursor(
            Qt.CursorShape.CrossCursor if enabled else Qt.CursorShape.ArrowCursor
        )
        self.update()

    def paintEvent(self, event):
        start = time.perf_counter()
        painter = QPainter(self)
        w, h = self.width(), self.height()
        key = (
            w,
            h,
            self.scale,
            self.cx,
            self.cy,
            self.selection,
            self.net,
            self.grid,
            self.bottom_view,
            bytes(self.renderer.visible),
            self.renderer.active_layer,
            self.renderer.pour_mode,
            self.renderer.pour_opacity,
        )
        if key != self._frame_key:
            pixels = self.renderer.render(
                w, h, self.scale, self.cx, self.cy, self.selection, self.net, self.grid
            )
            self._image = QImage(
                memoryview(pixels).cast("B"), w, h, w * 4, QImage.Format.Format_RGB32
            ).copy()
            self._frame_key = key
        if self.bottom_view:
            painter.save()
            painter.translate(w, 0)
            painter.scale(-1, 1)
            painter.drawImage(0, 0, self._image)
            painter.restore()
        else:
            painter.drawImage(0, 0, self._image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.board:
            painter.setFont(QFont("Segoe UI", 9))
            for obj in self.visible_texts():
                if not self.renderer.object_visible(obj):
                    continue
                layer_opacity = self.renderer.layer_opacity[obj.layer]
                if layer_opacity <= 0:
                    continue
                point = self.screen((obj.x, obj.y))
                height_px = obj.height * self.scale if obj.height else 12
                if (
                    -150 < point.x() < w + 150
                    and -50 < point.y() < h + 50
                    and height_px >= 5
                ):
                    painter.save()
                    font = QFont("Segoe UI")
                    font.setPixelSize(max(6, min(250, round(height_px))))
                    painter.setFont(font)
                    layer = self.board.layers[self.renderer.layer_ids[obj.layer]]
                    color = QColor(layer.color)
                    if self.net and obj.net != self.net:
                        layer_opacity *= 0.22
                    color.setAlphaF(layer_opacity)
                    painter.setPen(color)
                    painter.translate(point)
                    painter.rotate(obj.rotation if self.bottom_view else -obj.rotation)
                    if bool(obj.properties.get("mirrored", False)) != self.bottom_view:
                        painter.scale(-1, 1)
                    width_px = painter.fontMetrics().horizontalAdvance(obj.text)
                    justify = obj.properties.get("justify", "LEFT")
                    offset = (
                        -width_px / 2
                        if justify == "CENTER"
                        else -width_px
                        if justify == "RIGHT"
                        else 0
                    )
                    painter.drawText(QPointF(offset, 0), obj.text)
                    painter.restore()
        if self.board:
            # Screen-space annotation chips: pin numbers and net names.
            painter.save()
            self._draw_pad_annotations(painter, w)
            self._draw_net_labels(painter, w)
            painter.restore()
        if self.board:
            for index, color in (
                (self.hover_index, "#ffc96b"),
                (self.edge_first, "#64dec2"),
            ):
                if index is not None and index >= 0:
                    obj = self.board.objects[index]
                    if not self.renderer.object_visible(obj):
                        continue
                    a, b, c, d = obj.bounds()
                    painter.setPen(QPen(QColor(color), 1, Qt.PenStyle.DashLine))
                    painter.drawRect(
                        QRectF(self.screen((a, b)), self.screen((c, d)))
                        .normalized()
                        .adjusted(-3, -3, 3, 3)
                    )
        if self.board and self.query_indices:
            for index in self.query_indices:
                if not (0 <= index < len(self.board.objects)):
                    continue
                obj = self.board.objects[index]
                if not self.renderer.object_visible(obj):
                    continue
                if self.renderer.layer_opacity[obj.layer] <= 0:
                    continue
                if obj.kind == "track" and len(obj.points) >= 2:
                    color = QColor("#ffd773")
                    color.setAlphaF(0.75)
                    pen = QPen(color, max(1.0, obj.width * self.scale))
                    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                    painter.setPen(pen)
                    painter.drawPolyline(QPolygonF([self.screen(p) for p in obj.points]))
                else:
                    a, b, c, d = obj.bounds()
                    painter.setPen(QPen(QColor("#ffd773"), 1, Qt.PenStyle.DashLine))
                    painter.drawRect(
                        QRectF(self.screen((a, b)), self.screen((c, d)))
                        .normalized()
                        .adjusted(-3, -3, 3, 3)
                    )
        if self.board and self.query_pair:
            first, second, gap_first, gap_second, distance = self.query_pair
            for index, color in ((first, "#64dec2"), (second, "#ff9c6b")):
                if 0 <= index < len(self.board.objects):
                    obj = self.board.objects[index]
                    a, b, c, d = obj.bounds()
                    painter.setPen(QPen(QColor(color), 1, Qt.PenStyle.DashLine))
                    painter.drawRect(
                        QRectF(self.screen((a, b)), self.screen((c, d)))
                        .normalized()
                        .adjusted(-3, -3, 3, 3)
                    )
            a, b = self.screen(gap_first), self.screen(gap_second)
            painter.setPen(QPen(QColor("#ffda79"), 2))
            painter.drawLine(a, b)
            for point in (a, b):
                painter.drawEllipse(point, 4, 4)
            painter.drawText(
                (a + b) / 2 + QPointF(9, -9), "≈ " + self.length(distance, 4)
            )
        if self.edge_result:
            result = self.edge_result
            a, b = self.screen(result.first_point), self.screen(result.second_point)
            painter.setPen(QPen(QColor("#ffda79"), 2))
            painter.drawLine(a, b)
            for point in (a, b):
                painter.drawEllipse(point, 4, 4)
            painter.drawText(
                (a + b) / 2 + QPointF(9, -9), "≈ " + self.length(result.distance_mm, 4)
            )
        if self.measure_points:
            first = self.measure_points[0]
            second = (
                self.measure_points[1]
                if len(self.measure_points) == 2
                else self.mouse_world
            )
            a, b = self.screen(first), self.screen(second)
            painter.setPen(QPen(QColor("#64dec2"), 1.5, Qt.PenStyle.DashLine))
            painter.drawLine(a, b)
            for point in (a, b):
                painter.drawLine(point + QPointF(-5, 0), point + QPointF(5, 0))
                painter.drawLine(point + QPointF(0, -5), point + QPointF(0, 5))
            painter.setPen(QColor("#64dec2"))
            painter.drawText(
                (a + b) / 2 + QPointF(8, -8), self.length(math.dist(first, second))
            )
        if self.measure_mode and self.snap_point is not None:
            p = self.screen(self.snap_point)
            painter.setPen(QPen(QColor("#ffd773"), 1.5))
            painter.drawRect(QRectF(p.x() - 5, p.y() - 5, 10, 10))
        if self.zoom_box_start is not None and self.zoom_box_end is not None:
            painter.setPen(QPen(QColor("#68d9c3"), 1.5, Qt.PenStyle.DashLine))
            painter.setBrush(QColor(100, 222, 194, 25))
            painter.drawRect(
                QRectF(self.zoom_box_start, self.zoom_box_end).normalized()
            )
            painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setFont(QFont("Segoe UI", 9))
        painter.setPen(QColor("#7992a6"))
        painter.drawText(
            20,
            27,
            "LAYOUT · 拖动元件 / R 旋转 / T 布线 / Esc 取消 · 未进行 DRC"
            if self.layout_tool and self.layout_tool.controller.enabled
            else "EDGE DISTANCE · 选择对象 → Tab 切换候选 → Enter 确认（两次）"
            if self.edge_mode
            else "MEASURE · 中心吸附（Alt 临时关闭）"
            if self.measure_mode and self.snap_enabled
            else "MEASURE · 自由测量"
            if self.measure_mode
            else "BOTTOM VIEW · 底面镜像 / 坐标为原板坐标"
            if self.bottom_view
            else "TOP VIEW · 只读",
        )
        if not self.board:
            painter.setPen(QColor("#b8cbd8"))
            painter.setFont(QFont("Microsoft YaHei", 16))
            painter.drawText(
                QRectF(30, h / 2 - 70, w - 60, 140),
                Qt.AlignmentFlag.AlignCenter,
                "打开或拖入 PCB 文件\nAllegro BRD · 项目内独立解析（无需 Cadence）\n也支持 PCB JSON / KiCad 文件",
            )
        # A scale bar in physical units.
        unit_scale = 0.0254 if self.units == "mil" else 1
        length = unit_scale * 10 ** math.floor(
            math.log10(120 / self.scale / unit_scale)
        )
        if length * self.scale < 50:
            length *= 5
        px = length * self.scale
        painter.setPen(QPen(QColor("#b8cbd8"), 1.5))
        painter.setFont(QFont("Segoe UI", 9))
        painter.drawLine(QPointF(w - 30 - px, h - 32), QPointF(w - 30, h - 32))
        painter.drawLine(QPointF(w - 30 - px, h - 36), QPointF(w - 30 - px, h - 28))
        painter.drawLine(QPointF(w - 30, h - 36), QPointF(w - 30, h - 28))
        painter.drawText(
            QRectF(w - 30 - px, h - 58, px, 20),
            Qt.AlignmentFlag.AlignCenter,
            f"{length / unit_scale:g} {self.units}",
        )
        if self.layout_tool:
            self.layout_tool.paint(painter)
        painter.end()
        self.frameRendered.emit((time.perf_counter() - start) * 1000)

    def wheelEvent(self, event):
        self.zoom(1.2 ** (event.angleDelta().y() / 120), event.position())

    def mousePressEvent(self, event):
        self.setFocus()
        if self.layout_tool and self.layout_tool.press(event):
            return
        if (
            event.button() == Qt.MouseButton.LeftButton
            and event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        ):
            self.zoom_box_start = self.zoom_box_end = event.position()
        elif (
            event.button() in (Qt.MouseButton.MiddleButton, Qt.MouseButton.RightButton)
            or self.space_down
        ):
            self.pan_start, self.pan_origin = event.position(), (self.cx, self.cy)
            self._right_press = (
                event.position()
                if event.button() == Qt.MouseButton.RightButton
                else None
            )
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif event.button() == Qt.MouseButton.LeftButton:
            point = self.world(event.position())
            if self.measure_mode:
                if not event.modifiers() & Qt.KeyboardModifier.AltModifier:
                    point = self.snap(point)
                if len(self.measure_points) == 2:
                    self.measure_points = []
                self.measure_points.append(point)
                if len(self.measure_points) == 2:
                    a, b = self.measure_points
                    self.measured.emit(
                        math.dist(a, b), abs(a[0] - b[0]), abs(a[1] - b[1])
                    )
            else:
                self.pick_at(point)
            self.update()

    def mouseMoveEvent(self, event):
        if self.layout_tool and self.layout_tool.move(event):
            return
        self.mouse_world = self.world(event.position())
        self.snap_point = (
            self.snap(self.mouse_world)
            if self.measure_mode
            and not event.modifiers() & Qt.KeyboardModifier.AltModifier
            else None
        )
        self.cursorMoved.emit(*self.mouse_world)
        if self.zoom_box_start is not None:
            self.zoom_box_end = event.position()
            self.update()
        elif self.pan_start is not None:
            delta = event.position() - self.pan_start
            self.cx = (
                self.pan_origin[0]
                - (-1 if self.bottom_view else 1) * delta.x() / self.scale
            )
            self.cy = self.pan_origin[1] + delta.y() / self.scale
            self.update()
            self.viewChanged.emit()
        elif self.measure_mode:
            self.update()
        elif not self.edge_mode:
            self.hover_timer.start()

    def mouseReleaseEvent(self, event):
        if self.layout_tool and self.layout_tool.release(event):
            return
        if self.zoom_box_start is not None:
            a, b = self.zoom_box_start, event.position()
            self.zoom_box_start = self.zoom_box_end = None
            if abs(a.x() - b.x()) > 8 and abs(a.y() - b.y()) > 8:
                p, q = self.world(a), self.world(b)
                self.focus_bounds(
                    (
                        min(p[0], q[0]),
                        min(p[1], q[1]),
                        max(p[0], q[0]),
                        max(p[1], q[1]),
                    ),
                    1.05,
                )
            self.update()
            return
        if self.pan_start is not None:
            show_context = (
                self._right_press is not None
                and (event.position() - self._right_press).manhattanLength() < 4
            )
            self.pan_start = None
            self.setCursor(
                Qt.CursorShape.CrossCursor
                if self.measure_mode
                else Qt.CursorShape.ArrowCursor
            )
            if show_context and self.board:
                point = self.world(event.position())
                self.pick_at(point)
                index = self.selection
                if index >= 0:
                    self.selection = index
                    self.selected.emit(index)
                    self.update()
                    obj = self.board.objects[index]
                    menu = QMenu(self)
                    if obj.net:
                        menu.addAction(
                            f"高亮网络 {obj.net}",
                            lambda: self.netRequested.emit(obj.net),
                        )
                    menu.addAction(
                        "定位此对象", lambda: self.focus_bounds(obj.bounds(), 3)
                    )
                    menu.addAction(
                        "复制对象属性",
                        lambda: QApplication.clipboard().setText(
                            f"{obj.id}\t{obj.kind}\t{obj.layer}\t{obj.refdes}.{obj.pin}\t{obj.net}\t{obj.x:.6f},{obj.y:.6f} mm"
                        ),
                    )
                    menu.exec(event.globalPosition().toPoint())
            self.viewChanged.emit()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Space:
            self.space_down = True
        elif event.key() == Qt.Key.Key_Escape:
            if self.layout_tool:
                self.layout_tool.cancel()
            self.selection = -1
            self.measure_points = []
            self.edge_first = None
            self.edgeFirstChanged.emit(None)
            self.edge_result = None
            self.query_indices = []
            self.query_pair = None
            self.reset_candidates()
            self.zoom_box_start = self.zoom_box_end = None
            self.selected.emit(-1)
            self.update()
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.edge_mode:
            self.use_edge_candidate()
        else:
            super().keyPressEvent(event)

    def keyReleaseEvent(self, event):
        if event.key() == Qt.Key.Key_Space:
            self.space_down = False
        else:
            super().keyReleaseEvent(event)

    def focusOutEvent(self, event):
        self.space_down = False
        self.pan_start = None
        if self.layout_tool:
            self.layout_tool.cancel()
        super().focusOutEvent(event)

    def leaveEvent(self, event):
        self.hover_timer.stop()
        self.hover_index = -1
        self.hoverChanged.emit(-1)
        self.update()
        super().leaveEvent(event)
