"""Regression for invisible fabrication-note changes and readable report output."""

from copy import deepcopy
import csv

import pytest

from viewbrd.comparison import compare_boards, ComparisonOptions
from viewbrd.comparison.insights import enrich_report, overview_text, readable_detail
from viewbrd.domain.errors import BoardError
from viewbrd.domain.model import Board, Entity, Layer
from viewbrd.services.comparison_exports import export_comparison, export_comparison_report
from viewbrd.services.comparison_html import html_report


def notes_board():
    return Board("baseline", [Layer("top", "TOP", "#ff0000"), Layer("fab", "MANUFACTURING/FAB_NOTES", "#aaaaaa", "technical")],
                 [Entity("p", "pad", "top", refdes="R1", pin="1", width=1, net="GND"),
                  Entity("note", "text", "fab", x=258.082542, y=78.547722, height=1.905,
                         text="10) FINAL FINISH SHALL BE IN ACCORDANCE WITH IPC-6012E, TYPE ENIG.")])


def result():
    a = notes_board()
    b = deepcopy(a)
    b.name = "target"
    b.objects[1].text = b.objects[1].text.replace("ENIG", "IMSN")
    # Semantic layer id need not contain MANUFACTURING, inspect layer name too?
    a.layers[1].id = b.layers[1].id = "MANUFACTURING/FAB_NOTES"
    a.objects[1].layer = b.objects[1].layer = "MANUFACTURING/FAB_NOTES"
    return compare_boards(a, b)


def test_fabrication_finish_change_is_highlighted_even_without_geometry_regions():
    r = result()
    report = r.report()
    f = next(f for f in report["findings"] if f["kind"] == "text")
    assert f["priority"] == "重点"
    assert "ENIG" in f["change_summary"] and "IMSN" in f["change_summary"]
    assert "浸锡" in f["engineering_note"]
    assert report["overview"]["confirmed_top_level"] == 1
    assert report["overview"]["region_entries"] == 0
    assert "Gerber" in overview_text(report)
    assert report["inventory"]["baseline"]["physical_by_kind"]["pad"] == 1
    assert "78.547722" in readable_detail(vars(r.differences[0]))


def test_old_report_conversion_retains_original_and_does_not_invent_inventory():
    report = result().report()
    report.pop("inventory")
    before = deepcopy(report)
    enhanced = enrich_report(report)
    assert report == before
    assert "inventory" not in enhanced
    assert any("原报告没有" in note for note in enhanced["overview"]["scope_notes"])


def test_html_escape_source_content_and_offline_security(tmp_path):
    report = result().report()
    report["differences"][0]["after"]["text"] = '<script>alert("design")</script>'
    document = html_report(report)
    assert "<script>" not in document and "&lt;script&gt;" in document
    assert "default-src 'none'" in document
    assert "修改前 / 基准" in document and "修改后 / 目标" in document
    assert "输入设计对象统计" in document
    target = tmp_path / "report.html"
    export_comparison_report(report, target)
    assert target.read_text(encoding="utf-8") == document


def test_readable_csv_columns_and_formula_protection(tmp_path):
    r = result()
    r.differences[0].after["text"] = "=HYPERLINK(\"malicious\")"
    target = tmp_path / "report.csv"
    export_comparison(r, target)
    with target.open(encoding="utf-8-sig", newline="") as stream:
        row = next(csv.DictReader(stream))
    assert "ENIG" in row["修改前"]
    assert row["修改后"].startswith("'=")
    assert "MANUFACTURING/FAB_NOTES" in row["图层"]
    assert "id" in row and "before" in row


def test_export_protects_input_in_all_formats(tmp_path):
    for ext in ("html", "json", "csv"):
        path = tmp_path / ("source." + ext)
        path.write_text("original")
        report = result().report()
        report["sources"] = {"baseline": {"path": str(path)}}
        with pytest.raises(BoardError):
            export_comparison_report(report, path)
        assert path.read_text() == "original"


def test_no_change_report_still_shows_inventory_scope_and_file_identity():
    a = notes_board()
    r = compare_boards(a, deepcopy(a), sources={"baseline": {"sha256": "a"}, "target": {"sha256": "b"}})
    report = r.report()
    assert report["overview"]["file_identity"] == "文件字节不同"
    assert "未检出已确认" in report["overview"]["headline"]
    assert report["overview"]["confirmed_top_level"] == 0
    assert report["by_layer"] and report["inventory"]
    assert not report["findings"]


def test_unchanged_component_float_roundtrip_does_not_generate_silk_ambiguity():
    a = Board("a", [Layer("top", "TOP", "#ff0000")], [
        Entity("c", "component", "top", refdes="R267", x=2.6924, y=14.547342, width=4, height=1.8),
        Entity("s1", "silk", "top", refdes="R267", width=.100076, points=[(.7424419999999999, 15.397226), (4.642358, 15.397226)]),
        Entity("s2", "silk", "top", refdes="R267", width=.100076, points=[(4.642358, 13.697458), (.7424419999999999, 13.697458)]),
        Entity("s3", "silk", "top", refdes="R267", width=.100076, points=[(.7424419999999999, 13.697458), (.7424419999999999, 15.397226)]),
    ])
    r = compare_boards(a, deepcopy(a), ComparisonOptions())
    assert not r.differences
    # No-op fix doesn't use a grid or relax the user's tolerances.
    b = deepcopy(a)
    b.objects[1].points[0] = (.7424419999999999, 15.407226)
    assert compare_boards(a, b).differences


def test_reports_reject_json_output_but_keep_internal_inventory(tmp_path):
    path = tmp_path / "report.json"
    with pytest.raises(BoardError, match="JSON"):
        export_comparison(result(), path)
    with pytest.raises(BoardError, match="JSON"):
        export_comparison_report(result().report(), path)
    assert not path.exists()
    data = result().report()
    assert data["schema"] == "viewbrd-comparison-1" and data["algorithm_version"] == 3
    assert data["overview"] and data["by_kind"] and data["inventory"]


def test_copper_conclusion_never_infers_complete_negative_plane_equality():
    a = notes_board()
    a.import_report = {"negative_layers": ["top"]}
    report = compare_boards(a, deepcopy(a)).report()
    row = next(r for r in report["by_kind"] if r["kind"] == "copper")
    assert "不可完整判定" in row["conclusion"]
    a.import_report = {}
    report = compare_boards(a, deepcopy(a), ComparisonOptions(region_diff=False)).report()
    row = next(r for r in report["by_kind"] if r["kind"] == "copper")
    assert "未启用" in row["conclusion"]
