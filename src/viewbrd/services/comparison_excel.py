"""Reviewable Excel workbooks with per-layer sheets and cross-format location IDs."""

from collections import Counter
from datetime import datetime, timezone
import math
import re

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.chart import ScatterChart, Series, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from ..comparison.insights import enrich_report
from ..comparison.layers import difference_numbers, difference_on_layer, layer_pairs, LayerPair
from ..domain.errors import BoardError, ImportCancelled

INVALID = re.compile(r"[^\x09\x0A\x0D\x20-\uD7FF\uE000-\uFFFD\U00010000-\U0010FFFF]")
STATUS_FILL = {"added": "E0F4E8", "deleted": "FDE5E8", "modified": "FFF1D1", "unresolved": "EEE5FA", "unsupported": "FBE7CF", "region": "E0F0FA"}
MAX_ROWS = 1_048_576


def text(value):
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return " / ".join(text(v) for v in value)
    if isinstance(value, dict):
        return "；".join(f"{k}: {text(v)}" for k, v in value.items())
    return INVALID.sub("�", str(value))


def unique_sheet_name(value, used):
    base = re.sub(r"[\\/*?:\[\]]", "_", str(value)).strip("'") or "图层"
    name, index = base[:31], 1
    while name.casefold() in used:
        suffix = f"_{index}"
        name = base[:31-len(suffix)] + suffix
        index += 1
    used.add(name.casefold())
    return name


def report_pairs(report):
    a = {l["id"]: l for l in report.get("inventory", {}).get("baseline", {}).get("layers", [])}
    b = {l["id"]: l for l in report.get("inventory", {}).get("target", {}).get("layers", [])}
    mapping = report.get("layer_mapping", {})
    for d in report.get("differences", []):
        for side, layers in (("before", a), ("after", b)):
            for lid in d.get(side, {}).get("layers", []):
                layers.setdefault(lid, {"id": lid, "name": lid})
    for x, y in mapping.items():
        a.setdefault(x, {"id": x, "name": x})
        b.setdefault(y, {"id": y, "name": y})
    pairs = [LayerPair(lid, mapping.get(lid), v.get("name", lid), b.get(mapping.get(lid), {}).get("name", ""), v.get("kind", "")) for lid, v in a.items()]
    pairs.extend(LayerPair(None, lid, "", v.get("name", lid), v.get("kind", "")) for lid, v in b.items() if lid not in mapping.values())
    return pairs


