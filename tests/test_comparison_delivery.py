"""Actual XLSX round trips, SVG annotation and cancellation/source protection."""

from copy import deepcopy
import io
import zipfile
from xml.etree import ElementTree as ET

from openpyxl import load_workbook
import pytest

from viewbrd.comparison import compare_boards
from viewbrd.comparison.layers import layer_pairs, difference_on_layer, difference_numbers
from viewbrd.domain.errors import BoardError, ImportCancelled
from viewbrd.domain.model import Board, Entity, Layer
from viewbrd.services.comparison_delivery import export_delivery
from viewbrd.services.comparison_exports import export_comparison_report
from viewbrd.services.comparison_svg import write_layer_svg


def result():
    a = Board("A.brd", [Layer("top", "TOP", "#ff0000"), Layer("fab", "FAB_NOTES", "#aaaaaa", "technical"),
                        Layer("empty", "EMPTY", "#0000ff")], [
        Entity("c", "component", "top", refdes="R1", x=5, y=5, width=2, height=1),
        Entity("p", "pad", "top", refdes="R1", pin="1", x=5, y=5, width=1, height=1, net="GND"),
        Entity("t", "text", "fab", x=258, y=78, height=1.9, text="FINISH TYPE ENIG"),
        Entity("edge", "outline", "top", points=[(0, 0), (10, 0), (10, 10), (0, 10), (0, 0)], width=.1),
    ])
    b = deepcopy(a)
    b.name = "B.brd"
    b.objects[0].x += 1
    b.objects[1].x += 1
    b.objects[2].text = "FINISH TYPE IMSN"
    return compare_boards(a, b)


def test_xlsx_real_workbook_layer_sheets_review_ids_and_numeric_coordinates(tmp_path):
    r = result()
    out = tmp_path / "review.xlsx"
    export_delivery(r, out)
    wb = load_workbook(out, data_only=False)
    assert {"核对总览", "差异总表", "分层索引", "字段前后明细", "待确认与不可判定", "参数与范围"} <= set(wb.sheetnames)
    assert len([n for n in wb.sheetnames if n.startswith("L")]) == 3
    sheet = wb["差异总表"]
    assert sheet.freeze_panes == "A5" and sheet.auto_filter.ref.startswith("A4:")
    rows = list(sheet.iter_rows(min_row=5, values_only=True))
    assert len(rows) == len(r.differences)
    assert all(row[0].startswith("D") for row in rows)
    note = next(row for row in rows if row[3] == "文字")
    assert note[7] == 258 and note[8] == 78
    assert note[14] == "FINISH TYPE ENIG" and note[15] == "FINISH TYPE IMSN"
    assert sheet.column_dimensions["O"].width == 48
    assert wb["L001_top"]._charts  # editable vector position map in workbook
    assert wb["分层索引"]["J5"].hyperlink.target.startswith("#'")
    assert wb["L001_top"]["A5"].hyperlink.target.startswith("#'差异总表'")
    wb.close()


def test_excel_does_not_interpret_design_text_as_formula_or_lose_long_text(tmp_path):
    r = result()
    text_diff = next(d for d in r.differences if d.kind == "text")
    text_diff.after["text"] = "=HYPERLINK(\"https://invalid\")"
    text_diff.before["text"] = "x" * 40000
    out = tmp_path / "review.xlsx"
    export_delivery(r, out)
    wb = load_workbook(out, data_only=False)
    assert "长文本" in wb.sheetnames
    values = [c for row in wb["差异总表"].iter_rows(min_row=5) for c in row]
    formula_string = next(c for c in values if c.value == text_diff.after["text"])
    assert formula_string.data_type == "s"
    assert not [c for sheet in wb for row in sheet for c in row if c.data_type == "f"]
    long_chunks = [row[2] for row in wb["长文本"].iter_rows(min_row=5, values_only=True) if row[2]]
    assert "x" * 40000 in "".join(long_chunks)
    wb.close()


