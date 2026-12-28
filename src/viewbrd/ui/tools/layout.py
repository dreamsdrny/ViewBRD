"""Placement drag and two-click 45-degree route tool with non-mutating previews."""

import math

from PySide6.QtCore import Qt, QPointF
from PySide6.QtGui import QColor, QPen, QPolygonF

from ...design.geometry import snap_grid, route_points
from ...domain.errors import BoardError


class LayoutTool:
    def __init__(self, controller):
        self.controller = controller
        self.drag = None
        self.destination = None
        self.route_start = None
        self.route_end = None

    def cancel(self):
        self.drag = self.destination = None
        self.route_start = self.route_end = None
        features = getattr(self.controller, "features", None)
        if features is not None:
            features.via.place_on_canvas.setChecked(False)
        self.controller.window.canvas.update()

    def route_point(self, point, modifiers):
        canvas, panel = self.controller.window.canvas, self.controller.panel
        if not modifiers & Qt.KeyboardModifier.AltModifier:
            pads = [
                o
                for o in canvas.board.objects
                if o.kind in ("pad", "via")
                and o.layer == panel.layer.currentData()
                and o.net == panel.net.currentText()
                and canvas.renderer.object_visible(o)
            ]
            nearest = min(
                pads, key=lambda o: math.dist(point, (o.x, o.y)), default=None
            )
            if nearest and math.dist(point, (nearest.x, nearest.y)) <= min(
                9 / canvas.scale, 2.5
            ):
                return nearest.x, nearest.y
        return self.snapped(point, modifiers)

    def snapped(self, point, modifiers):
        return (
            point
            if modifiers & Qt.KeyboardModifier.AltModifier
            else snap_grid(point, self.controller.panel.grid.value())
        )

    def press(self, event):
        control = self.controller
        canvas = control.window.canvas
        if (
            not control.enabled
            or event.button() != Qt.MouseButton.LeftButton
            or canvas.space_down
            or event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        ):
            return False
        point = canvas.world(event.position())
        if control.features.via.place_on_canvas.isChecked():
            point = self.snapped(point, event.modifiers())
            form = control.features.via
            form.x.setValue(point[0])
            form.y.setValue(point[1])
            # Always create a new physical via; a selected imported object is
            # not an implicit replacement target.
            control.features.via_command(False)
            return True
        if control.window.explorer_tabs.currentIndex() == control.features.index:
            self.cancel()
            canvas.pick_at(point)
            return True
        if control.route_action.isChecked():
            try:
                point = self.route_point(point, event.modifiers())
                if self.route_start is None:
                    if not control.panel.net.currentText():
                        raise BoardError("先选择布线网络")
                    self.route_start = self.route_end = point
                else:
                    start = self.route_start
                    self.cancel()
                    control.add_route(start, point)
            except BoardError as exc:
                control.error(str(exc))
            canvas.update()
            return True
        hits = canvas.renderer.pick_many(*point, 5 / canvas.scale)
        owner = next(
            (
                control.editor.document.owner(control.window.board.objects[i].id)
                for i in hits
                if control.editor.document.owner(control.window.board.objects[i].id)
            ),
            None,
        )
        if owner is None:
            canvas.pick_at(point)
            return True
        pose = control.editor.document.placements[owner]
        index = next(
            i for i, o in enumerate(control.window.board.objects) if o.id == owner
        )
        canvas.reset_candidates()
        canvas.choose_candidate(index)
        if pose.locked:
            control.error("元件已锁定，请先解锁")
        else:
            self.drag = (owner, point, (pose.x, pose.y))
            self.destination = (pose.x, pose.y)
        return True

    def move(self, event):
        canvas = self.controller.window.canvas
        if canvas.pan_start is not None or canvas.zoom_box_start is not None:
            return False
        point = canvas.world(event.position())
        if self.controller.enabled and self.controller.features.via.place_on_canvas.isChecked():
            canvas.mouse_world = point
            canvas.cursorMoved.emit(*point)
            canvas.update()
            return True
        if self.drag:
            _, start, origin = self.drag
            self.destination = self.snapped(
                (origin[0] + point[0] - start[0], origin[1] + point[1] - start[1]),
                event.modifiers(),
            )
            canvas.cursorMoved.emit(*point)
            canvas.update()
            return True
        if self.route_start is not None:
            self.route_end = self.route_point(point, event.modifiers())
            canvas.update()
            return True
        return False

    def release(self, event):
        if self.drag and event.button() == Qt.MouseButton.LeftButton:
            owner, start, origin = self.drag
            point = self.controller.window.canvas.world(event.position())
            if math.dist(start, point) * self.controller.window.canvas.scale < 3:
                self.cancel()
                return True
            target = self.snapped(
                (origin[0] + point[0] - start[0], origin[1] + point[1] - start[1]),
                event.modifiers(),
            )
            self.cancel()
            if math.dist(origin, target) > 1e-9:
                self.controller.place(owner, *target)
            return True
        return False

    def paint(self, painter):
        canvas = self.controller.window.canvas
        painter.save()
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#76ffd6"), 1.5, Qt.PenStyle.DashLine))
        if self.controller.enabled and self.controller.features.via.place_on_canvas.isChecked():
            point = self.snapped(canvas.mouse_world, Qt.KeyboardModifier.NoModifier)
            diameter = self.controller.features.via.diameter.value()
            center = canvas.screen(point)
            radius = diameter * canvas.scale / 2
            painter.drawEllipse(center, radius, radius)
            drill_radius = self.controller.features.via.drill.value() * canvas.scale / 2
            painter.drawEllipse(center, drill_radius, drill_radius)
            painter.drawText(center + QPointF(10, -10), "放孔 · 单击提交 / Esc 取消")
        if self.drag and self.destination:
            owner, _, origin = self.drag
            dx, dy = self.destination[0] - origin[0], self.destination[1] - origin[1]
            for obj in self.controller.window.board.objects:
                if self.controller.editor.document.owner(
                    obj.id
                ) == owner and canvas.renderer.object_visible(obj):
                    painter.drawPolygon(
                        QPolygonF(
                            [canvas.screen((x + dx, y + dy)) for x, y in obj.contour()]
                        )
                    )
            painter.drawText(
                canvas.screen(self.destination) + QPointF(10, -10),
                f"{self.destination[0]:.3f}, {self.destination[1]:.3f} mm",
            )
        if self.route_start is not None and self.route_end is not None:
            try:
                painter.drawPolyline(
                    QPolygonF(
                        [
                            canvas.screen(p)
                            for p in route_points(self.route_start, self.route_end)
                        ]
                    )
                )
            except BoardError:
                pass
        painter.restore()