def write_workbook(report, filename, *, result=None, svg_links=None, cancelled=None, progress=None):
    """The caller supplies an atomic temporary filename. No macros or formulas.

    Potential Excel formulas from design strings are forced to text. Long cell
    values are preserved in a chunked appendix instead of silently truncated.
    """
    report = enrich_report(report)
    check = cancelled or (lambda: False)
    publish = progress or (lambda message: None)
    pairs = layer_pairs(result) if result is not None else report_pairs(report)
    numbers = difference_numbers(result) if result is not None else {d["id"]: f"D{i+1:05d}" for i, d in enumerate(report["differences"])}
    wb = Workbook(write_only=True)
    wb.properties.title = "BRD 版本核对 / 工程复核报告"
    wb.properties.subject = "导入二维设计子集；非制造认证"
    wb.properties.creator = "Qiao_Layout"
    wb.properties.created = datetime.now(timezone.utc).replace(tzinfo=None)
    used, counts, long_values, sheet_pages = set(), {}, [], {}

    def checkpoint():
        if check():
            raise ImportCancelled("已取消 Excel 导出")

    def create(name, headers, title=None):
        sheet = wb.create_sheet(unique_sheet_name(name, used))
        sheet.freeze_panes = "A5"
        sheet.sheet_view.showGridLines = False
        sheet.sheet_properties.pageSetUpPr.fitToPage = True
        sheet.page_setup.orientation = "landscape"
        sheet.page_setup.paperSize = "8"  # OOXML A3, also works with write-only worksheets
        sheet.page_setup.fitToWidth, sheet.page_setup.fitToHeight = 1, 0
        sheet.print_title_rows = "1:4"
        sheet.oddHeader.center.text = "BRD 版本核对 · 导入子集"
        sheet.oddFooter.center.text = "第 &P 页 / 共 &N 页；非制造认证"
        # Write-only mode emits <cols> at the first append. Set widths first.
        for i, h in enumerate(headers, 1):
            sheet.column_dimensions[get_column_letter(i)].width = 48 if any(v in h for v in ("修改前", "修改后", "说明", "内容", "路径", "结论")) else 24 if any(v in h for v in ("图层", "字段", "对象", "SHA")) else 17
        sheet.append([cell(sheet, title or name, header=True)])
        sheet.append([cell(sheet, "所有坐标 mm；D 编号与 SVG 一致；待确认/不可判定不等于已确认修改。")])
        sheet.append([])
        sheet.append([cell(sheet, h, header=True) for h in headers])
        counts[sheet.title] = 4
        sheet_pages[sheet.title] = headers
        return sheet

    def cell(sheet, value, header=False, status="", link=None):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if not math.isfinite(value):
                raise BoardError("Excel 数值存在 NaN 或无穷大，拒绝将其作为空白或有效坐标导出")
            c = WriteOnlyCell(sheet, value)
            c.number_format = "0.000000" if isinstance(value, float) else "0"
        else:
            value = text(value)
            if len(value) > 30000:
                ref = f"T{len(long_values)+1:06d}"
                long_values.append((ref, value))
                value = value[:1000] + f"\n[完整内容见长文本 sheet：{ref}]"
            c = WriteOnlyCell(sheet, value)
            c.data_type = "s"
        c.font = Font(name="Microsoft YaHei", size=10, color="FFFFFF" if header else "18364A")
        c.alignment = Alignment(vertical="top", wrap_text=True)
        if header:
            c.fill = PatternFill("solid", fgColor="193F5B")
            c.font = Font(name="Microsoft YaHei", size=10, color="FFFFFF", bold=True)
        elif status in STATUS_FILL:
            c.fill = PatternFill("solid", fgColor=STATUS_FILL[status])
        if link:
            c.hyperlink = link
            c.font = Font(name="Microsoft YaHei", size=10, color="1565A0", underline="single")
        return c

    def append(sheet, values, status="", links=None):
        checkpoint()
        if counts[sheet.title] >= MAX_ROWS:
            raise BoardError("Excel 单 sheet 行数超过限制，请按图层分别导出")
        row_number = counts[sheet.title] + 1
        sheet.append([cell(sheet, value, status=status, link=(links or {}).get(i)) for i, value in enumerate(values)])
        counts[sheet.title] = row_number
        return row_number

    try:
        overview = create("核对总览", ["项目", "值 / 结论"])
        for key, value in (("软件版本", report.get("software_version", "未知")), ("算法版本", report.get("algorithm_version")),
                           ("基准文件", report.get("baseline")), ("目标文件", report.get("target")), ("文件身份", report["overview"]["file_identity"]),
                           ("核对结论", report["overview"]["headline"]), ("认证状态", "未认证；只是二维导入设计子集核对，不是制造签核"),
                           ("时间 UTC", datetime.now(timezone.utc).isoformat()), ("报告使用", "先看差异总表，再看分层索引；每个图层都有独立 sheet。SVG 中相同 D 编号可对应定位。")):
            append(overview, [key, value])
        for highlight in report["overview"]["highlights"]:
            append(overview, ["重点变化", highlight], "modified")
        for side, role in (("baseline", "基准"), ("target", "目标")):
            for key, value in report.get("sources", {}).get(side, {}).items():
                append(overview, [role + " / " + key, value])
        options = create("参数与范围", ["参数 / 限制", "值 / 说明"])
        for key, value in report.get("options", {}).items():
            append(options, [key, value])
        for note in report["overview"]["scope_notes"] + report.get("limitations", []):
            append(options, ["范围 / 限制", note])
        for key, value in report.get("ignored_within_tolerance", {}).items():
            append(options, ["容差内 / " + key, value])
        stats = create("对象与图层统计", ["类型", "基准物理对象数", "目标物理对象数", "新增", "删除", "修改", "待确认", "不可判定", "结论"])
        ia, ib = report.get("inventory", {}).get("baseline", {}), report.get("inventory", {}).get("target", {})
        for r in report["by_kind"]:
            append(stats, [r["label"], ia.get("physical_by_kind", {}).get(r["kind"], "未记录"), ib.get("physical_by_kind", {}).get(r["kind"], "未记录"),
                           *[r["counts"].get(s, 0) for s in ("added", "deleted", "modified", "unresolved", "unsupported")], r["conclusion"]])
        headers = ["标注编号", "状态", "重要性", "类型", "位号/对象", "基准图层", "目标图层", "X位置(mm)", "Y位置(mm)",
                   "X最小(mm)", "Y最小(mm)", "X最大(mm)", "Y最大(mm)", "修改字段", "修改前", "修改后", "差异说明", "工程说明", "来源ID", "父标注", "核对人", "复核意见", "矢量定位"]
        total = create("差异总表", headers)
        details = create("字段前后明细", ["标注编号", "字段", "修改前", "修改后", "状态"])
        indices = create("分层索引", ["基准图层", "目标图层", "类型", "结果数", "新增", "删除", "修改", "待确认", "不可判定", "图层sheet", "SVG矢量图", "范围说明"])
        pending = create("待确认与不可判定", headers)
        sheet_by_pair = {}
        for i, pair in enumerate(pairs):
            publish(f"Excel：创建图层 {i+1}/{len(pairs)} · {pair.label}")
            sheet_by_pair[pair.key] = create(f"L{i+1:03d}_{pair.target or pair.baseline}", headers, pair.label)
        from types import SimpleNamespace
        diffs = report["differences"]
        findings = report["findings"]
        layer_members = {p.key: [] for p in pairs}
        for i, (d, f) in enumerate(zip(diffs, findings)):
            if i % 100 == 0:
                publish(f"Excel：写入差异 {i}/{len(diffs)}")
            number_id = numbers[d["id"]]
            bounds = d.get("bounds")
            snapshot = d.get("after") or d.get("before") or {}
            x, y = snapshot.get("x_mm"), snapshot.get("y_mm")
            if d.get("kind") not in ("component", "pad", "via", "text") or x is None:
                x, y = ((bounds[0] + bounds[2]) / 2, (bounds[1] + bounds[3]) / 2) if bounds else (None, None)
            values = [number_id, f["status_label"], f["priority"], f["kind_label"], f["label"],
                      d.get("before", {}).get("layers", [d.get("before", {}).get("layer", "")]),
                      d.get("after", {}).get("layers", [d.get("after", {}).get("layer", "")]), x, y,
                      *(bounds if bounds else (None,) * 4), [r["field"] for r in f["changed_values"]], f["before_display"], f["after_display"],
                      f["change_summary"], f["engineering_note"] or f["note"], d["id"], numbers.get(d.get("parent_id"), ""), "", "", "见分层索引"]
            obj = SimpleNamespace(**d)
            matched_pairs = [pair for pair in pairs if difference_on_layer(obj, pair)]
            first_svg = next(((svg_links or {}).get(pair.key) for pair in matched_pairs if (svg_links or {}).get(pair.key)), None)
            total_values = [*values[:-1], "打开 SVG 标注 " + number_id if first_svg else "见分层索引"]
            row = append(total, total_values, d.get("status", ""), {22: first_svg + "#" + number_id} if first_svg else None)
            if d.get("status") in ("unresolved", "unsupported"):
                append(pending, values, d["status"])
            for field in f["changed_values"]:
                append(details, [number_id, field["field"], field["before"], field["after"], f["status_label"]], d.get("status", ""))
            for pair in matched_pairs:
                sheet = sheet_by_pair[pair.key]
                svg = (svg_links or {}).get(pair.key)
                local_values = [*values[:-1], "打开单层 SVG " + number_id if svg else "请配合逐层SVG包"]
                append(sheet, local_values, d.get("status", ""), {0: f"#'差异总表'!A{row}", **({22: svg + "#" + number_id} if svg else {})})
                layer_members[pair.key].append((d, x, y))
        if not diffs:
            append(total, ["—", "已比较范围未发现差异", "", "", "", "", "", None, None, None, None, None, None, "", "", "", "不代表原始 BRD 完全一致"])
        for pair in pairs:
            sheet = sheet_by_pair[pair.key]
            members = layer_members[pair.key]
            cs = Counter(d.get("status") for d, x, y in members)
            if not members:
                append(sheet, ["—", "未检出超过容差变化", "", "", "", pair.baseline or "—", pair.target or "—", None, None, None, None, None, None, "", "", "", "仅限已导入及已比较范围"])
            # XY scatter is an additional index, NOT a replacement for the SVG.
            # Limit points in a chart to avoid Excel rendering pathological files.
            located = [(d, x, y) for d, x, y in members if x is not None and y is not None]
            if located and len(located) <= 500:
                chart = ScatterChart()
                chart.title = "差异位置分布（mm；D编号见本sheet）"
                chart.x_axis.title, chart.y_axis.title = "X (mm)", "Y (mm)"
                chart.width, chart.height = 22, 12
                for status, label, color in (("added", "新增", "048451"), ("deleted", "删除", "CF2346"), ("modified", "修改", "C18A00"), ("unresolved", "待确认", "784CB5"), ("region", "区域", "0085A1")):
                    # Chart directly references existing numeric X/Y columns, with
                    # separate contiguous series runs for nonmatching statuses.
                    runs, run = [], []
                    for row_index, (d, x, y) in enumerate(members, 5):
                        if d.get("status") == status and x is not None and y is not None:
                            run.append(row_index)
                        elif run:
                            runs.append(run); run = []
                    if run:
                        runs.append(run)
                    for run in runs:
                        series = Series(Reference(sheet, min_col=9, min_row=run[0], max_row=run[-1]), Reference(sheet, min_col=8, min_row=run[0], max_row=run[-1]), title=label)
                        series.marker.symbol, series.marker.size = "circle", 5
                        series.marker.graphicalProperties.solidFill = color
                        series.marker.graphicalProperties.line.solidFill = color
                        series.graphicalProperties.noFill = True
                        series.graphicalProperties.line.noFill = True
                        chart.series.append(series)
                sheet.add_chart(chart, "Y5")
            svg = (svg_links or {}).get(pair.key)
            append(indices, [pair.baseline or "—", pair.target or "未映射", pair.kind, len(members), *[cs[s] for s in ("added", "deleted", "modified", "unresolved", "unsupported")],
                             sheet.title, svg or "单独导出SVG或整套报告包", "未知/负片项不是一致；无XY项见范围说明"],
                   links={9: "#'" + sheet.title.replace("'", "''") + "'!A1", **({10: svg} if svg else {})})
        if long_values:
            appendix = create("长文本", ["文本引用", "分段", "内容（按顺序连接）"])
            for ref, value in long_values:
                for part in range(0, len(value), 29000):
                    append(appendix, [ref, part // 29000 + 1, value[part:part+29000]])
        for sheet in wb.worksheets:
            sheet.auto_filter.ref = f"A4:{get_column_letter(len(sheet_pages[sheet.title]))}{max(counts[sheet.title], 4)}"
        checkpoint()
        publish("Excel：压缩并写入工作簿…")
        wb.save(filename)
        checkpoint()
    finally:
        # Close write-only XML streams even on cancellation; delete their own
        # temporary XML spools rather than leaking design data to user temp.
        for sheet in wb.worksheets:
            writer = getattr(sheet, "_writer", None)
            if not getattr(sheet, "closed", True):
                sheet.close()
            if writer is not None:
                try:
                    writer.cleanup()
                except FileNotFoundError:
                    pass
        wb.close()
