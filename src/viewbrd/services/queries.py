"""Pure board searches and inspection formatting, independently testable from Qt."""

import math
from ..domain.model import Board, Entity


def format_length(value: float, units="mm", precision=4) -> str:
    if units not in ("mm", "mil"):
        raise ValueError(f"Unsupported units: {units}")
    return f"{value / (0.0254 if units == 'mil' else 1):.{precision}f} {units}"


class BoardIndex:
    def __init__(self, board: Board):
        self.board = board
        self.net_indices: dict[str, list[int]] = {}
        self.search_text = []
        for index, obj in enumerate(board.objects):
            if obj.net:
                self.net_indices.setdefault(obj.net, []).append(index)
            self.search_text.append(
                " ".join(
                    (
                        obj.id,
                        obj.kind,
                        obj.layer,
                        obj.net,
                        obj.refdes,
                        obj.pin,
                        f"{obj.refdes}.{obj.pin}",
                        obj.package,
                    )
                ).casefold()
            )

    def search(self, query: str, kind="", limit=500) -> tuple[list[int], int]:
        words, indices, count = query.casefold().split(), [], 0
        for index, (obj, text) in enumerate(zip(self.board.objects, self.search_text)):
            if (kind and obj.kind != kind) or not all(word in text for word in words):
                continue
            count += 1
            if len(indices) < limit:
                indices.append(index)
        return indices, count


def describe_entity(obj: Entity, units="mm") -> list[tuple[str, object]]:
    length = lambda value: format_length(value, units)
    labels = {
        "pad": "焊盘",
        "via": "过孔",
        "track": "走线",
        "polygon": "铜皮",
        "outline": "板框",
        "component": "器件",
        "silk": "丝印",
        "text": "文字",
    }
    a, b, c, d = obj.bounds()
    rows = [
        ("对象", labels.get(obj.kind, obj.kind)),
        ("ID", obj.id),
        ("图层", obj.layer),
        ("网络", obj.net or "—"),
    ]
    if obj.kind in ("pad", "via", "component"):
        rows.extend(
            [
                ("X", length(obj.x)),
                ("Y", length(obj.y)),
                (
                    "包围盒尺寸" if obj.points else "宽 × 高",
                    f"{length(obj.width)} × {length(obj.height or obj.width)}",
                ),
                ("旋转", f"{obj.rotation:g}°"),
            ]
        )
    else:
        rows.extend(
            [
                ("最小 X / Y", f"{length(a)}, {length(b)}"),
                ("最大 X / Y", f"{length(c)}, {length(d)}"),
            ]
        )
    if obj.kind == "track":
        rows.append(("线宽", length(obj.width)))
        rows.append(
            (
                "路径长度",
                length(
                    sum(math.dist(p, q) for p, q in zip(obj.points, obj.points[1:]))
                ),
            )
        )
    if obj.drill:
        rows.append(("孔径", length(obj.drill)))
    for key, value in (("位号", obj.refdes), ("引脚", obj.pin), ("封装", obj.package)):
        if value:
            rows.append((key, value))
    if obj.points:
        rows.append(("顶点数", len(obj.points)))
    rows.extend(obj.properties.items())
    return rows
