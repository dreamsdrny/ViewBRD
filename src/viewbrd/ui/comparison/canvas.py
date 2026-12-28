"""Existing native board canvas plus localized vector difference overlays."""

from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen

from ..canvas import BoardCanvas


class ComparisonCanvas(BoardCanvas):
    def __init__(self, renderer, parent=None):
        super().__init__(renderer, parent)
        self.difference_regions = []
        self.review_markers = []
        self.grid = False

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.difference_regions and not self.review_markers:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for region in self.difference_regions:
            points = region["points"]
            if not points:
                continue
            color = QColor("#54e795" if region["status"] == "added" else "#ff6978")
            painter.setPen(QPen(color, 2))
            path = QPainterPath()
            path.setFillRule(Qt.FillRule.OddEvenFill)
            for ring in (points, *region.get("holes", [])):
                path.moveTo(self.screen(ring[0]))
                for point in ring[1:]:
                    path.lineTo(self.screen(point))
                if region["type"] == "polygon":
                    path.closeSubpath()
            color.setAlpha(120)
            if region["type"] == "polygon":
                painter.fillPath(path, color)
            painter.drawPath(path)
        for label, bounds in self.review_markers:
            x0, y0, x1, y1 = bounds
            rect = QRectF(self.screen((x0, y0)), self.screen((x1, y1))).normalized().adjusted(-4, -4, 4, 4)
            painter.setPen(QPen(QColor("#f5cd6e"), 1.5, Qt.PenStyle.DashLine))
            painter.drawRect(rect)
            painter.setPen(QColor("#f5cd6e"))
            painter.drawText(rect.topLeft() + QPointF(4, -5), label)
        painter.end()
