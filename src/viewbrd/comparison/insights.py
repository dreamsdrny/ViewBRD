"""Human-readable, evidence-based findings shared by UI, JSON, CSV and HTML.

Can explain old reports without reparsing BRD. Unavailable source inventories
stay unavailable; drawing notes are not assumed to be fabrication geometry.
"""

from collections import Counter
import math
import re

STATUS = {"added": "新增", "deleted": "删除", "modified": "修改", "unresolved": "待确认", "unsupported": "不可判定", "region": "几何区域"}
KINDS = {"component": "元件", "pad": "物理焊盘/开窗", "via": "物理过孔", "track": "走线", "polygon": "铜区/形状", "outline": "板框", "silk": "丝印/图形", "text": "文字", "layer": "图层", "copper": "占用铜面"}
FIELDS = {"position": "位置", "rotation": "旋转", "layer": "图层", "net": "网络", "package": "封装", "side": "正反面",
          "drill": "孔径", "width": "宽度/线宽", "height": "高度", "text": "文字内容", "geometry": "轮廓",
          "padstack": "焊盘栈", "plated": "金属化", "start_layer": "起始层", "end_layer": "终止层", "via_type": "孔类型",
          "justify": "对齐方式", "mirrored": "镜像", "owner_placement": "随所属元件变化", "occupied_geometry": "几何占用区域"}


def number(value):
    return f"{value:.6f}".rstrip("0").rstrip(".") if isinstance(value, (float, int)) else str(value)


def inventory(board):
    from .normalize import physical_records

    physical = Counter(r.kind for r in physical_records(board))
    layers = []
    counts = Counter((o.layer, o.kind) for o in board.objects)
    for layer in board.layers:
        by_kind = {kind: count for (lid, kind), count in counts.items() if lid == layer.id}
        layers.append({"id": layer.id, "name": layer.name, "kind": layer.kind, "role": layer.role,
                       "objects": sum(by_kind.values()), "by_kind": by_kind})
    return {"model_objects": len(board.objects), "model_by_kind": dict(Counter(o.kind for o in board.objects)),
            "physical_by_kind": dict(physical), "represented_networks": len(board.nets),
            "copper_layers": sum(l.kind == "copper" for l in board.layers), "layers": layers,
            "board_bounds_mm": board.bounds(), "slot_blocked_instances": sum(bool(o.properties.get("measurement_blocked")) for o in board.objects),
            "network_scope": "仅已导入对象上的网络名称，不是完整逻辑网络表"}


def layers_of(d):
    values = []
    for side in ("before", "after"):
        data = d.get(side, {})
        values.extend(data.get("layers", []))
        if data.get("layer"):
            values.append(data["layer"])
    if not values and d.get("kind") == "layer":
        values.append(d.get("label", ""))
    return list(dict.fromkeys(values))


def display_value(data, kind):
    if not data:
        return "—"
    if kind == "text":
        return data.get("text", "") or "（空文字）"
    if kind == "layer":
        return str(data)
    instances = data.get("instances", [])
    first = instances[0] if instances else {}
    values = []
    if kind in ("component", "pad", "via"):
        values.append(f"X={number(data.get('x_mm', first.get('x_mm', 0)))} Y={number(data.get('y_mm', first.get('y_mm', 0)))} mm")
        if kind != "via":
            values.append(f"θ={number(data.get('rotation_deg', 0))}°")
    if data.get("package"):
        values.append("封装=" + data["package"])
    nets = [n for n in data.get("nets", []) if n]
    if nets:
        values.append("网络=" + "/".join(nets))
    if kind in ("pad", "via", "track") and first:
        values.append(f"宽={number(first.get('width_mm', 0))} mm")
        if kind in ("pad", "via"):
            values.append(f"孔径={number(first.get('drill_mm', 0))} mm")
    points = first.get("points_mm", [])
    if points:
        values.append(f"轮廓 {len(points)} 点 / 孔洞 {len(first.get('holes_mm', []))} 个")
        if kind in ("track", "silk", "outline"):
            values.append(f"路径长={number(sum(math.dist(p, q) for p, q in zip(points, points[1:])))} mm")
    if kind == "copper":
        return " / ".join(data.get("layers", [data.get("layer", "")]))
    return "；".join(values) or " / ".join(data.get("layers", [])) or str(data)


