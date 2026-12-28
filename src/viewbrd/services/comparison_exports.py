"""Excel/vector delivery plus legacy readable conversion; never JSON output."""

import json
import os
from pathlib import Path
import tempfile

from ..domain.errors import BoardError
from .exports import write_csv
from ..comparison.insights import enrich_report
from .comparison_html import html_report


def export_comparison(result, filename):
    if Path(filename).suffix.lower() == ".json":
        raise BoardError("已停用 JSON 差异报告，请导出 Excel (.xlsx) 或逐层 SVG 核对包 (.zip)")
    if Path(filename).suffix.lower() in (".xlsx", ".svg", ".zip"):
        from .comparison_delivery import export_delivery

        return export_delivery(result, filename)
    export_comparison_report(result.report(), filename)


def export_comparison_report(report, filename):
    """Also supports readable conversion of existing reports without input BRD."""
    if Path(filename).suffix.lower() == ".json":
        raise BoardError("已停用 JSON 差异报告；已有 JSON 仅可作为输入转换为 Excel (.xlsx)")
    if not isinstance(report, dict) or report.get("schema") != "viewbrd-comparison-1" or not isinstance(report.get("differences"), list):
        raise BoardError("不是可识别的 BRD 核对报告")
    report = enrich_report(report)
    path = Path(filename).resolve()
    for source in report.get("sources", {}).values():
        if source.get("path") and path == Path(source["path"]).resolve():
            raise BoardError("报告不能覆盖任何一个输入文件")
    if path.suffix.lower() == ".xlsx":
        from .comparison_excel import write_workbook
        from .comparison_delivery import atomic_target

        with atomic_target(path) as temporary:
            write_workbook(report, temporary)
    elif path.suffix.lower() in (".html", ".htm"):
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(html_report(report))
            os.replace(temporary, path)
        finally:
            if temporary and temporary.exists():
                temporary.unlink()
    elif path.suffix.lower() == ".csv":
        fields = ["重要性", "变化", "对象类型", "对象", "图层", "位置_mm", "变化说明", "修改前", "修改后", "工程说明",
                  "id", "parent_id", "status", "kind", "label", "fields", "before", "after", "bounds_mm", "note", "regions",
                  "baseline_sha256", "target_sha256", "options", "limitations"]
        def rows():
            metadata = {"baseline_sha256": report.get("sources", {}).get("baseline", {}).get("sha256", ""),
                        "target_sha256": report.get("sources", {}).get("target", {}).get("sha256", ""),
                        "options": json.dumps(report.get("options", {}), ensure_ascii=False),
                        "limitations": " | ".join(report.get("limitations", []))}
            # Even zero differences exports provenance and scope, never a context-free empty report.
            for d, f in zip(report["differences"] or [{}], report["findings"] or [{}]):
                yield {**metadata, "重要性": f.get("priority", ""), "变化": f.get("status_label", ""), "对象类型": f.get("kind_label", ""),
                       "对象": f.get("label", ""), "图层": " / ".join(f.get("layers", [])), "位置_mm": f.get("location", ""),
                       "变化说明": f.get("change_summary", report["overview"]["headline"]), "修改前": f.get("before_display", ""), "修改后": f.get("after_display", ""), "工程说明": f.get("engineering_note", ""),
                       "id": d.get("id", "summary"), "parent_id": d.get("parent_id", ""), "status": d.get("status", "no-differences-in-supported-scope"), "kind": d.get("kind", ""),
                       "label": d.get("label", ""), "fields": ", ".join(d.get("fields", [])), "before": json.dumps(d.get("before", {}), ensure_ascii=False),
                       "after": json.dumps(d.get("after", {}), ensure_ascii=False), "bounds_mm": json.dumps(d.get("bounds")), "note": d.get("note", "仅针对已比较范围"),
                       "regions": json.dumps(d.get("regions", []), ensure_ascii=False)}
        write_csv(path, fields, rows())
    else:
        raise BoardError("请选择 .xlsx；旧报告兼容转换还支持 .html 或 .csv，不支持 JSON 输出")