def test_single_layer_svg_real_vectors_callout_ids_xml_escaping_and_holes(tmp_path):
    r = result()
    pair = next(p for p in layer_pairs(r) if p.baseline == "fab")
    d = next(d for d in r.differences if d.kind == "text")
    d.after["text"] = '<script>"&test"</script>'
    # Actual scene uses its own original text, malicious label still must escape.
    d.label = '<script>"&test"</script>'
    svg = tmp_path / "fab.svg"
    export_delivery(r, svg, layer_key=pair.key)
    doc = ET.parse(svg)
    root = doc.getroot()
    ns = {"s": "http://www.w3.org/2000/svg"}
    assert root.tag.endswith("svg")
    assert not root.findall(".//s:image", ns) and not root.findall(".//s:script", ns)
    ids = {e.get("id") for e in root.iter()}
    assert difference_numbers(r)[d.id] in ids
    assert "ENIG" in svg.read_text(encoding="utf-8") and "IMSN" in svg.read_text(encoding="utf-8")
    assert "&lt;script&gt;" in svg.read_text(encoding="utf-8")
    with pytest.raises(BoardError):
        export_delivery(r, tmp_path / "all.svg")


def test_zip_package_all_layers_excel_links_and_no_json(tmp_path):
    r = result()
    package = tmp_path / "delivery.zip"
    export_delivery(r, package)
    with zipfile.ZipFile(package) as z:
        names = z.namelist()
        assert "核对报告.xlsx" in names and "图层索引.html" in names
        assert len([name for name in names if name.endswith(".svg")]) == 3
        assert not [name for name in names if name.endswith(".json")]
        wb = load_workbook(io.BytesIO(z.read("核对报告.xlsx")))
        for row in wb["分层索引"].iter_rows(min_row=5):
            link = row[10].hyperlink.target
            assert link in names
        for row in wb["差异总表"].iter_rows(min_row=5):
            if row[22].hyperlink:
                link, marker = row[22].hyperlink.target.split("#")
                assert link in names and marker.encode() in z.read(link)
        wb.close()
        for name in names:
            if name.endswith(".svg"):
                ET.fromstring(z.read(name))


def test_cancel_atomic_preserves_old_output_and_cleans_private_files(tmp_path):
    r = result()
    for ext in ("xlsx", "zip", "svg"):
        out = tmp_path / ("existing." + ext)
        out.write_bytes(b"original-output")
        calls = []
        def cancelled():
            calls.append(1)
            return len(calls) > 2
        with pytest.raises(ImportCancelled):
            export_delivery(r, out, layer_key="fab", cancelled=cancelled)
        assert out.read_bytes() == b"original-output"
        assert set(tmp_path.iterdir()) == {tmp_path / ("existing." + e) for e in ("xlsx", "zip", "svg") if (tmp_path / ("existing." + e)).exists()}


def test_all_output_formats_protect_either_source(tmp_path):
    for ext in ("xlsx", "zip", "svg"):
        out = tmp_path / ("source." + ext)
        out.write_bytes(b"source")
        r = result()
        r.sources["target"] = {"path": str(out)}
        with pytest.raises(BoardError):
            export_delivery(r, out, layer_key="fab")
        assert out.read_bytes() == b"source"


def test_renamed_layer_pair_does_not_double_attribute_and_negative_warning(tmp_path):
    r = result()
    r.baseline.layers[0].name = "OldTop"
    pair = next(p for p in layer_pairs(r) if p.key == "top")
    r.target.import_report["negative_layers"] = ["top"]
    out = io.StringIO()
    write_layer_svg(r, pair, out)
    assert "负片真实铜面未重建" in out.getvalue()
    counts = [d for d in r.differences if difference_on_layer(d, pair)]
    assert counts


def test_report_only_xlsx_conversion_and_sheet_names_are_valid(tmp_path):
    r = result()
    report = r.report()
    out = tmp_path / "old-report.xlsx"
    export_comparison_report(report, out)
    wb = load_workbook(out)
    assert "差异总表" in wb.sheetnames
    assert all(len(n) <= 31 and not any(ch in n for ch in '/*?:[]\\') for n in wb.sheetnames)
    wb.close()
