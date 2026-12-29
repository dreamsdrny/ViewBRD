"""Screen-space annotation labels derived from the imported model.

Pin numbers come from pad refdes/pin fields (every importer provides
them); net names follow the highlighted or selected net. These are
display-only annotations over the raster image, never board geometry.
"""

from __future__ import annotations

from dataclasses import dataclass
import math

from ..domain.model import Entity

# Chip labels are fixed-size on screen; only pads large enough at the
# current zoom get a pin label so a full-board view stays readable.
PIN_MIN_PX = 9.0
PIN_LABEL_CAP = 1500
NET_LABEL_CAP = 120
PAD_ANNOTATION_CAP = 1200


@dataclass(frozen=True)
class Label:
    x: float
    y: float
    text: str
    source: Entity


def _in_viewport(obj_x: float, obj_y: float, viewport) -> bool:
    left, bottom, right, top = viewport
    return left <= obj_x <= right and bottom <= obj_y <= top


def collect_pin_labels(
    objects, viewport, min_feature_mm: float, cap: int = PIN_LABEL_CAP
) -> list[Label]:
    """Pin-number labels for pads that are large enough at the current zoom.

    Pads are layered objects: the same pin may exist on several layers,
    so the dedupe key includes the layer and the caller still filters
    per-layer visibility while drawing.
    """
    labels: list[Label] = []
    seen: set[tuple] = set()
    for obj in objects:
        if obj.kind != "pad" or not obj.pin:
            continue
        if not _in_viewport(obj.x, obj.y, viewport):
            continue
        size = max(obj.width, obj.height or obj.width)
        if size <= 0 or size < min_feature_mm:
            continue
        key = (round(obj.x, 3), round(obj.y, 3), obj.pin, obj.layer)
        if key in seen:
            continue
        seen.add(key)
        labels.append(Label(obj.x, obj.y, obj.pin, obj))
        if len(labels) >= cap:
            break
    return labels


def _polyline_midpoint(points) -> tuple[float, float]:
    lengths = [math.dist(a, b) for a, b in zip(points, points[1:])]
    total = sum(lengths)
    if total <= 0:
        return points[0]
    target = total / 2
    for (a, b), length in zip(zip(points, points[1:]), lengths):
        if target <= length:
            ratio = target / length if length > 0 else 0.0
            return (a[0] + (b[0] - a[0]) * ratio, a[1] + (b[1] - a[1]) * ratio)
        target -= length
    return points[-1]


def collect_net_labels(objects, net: str, viewport, cap: int = NET_LABEL_CAP) -> list[Label]:
    """Net-name labels along the visible part of one net.

    Labels sit at track midpoints; a pad/via centre is used as a
    fallback when no track of the net is inside the viewport.
    """
    if not net:
        return []
    labels: list[Label] = []
    fallback: Label | None = None
    for obj in objects:
        if obj.net != net:
            continue
        if obj.kind == "track":
            if len(obj.points) < 2:
                continue
            midpoint = _polyline_midpoint(obj.points)
            if not _in_viewport(midpoint[0], midpoint[1], viewport):
                continue
            labels.append(Label(midpoint[0], midpoint[1], net, obj))
            if len(labels) >= cap:
                return labels
        elif obj.kind in ("pad", "via") and fallback is None:
            if _in_viewport(obj.x, obj.y, viewport):
                fallback = Label(obj.x, obj.y, net, obj)
    if not labels and fallback is not None:
        labels.append(fallback)
    return labels


def pad_font_px(
    size_mm: float,
    scale: float,
    *,
    ratio: float = 0.6,
    minimum: int = 7,
    maximum: int = 24,
) -> int:
    """Adaptive chip font size: tracks the pad/line size on screen, clamped
    to a readable range so tiny pads never get sub-pixel text and huge pads
    never get oversized labels."""
    if size_mm <= 0 or scale <= 0:
        return minimum
    px = size_mm * scale * ratio
    return int(max(minimum, min(maximum, round(px))))


@dataclass(frozen=True)
class PadAnnotation:
    source: Entity
    pin: str
    net: str
    pin_font_px: int
    net_font_px: int
    priority: float


def collect_pad_annotations(
    objects,
    viewport,
    scale: float,
    *,
    min_px: float = PIN_MIN_PX,
    cap: int = PAD_ANNOTATION_CAP,
) -> list[PadAnnotation]:
    """Per-pad pin-number + net-name candidates with adaptive font sizes.

    Only pads large enough at the current zoom qualify. Candidates are
    returned largest-pad-first so the screen-space declutter pass keeps the
    most prominent pads when the view is dense. Multi-layer instances of the
    same pin are not deduped here: they land on the same screen spot and the
    declutter pass naturally keeps a single chip.
    """
    annotations: list[PadAnnotation] = []
    for obj in objects:
        if obj.kind != "pad" or not (obj.pin or obj.net):
            continue
        if not _in_viewport(obj.x, obj.y, viewport):
            continue
        width = obj.width
        height = obj.height or obj.width
        size = max(width, height)
        if size <= 0 or size * scale < min_px:
            continue
        short = min(width, height)
        if short <= 0:
            short = size
        annotations.append(
            PadAnnotation(
                obj,
                obj.pin,
                obj.net,
                pad_font_px(short, scale, ratio=0.62, minimum=7, maximum=22),
                pad_font_px(short, scale, ratio=0.5, minimum=7, maximum=18),
                width * height,
            )
        )
    annotations.sort(key=lambda a: -a.priority)
    return annotations[:cap]


def declutter(rects, padding: float = 2.0) -> list[int]:
    """Greedy screen-space label placement.

    ``rects`` are (x0, y0, x1, y1) in priority order. A label is accepted only
    if its inflated rect does not overlap any already-accepted label, so dense
    regions drop lower-priority chips instead of drawing an unreadable pile.
    Returns the accepted indices, in input order.
    """
    accepted: list[int] = []
    placed: list[tuple] = []
    for index, (x0, y0, x1, y1) in enumerate(rects):
        box = (x0 - padding, y0 - padding, x1 + padding, y1 + padding)
        overlap = any(
            not (box[2] <= p[0] or box[0] >= p[2] or box[3] <= p[1] or box[1] >= p[3])
            for p in placed
        )
        if overlap:
            continue
        accepted.append(index)
        placed.append(box)
    return accepted
