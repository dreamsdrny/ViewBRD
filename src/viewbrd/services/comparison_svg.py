"""True vector per-layer overlays with review IDs; no screenshots or vendor calls."""

from html import escape
import math
import re

from ..comparison.layers import difference_numbers, difference_on_layer
from ..comparison.insights import finding
from ..domain.errors import ImportCancelled

COLORS = {"unchanged": "#82919c", "deleted": "#cf2346", "added": "#048451", "unresolved": "#784cb5", "unsupported": "#bd6b00"}
XML_INVALID = re.compile(r"[^\x09\x0A\x0D\x20-\uD7FF\uE000-\uFFFD\U00010000-\U0010FFFF]")


def xml(value):
    return escape(XML_INVALID.sub("�", str(value)), quote=True)


def n(value):
    if not math.isfinite(value):
        raise ValueError("SVG 坐标必须是有限数字")
    return format(value, ".15g")


def entity_bounds(obj):
    if obj.kind != "text":
        return obj.bounds()
    # Font substitution extent is used only for viewport/markers, not comparison.
    height = obj.height or 1
    width = sum(1 if ord(ch) > 255 else .65 for ch in obj.text) * height
    offset = -width if obj.properties.get("justify") == "RIGHT" else -width / 2 if obj.properties.get("justify") == "CENTER" else 0
    radians = math.radians(obj.rotation)
    c, s = math.cos(radians), math.sin(radians)
    pts = []
    for x, y in ((offset, -height * .3), (offset + width, -height * .3), (offset, height * 1.3), (offset + width, height * 1.3)):
        if obj.properties.get("mirrored"):
            x = -x
        pts.append((obj.x + c * x - s * y, obj.y + s * x + c * y))
    return min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)


def path_ring(points, closed=True):
    if not points:
        return ""
    return "M" + " L".join(f"{n(x)},{n(-y)}" for x, y in points) + (" Z" if closed else "")


def object_svg(obj, color, opacity):
    title = xml(f"{obj.kind} {obj.refdes}.{obj.pin} Net={obj.net}；仅导入二维子集")
    if obj.kind == "text":
        anchor = {"LEFT": "start", "CENTER": "middle", "RIGHT": "end"}.get(obj.properties.get("justify"), "start")
        mirror = " scale(-1,1)" if obj.properties.get("mirrored") else ""
        return (f'<text transform="translate({n(obj.x)},{n(-obj.y)}) rotate({n(-obj.rotation)}){mirror}" '
                f'font-family="Microsoft YaHei,Segoe UI,sans-serif" font-size="{n(obj.height or 1)}" text-anchor="{anchor}" '
                f'fill="{color}" opacity="{opacity}"><title>{title}</title>{xml(obj.text)}</text>')
    if obj.kind in ("track", "outline", "silk", "component"):
        closed = obj.kind == "component"
        width = obj.width if obj.kind in ("track", "silk", "outline") else .06
        return (f'<path d="{path_ring(obj.contour(), closed)}" fill="none" stroke="{color}" stroke-width="{n(max(width, .01))}" '
                f'stroke-linecap="round" stroke-linejoin="round" opacity="{opacity}"><title>{title}</title></path>')
    rings = [obj.contour(), *obj.holes]
    if obj.drill > 0 and obj.kind in ("pad", "via"):
        rings.append([(obj.x + obj.drill / 2 * math.cos(i * math.tau / 96), obj.y + obj.drill / 2 * math.sin(i * math.tau / 96)) for i in range(96)])
    return (f'<path d="{" ".join(path_ring(r) for r in rings)}" fill="{color}" fill-rule="evenodd" opacity="{opacity}" '
            f'stroke="{color}" stroke-width="0.015"><title>{title}</title></path>')