def field_values(d):
    """One plain-language row per changed field, including per-layer attributes."""
    a, b, kind = d.get("before", {}), d.get("after", {}), d.get("kind", "")
    rows = []
    top_keys = {"layer": "layers", "net": "nets", "rotation": "rotation_deg", "package": "package", "text": "text"}
    for field in d.get("fields", []):
        if field == "position":
            rows.append({"field": "位置 (mm)", "before": f"{number(a.get('x_mm', 0))}, {number(a.get('y_mm', 0))}",
                         "after": f"{number(b.get('x_mm', 0))}, {number(b.get('y_mm', 0))}"})
        elif field in top_keys:
            key = top_keys[field]
            rows.append({"field": FIELDS[field], "before": a.get(key, "—"), "after": b.get(key, "—")})
        elif field in ("geometry", "occupied_geometry", "owner_placement"):
            rows.append({"field": FIELDS[field], "before": display_value(a, kind), "after": display_value(b, kind)})
        else:
            def values(snapshot):
                output = []
                for instance in snapshot.get("instances", []):
                    value = instance.get(field + "_mm") if field in ("width", "height", "drill") else instance.get("properties", {}).get(field)
                    if value is not None:
                        output.append({"layer": instance.get("layer", ""), "value": value})
                return output or "未提供"
            rows.append({"field": FIELDS.get(field, field), "before": values(a), "after": values(b)})
    return rows


def finding(d):
    kind, status = d.get("kind", ""), d.get("status", "")
    a, b = d.get("before", {}), d.get("after", {})
    layers = layers_of(d)
    manufacturing = any("FAB_NOT" in l.upper() or "MANUFACTURING" in l.upper() for l in layers)
    category = "制造说明/工艺资料" if manufacturing and kind == "text" else "文字/图纸资料" if kind == "text" else "布局/电气对象" if kind in ("component", "pad", "via", "track", "copper") else "图形/图层"
    priority = "需复核" if status in ("unresolved", "unsupported") else "重点" if manufacturing else "普通"
    before, after = display_value(a, kind), display_value(b, kind)
    summary = f"{STATUS.get(status, status)}{KINDS.get(kind, kind)}：" + "/".join(FIELDS.get(f, f) for f in d.get("fields", []))
    if kind == "text":
        summary = f"文字：{before} → {after}" if status == "modified" else f"{STATUS.get(status, status)}文字：{after if b else before}"
    finish_note = ""
    old, new = a.get("text", ""), b.get("text", "")
    if kind == "text" and status == "modified" and re.search(r"\bENIG\b", old, re.I) and re.search(r"\bIMSN\b", new, re.I):
        priority = "重点"
        finish_note = "表面处理要求由 ENIG（化学镍浸金）改为 IMSN（浸锡）。这是制造说明变化，需核对工艺文件；不代表铜面几何变化。"
        summary = "制造说明：表面处理 ENIG → IMSN（镍金 → 浸锡）"
    if status == "unresolved":
        summary = "匹配不唯一，尚不能确认是否发生设计变化；不是已确认修改。"
    if status == "unsupported":
        summary = d.get("note", "该范围无法判定")
    bounds = d.get("bounds")
    if kind == "text" and (a or b):
        data = b or a
        location = f"X={number(data.get('x_mm', 0))}, Y={number(data.get('y_mm', 0))} mm"
    elif bounds:
        location = f"X={number(bounds[0])}…{number(bounds[2])}, Y={number(bounds[1])}…{number(bounds[3])} mm"
    else:
        location = "无几何定位/范围项"
    return {"id": d.get("id", ""), "status": status, "status_label": STATUS.get(status, status), "kind": kind,
            "kind_label": KINDS.get(kind, kind), "label": d.get("label", ""), "parent_id": d.get("parent_id", ""),
            "priority": priority, "category": category, "layers": layers, "location": location,
            "before_display": before, "after_display": after, "change_summary": summary, "engineering_note": finish_note,
            "changed_values": field_values(d), "note": d.get("note", "")}


