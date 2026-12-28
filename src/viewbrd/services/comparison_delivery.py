"""Atomic Excel / per-layer SVG ZIP delivery; no JSON sidecars or design writes."""

from contextlib import contextmanager
from html import escape
import os
from pathlib import Path
import re
import tempfile
import zipfile

from ..comparison.layers import layer_pairs, difference_on_layer, difference_numbers
from ..domain.errors import BoardError, ImportCancelled
from .comparison_excel import write_workbook
from .comparison_svg import write_layer_svg


def protect_sources(report, filename):
    path = Path(filename).resolve()
    for source in report.get("sources", {}).values():
        original = source.get("path")
        if original:
            original_path = Path(original).resolve()
            same_file = path == original_path
            if not same_file and path.exists() and original_path.exists():
                same_file = os.path.samefile(path, original_path)
            if same_file:
                raise BoardError("核对输出不能覆盖任何一个原始输入文件")
    return path


@contextmanager
def atomic_target(path):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix=path.suffix, delete=False) as stream:
            temporary = Path(stream.name)
        yield temporary
        os.replace(temporary, path)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()


def svg_filename(index, pair):
    label = re.sub(r'[^\w.\-]+', '_', pair.target or pair.baseline, flags=re.UNICODE).strip(". ")[:90] or "layer"
    return f"layers/L{index+1:03d}_{label}.svg"


def export_delivery(result, filename, *, layer_key=None, cancelled=None, progress=None):
    check = cancelled or (lambda: False)
    publish = progress or (lambda message: None)
    if check():
        raise ImportCancelled("已取消导出")
    if Path(filename).suffix.lower() not in (".xlsx", ".svg", ".zip"):
        raise BoardError("请选择 Excel (.xlsx)、当前单层 SVG (.svg) 或逐层核对包 (.zip)，不输出 JSON 差异报告")
    report = result.report()
    path = protect_sources(report, filename)
    pairs = layer_pairs(result)
    if path.suffix.lower() == ".xlsx":
        with atomic_target(path) as temporary:
            write_workbook(report, temporary, result=result, cancelled=check, progress=publish)
            if check():
                raise ImportCancelled("已取消 Excel 导出")
    elif path.suffix.lower() == ".svg":
        pair = next((p for p in pairs if p.key == layer_key), None)
        if pair is None:
            raise BoardError("SVG 必须选择一个明确的图层，不能把所有图层混合导出")
        with atomic_target(path) as temporary:
            with temporary.open("w", encoding="utf-8", newline="\n") as stream:
                write_layer_svg(result, pair, stream, cancelled=check, progress=publish)
            if check():
                raise ImportCancelled("已取消单层矢量导出")
    elif path.suffix.lower() == ".zip":
        links = {pair.key: svg_filename(i, pair) for i, pair in enumerate(pairs)}
        with atomic_target(path) as temporary:
            # TemporaryDirectory removes only this export's private files.
            with tempfile.TemporaryDirectory(prefix="brd-review-", dir=path.parent) as folder:
                workbook = Path(folder) / "核对报告.xlsx"
                write_workbook(report, workbook, result=result, svg_links=links, cancelled=check, progress=publish)
                with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
                    archive.write(workbook, "核对报告.xlsx")
                    index_rows = []
                    numbers = difference_numbers(result)
                    for i, pair in enumerate(pairs):
                        if check():
                            raise ImportCancelled("已取消逐层矢量导出")
                        publish(f"逐层SVG：{i+1}/{len(pairs)} · {pair.label}")
                        # Stream XML directly into ZIP, don't retain full-board
                        # vector XML in memory or leak individual design files.
                        import io

                        with archive.open(links[pair.key], "w", force_zip64=True) as binary:
                            with io.TextIOWrapper(binary, encoding="utf-8", newline="\n") as stream:
                                write_layer_svg(result, pair, stream, cancelled=check, progress=publish)
                        ds = [d for d in result.differences if difference_on_layer(d, pair)]
                        index_rows.append(f'<tr><td>{escape(pair.label)}</td><td><a href="{escape(links[pair.key], quote=True)}">打开单层SVG</a></td><td>{len(ds)}</td><td>{escape(", ".join(numbers[d.id] for d in ds))}</td></tr>')
                    archive.writestr("图层索引.html", "<!doctype html><html lang='zh-CN'><meta charset='utf-8'><title>BRD 单层对比索引</title><style>body{font:14px Microsoft YaHei,sans-serif;margin:24px}td,th{border:1px solid #ccc;padding:8px}table{border-collapse:collapse}</style><h1>BRD 单层对比索引</h1><p>先完整解压，再打开核对报告.xlsx 或单层 SVG；Excel 与图中 D 编号相同。非完整制造认证；负片层无法给出真实铜面结论。</p><table><tr><th>图层</th><th>图形</th><th>条数</th><th>标注编号</th></tr>" + "".join(index_rows) + "</table></html>")
                    archive.writestr("使用说明.txt", "BRD 版本核对交付包\n1. 整包解压后打开 核对报告.xlsx。\n2. 分层索引 sheet 可跳转到逐层 sheet 和 layers 下的 SVG。\n3. SVG 是真正矢量图，可放大或导入矢量编辑器；灰色背景、红旧绿新、紫色待确认，框注 D 编号与 Excel 相同。\n4. 每个可定位差异都有标注；图层级未知项没有虚构坐标。密集标注可能重叠，悬停显示完整文字，Excel 保留全部位置。\n5. 不修改原始BRD；不是完整数据库/制造签核。Gerber/钻孔输出不自动参与。\n")
                if check():
                    raise ImportCancelled("已取消导出")
    else:
        raise BoardError("请选择 Excel (.xlsx)、当前单层 SVG (.svg) 或逐层核对包 (.zip)")
    publish("导出完成：" + str(path))
    return path