def write_layer_svg(result, pair, stream, *, cancelled=None, progress=None):
    """Stream a single layer; every locatable result gets an ID and callout.

    Layer-level unknowns have a banner (no invented XY). Original BRD is never
    edited. Negative layers remain explicitly marked as incomplete display.
    """
    check = cancelled or (lambda: False)
    publish = progress or (lambda text: None)
    objects = [(side, i, o) for side, board, lid in (("baseline", result.baseline, pair.baseline), ("target", result.target, pair.target))
               for i, o in enumerate(board.objects) if lid is not None and o.layer == lid]
    ds = [d for d in result.differences if difference_on_layer(d, pair)]
    nums = difference_numbers(result)
    bounds = [entity_bounds(o) for side, i, o in objects]
    bounds += [d.bounds for d in ds if d.bounds]
    if bounds:
        a, b, c, d = min(v[0] for v in bounds), min(v[1] for v in bounds), max(v[2] for v in bounds), max(v[3] for v in bounds)
    else:
        a, b, c, d = 0, 0, 100, 60
    width, height = max(c - a, 10), max(d - b, 10)
    font = max(width / 130, .3)
    margin, header = font * 4, font * 8
    negative = (pair.baseline in result.baseline.import_report.get("negative_layers", []) or pair.target in result.target.import_report.get("negative_layers", []))
    stream.write(f'<svg xmlns="http://www.w3.org/2000/svg" width="1600" height="1000" viewBox="{n(a-margin)} {n(-d-header)} {n(width+margin*2)} {n(height+header+margin)}">\n')
    stream.write(f'<title>{xml(pair.label)} BRD 单层核对</title><desc>坐标单位 mm，X 向右，Y 向上；灰色未变，红色旧，绿色新，紫色待确认。文字为替代字体，曲线离散；非制造认证。</desc>\n')
    stream.write(f'<rect x="{n(a-margin)}" y="{n(-d-header)}" width="{n(width+margin*2)}" height="{n(height+header+margin)}" fill="#ffffff"/>\n')
    stream.write(f'<g font-family="Microsoft YaHei,Segoe UI,sans-serif" font-size="{n(font)}" fill="#16354c">')
    lines = [f"单层核对：{pair.label}", f"基准：{result.baseline.name} → 目标：{result.target.name}",
             f"本层结果 {len(ds)} 项；红=旧/删除，绿=新/新增，紫=待确认；D 编号对应 Excel。",
             "警告：负片真实铜面未重建，本图不是实际铜面认证。" if negative else "导入二维子集；文字字形/圆弧为近似；未发现变化不代表完整 BRD 一致。"]
    for j, text in enumerate(lines):
        stream.write(f'<text x="{n(a)}" y="{n(-d-header+font*(1.5+j*1.6))}">{xml(text)}</text>')
    stream.write('</g>\n<g id="design-objects">\n')
    for count, (side, index, obj) in enumerate(objects):
        if count % 200 == 0:
            if check():
                raise ImportCancelled("已取消矢量图导出")
            publish(f"SVG：{pair.label} · 对象 {count}/{len(objects)}")
        state = (result.before_status if side == "baseline" else result.after_status).get(index, "unsupported" if negative else "unchanged")
        if side == "target" and state == "unchanged" and pair.baseline is not None:
            continue
        color = COLORS["deleted" if side == "baseline" else "added"] if state == "modified" else COLORS.get(state, COLORS["unchanged"])
        opacity = .20 if obj.kind == "polygon" else .65 if state == "unchanged" else .85
        stream.write(object_svg(obj, color, opacity) + "\n")
    stream.write('</g><g id="difference-regions">\n')
    for difference in ds:
        if check():
            raise ImportCancelled("已取消矢量图导出")
        for region in difference.regions:
            color = COLORS[region["status"]]
            path = " ".join(path_ring(r, region["type"] == "polygon") for r in (region["points"], *region.get("holes", [])))
            stream.write(f'<path d="{path}" fill="{color if region["type"] == "polygon" else "none"}" fill-rule="evenodd" fill-opacity=".45" stroke="{color}" stroke-width=".04"/>\n')
    stream.write('</g><g id="difference-callouts">\n')
    unlocated = []
    for j, difference in enumerate(ds):
        if check():
            raise ImportCancelled("已取消矢量标注")
        marker = nums[difference.id]
        local = [entity_bounds(board.objects[i]) for side, board, ids, lid in (
            ("baseline", result.baseline, difference.before_indices, pair.baseline), ("target", result.target, difference.after_indices, pair.target))
                 for i in ids if lid is not None and board.objects[i].layer == lid]
        if not local and difference.bounds:
            local = [difference.bounds]
        f = finding(vars(difference))
        tooltip = f"{marker} {f['status_label']} {f['kind_label']} {f['label']}\n{f['change_summary']}\n前：{f['before_display']}\n后：{f['after_display']}\n{f['note']}"
        if not local:
            unlocated.append((marker, marker + " " + f["status_label"] + " " + f["label"], tooltip))
            continue
        x0, y0, x1, y1 = min(v[0] for v in local), min(v[1] for v in local), max(v[2] for v in local), max(v[3] for v in local)
        cx, cy = (x0 + x1) / 2, -(y0 + y1) / 2
        # Deterministic staggered labels; titles retain full detail for dense arrays.
        tx, ty = cx + font * (1 + j % 3), cy - font * (1.4 + j % 4)
        color = COLORS.get(difference.status, "#bb7300")
        stream.write(f'<g id="{marker}"><title>{xml(tooltip)}</title><rect x="{n(x0-font*.3)}" y="{n(-y1-font*.3)}" width="{n(max(x1-x0, font*.3)+font*.6)}" height="{n(max(y1-y0,font*.3)+font*.6)}" fill="none" stroke="{color}" stroke-width="{n(font*.12)}" stroke-dasharray="{n(font*.3)} {n(font*.15)}"/>')
        stream.write(f'<path d="M{n(cx)},{n(cy)} L{n(tx)},{n(ty)}" stroke="{color}" stroke-width="{n(font*.08)}" fill="none"/>')
        stream.write(f'<text x="{n(tx)}" y="{n(ty)}" font-size="{n(font)}" font-family="Segoe UI,sans-serif" fill="{color}" stroke="white" stroke-width="{n(font*.18)}" paint-order="stroke">{marker}</text></g>\n')
    for j, (marker, text, tooltip) in enumerate(unlocated):
        stream.write(f'<g id="{marker}"><title>{xml(tooltip)}</title><text x="{n(a)}" y="{n(-d+font*(j+1))}" font-size="{n(font)}" fill="#9b5700">{xml(text)}</text></g>')
    stream.write('</g></svg>')