def enrich_report(report):
    """Returns a shallow copy; never changes a user's existing JSON report."""
    report = dict(report)
    ds = report.get("differences", [])
    findings = [finding(d) for d in ds]
    confirmed = [f for f in findings if f["status"] in ("modified", "added", "deleted") and not f["parent_id"]]
    pending = sum(f["status"] == "unresolved" for f in findings)
    unsupported = sum(f["status"] == "unsupported" for f in findings)
    quality = report.get("import_quality", {})
    negative_layers = set()
    for side in ("baseline", "target"):
        negative_layers.update(quality.get(side, {}).get("negative_layers", []))
    kind_rows = []
    for kind in dict.fromkeys(["component", "pad", "via", "track", "polygon", "outline", "silk", "text", "layer", "copper"] + [d.get("kind", "") for d in ds]):
        entries = [d for d in ds if d.get("kind") == kind]
        counts = Counter(d.get("status") for d in entries)
        kind_rows.append({"kind": kind, "label": KINDS.get(kind, kind), "counts": dict(counts),
                          "conclusion": "有已确认变化" if any(counts[s] for s in ("modified", "added", "deleted")) else
                          "存在负片层，真实占用铜面不可完整判定" if kind == "copper" and negative_layers else
                          "本次未启用占用区域差分" if kind == "copper" and not report.get("options", {}).get("region_diff", False) else
                          "存在待确认/不可判定项" if counts["unresolved"] or counts["unsupported"] else
                          "有占用区域变化" if counts["region"] else "已导入对象中未检出超过容差的变化；不代表完整数据库一致"})
    inventories = report.get("inventory", {})
    layer_rows = []
    mapping = report.get("layer_mapping", {})
    ia = {l["id"]: l for l in inventories.get("baseline", {}).get("layers", [])}
    ib = {l["id"]: l for l in inventories.get("target", {}).get("layers", [])}
    from types import SimpleNamespace
    from .layers import LayerPair, difference_on_layer

    mapped_targets = set(mapping.values())
    baseline_ids = list(dict.fromkeys(list(ia) + list(mapping) + [l for d in ds for l in d.get("before", {}).get("layers", [])]))
    for lid in baseline_ids:
        target_lid = mapping.get(lid)
        pair = LayerPair(lid, target_lid, kind=ia.get(lid, {}).get("kind", ""))
        associated = [d for d in ds if difference_on_layer(SimpleNamespace(**d), pair)]
        if not associated and lid not in ia:
            continue
        layer_rows.append({"baseline_layer": lid, "target_layer": target_lid,
                           "baseline_objects": ia.get(lid, {}).get("objects"), "target_objects": ib.get(target_lid, {}).get("objects"),
                            "counts": dict(Counter(d.get("status") for d in associated))})
    target_only = [lid for lid in ib if lid not in mapped_targets]
    for lid in dict.fromkeys(target_only + [l for d in ds for l in d.get("after", {}).get("layers", []) if l not in mapped_targets and l not in ia]):
        pair = LayerPair(None, lid, kind=ib.get(lid, {}).get("kind", ""))
        associated = [d for d in ds if difference_on_layer(SimpleNamespace(**d), pair)]
        layer_rows.append({"baseline_layer": "—", "target_layer": lid, "baseline_objects": None,
                           "target_objects": ib.get(lid, {}).get("objects"), "counts": dict(Counter(d.get("status") for d in associated))})
    sources = report.get("sources", {})
    ah, bh = sources.get("baseline", {}).get("sha256"), sources.get("target", {}).get("sha256")
    identity = "文件字节不同" if ah and bh and ah != bh else "文件字节相同" if ah and bh else "报告未提供可比较的源哈希"
    highlights = [f["change_summary"] for f in sorted(confirmed, key=lambda f: f["priority"] != "重点")[:12]]
    scope = ["本报告比较两份 BRD 的导入设计子集；同目录 Gerber/钻孔/IPC 文件没有被自动读取或参与核对。",
             "几何区域差分不包含文字字形。因此铜面增删为零，并不表示制造说明、标注或文字内容相同。",
             "负片层、未显示槽孔、未导入属性和复杂几何的限制必须单独复核。"]
    if not inventories:
        scope.append("这是已有报告的可读化；原报告没有保存对象清单统计，不能凭差异条数反推整板对象数量。")
    headline = f"已确认 {len(confirmed)} 项对象/属性变化；待确认 {pending} 项；不可判定 {unsupported} 项。"
    if not confirmed:
        headline = f"已比较范围未检出已确认对象变化；待确认 {pending} 项；不可判定 {unsupported} 项。"
    report.update({"readable_report_version": 1, "findings": findings,
                   "overview": {"headline": headline, "file_identity": identity, "confirmed_top_level": len(confirmed),
                                "unresolved_entries": pending, "unsupported_entries": unsupported,
                                "region_entries": sum(d.get("status") == "region" for d in ds), "highlights": highlights, "scope_notes": scope},
                   "by_kind": kind_rows, "by_layer": layer_rows})
    return report


def overview_text(report):
    report = report if "overview" in report else enrich_report(report)
    overview = report["overview"]
    lines = ["版本核对结论", f"基准：{report.get('baseline', '未提供')}", f"目标：{report.get('target', '未提供')}",
             overview["file_identity"], overview["headline"], "", "重点与已确认变化："]
    lines.extend("• " + text for text in overview["highlights"])
    if not overview["highlights"]:
        lines.append("没有已确认变化；请检查下面的范围与待确认项目。")
    lines.extend(["", "按对象类型："])
    lines.extend(f"• {row['label']}：{row['conclusion']}" for row in report["by_kind"])
    inventories = report.get("inventory", {})
    if inventories:
        a, b = inventories.get("baseline", {}), inventories.get("target", {})
        lines.extend(["", "导入对象统计（基准 → 目标）：",
                      f"模型实例：{a.get('model_objects', '未知')} → {b.get('model_objects', '未知')}",
                      f"铜层数：{a.get('copper_layers', '未知')} → {b.get('copper_layers', '未知')}"])
        for kind in ("component", "pad", "via", "track", "polygon", "outline", "silk", "text"):
            lines.append(f"• {KINDS[kind]}：{a.get('physical_by_kind', {}).get(kind, 0)} → {b.get('physical_by_kind', {}).get(kind, 0)}")
        lines.append("数量相同不代表内容相同；逐层对象与物理对象不是一对一。")
    changed_layers = [r for r in report["by_layer"] if r["counts"]]
    if changed_layers:
        lines.extend(["", "有结果的图层："])
        lines.extend("• " + r["baseline_layer"] + "：" + " / ".join(STATUS.get(s, s) + " " + str(n) for s, n in r["counts"].items()) for r in changed_layers)
    lines.extend(["", "比较范围：", *["• " + note for note in overview["scope_notes"]], "", "导入及精度限制："])
    lines.extend("• " + note for note in report.get("limitations", []))
    return "\n".join(lines)


def readable_detail(d):
    f = finding(d)
    lines = [f"{f['priority']} · {f['status_label']} · {f['kind_label']} · {f['label']}", f["change_summary"],
             "图层：" + " / ".join(f["layers"]), "位置：" + f["location"], "", "修改前：", f["before_display"], "", "修改后：", f["after_display"]]
    if f["engineering_note"]:
        lines.extend(["", f["engineering_note"]])
    for row in f["changed_values"]:
        lines.extend(["", row["field"] + "：", "  前：" + str(row["before"]), "  后：" + str(row["after"])])
    if f["note"]:
        lines.extend(["", "说明：" + f["note"]])
    lines.append("\n逐项位置和前后值见 Excel；轮廓及 D 编号见对应单层 SVG。此处不是完整制造数据库一致性认证。")
    return "\n".join(lines)
