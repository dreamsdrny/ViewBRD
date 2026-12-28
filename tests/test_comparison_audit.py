"""Reproducible regressions for comparison/export defects found in code audit."""

from copy import deepcopy
from dataclasses import replace
import io
import math
import os
from xml.etree import ElementTree as ET

import pytest
from openpyxl import load_workbook

from viewbrd.comparison import ComparisonOptions, RigidAlignment, compare_boards
from viewbrd.comparison.layers import layer_pairs, difference_on_layer, difference_numbers
from viewbrd.comparison.model import Difference
from viewbrd.domain.errors import BoardError, ImportCancelled
from viewbrd.domain.model import Board, Entity, Layer
from viewbrd.services.comparison_delivery import export_delivery
from viewbrd.services.comparison_exports import export_comparison, export_comparison_report
from viewbrd.services.comparison_svg import write_layer_svg


def board(objects):
    return Board("audit", [Layer("top", "TOP", "#ff0000"), Layer("bottom", "BOTTOM", "#0000ff")], objects)


def via():
    return Entity("v", "via", "top", x=5, y=5, width=1, height=1, drill=.3, shape="circle", net="GND",
                  properties={"via_type": "through"})


def test_exact_fingerprint_cannot_hide_via_type_change():
    a = board([via()])
    b = deepcopy(a)
    b.objects[0].properties["via_type"] = "blind"
    r = compare_boards(a, b)
    diffs = [d for d in r.differences if d.kind == "via"]
    assert len(diffs) == 1 and diffs[0].status == "modified"
    assert "via_type" in diffs[0].fields


def test_exact_fingerprint_cannot_hide_pad_rotation_or_nominal_width_change():
    p = replace(via(), kind="pad", refdes="", pin="", properties={})
    p.points = [(4.5, 4.5), (5.5, 4.5), (5.5, 5.5), (4.5, 5.5)]
    a = board([p])
    b = deepcopy(a)
    b.objects[0].rotation = 90
    b.objects[0].width = 1.2
    diffs = [d for d in compare_boards(a, b).differences if d.kind == "pad"]
    assert len(diffs) == 1 and {"rotation", "width"}.issubset(diffs[0].fields)


@pytest.mark.parametrize("invalid", [None, "0.1", True, math.nan, math.inf, -1, [], {}])
def test_invalid_tolerance_rejected_as_board_error_not_type_crash(invalid):
    with pytest.raises(BoardError):
        ComparisonOptions(position_tolerance_mm=invalid).validate()


@pytest.mark.parametrize("invalid", [None, "1", True, math.nan, []])
def test_invalid_alignment_parameter_rejected_as_board_error(invalid):
    with pytest.raises(BoardError):
        RigidAlignment(dx=invalid).validate()


def test_invalid_mapping_and_region_switch_contract():
    for options in (ComparisonOptions(layer_mapping=[]), ComparisonOptions(layer_mapping={"top": []}),
                    ComparisonOptions(region_diff="false"), ComparisonOptions(alignment=None)):
        with pytest.raises(BoardError):
            options.validate()


def test_caller_mapping_and_source_mutation_do_not_rewrite_result():
    a = board([via()])
    mapping = {"top": "top", "bottom": "bottom"}
    sources = {"baseline": {"sha256": "original"}}
    r = compare_boards(a, deepcopy(a), ComparisonOptions(layer_mapping=mapping), sources=sources)
    mapping["top"] = "bottom"
    sources["baseline"]["sha256"] = "modified"
    report = r.report()
    assert report["options"]["layer_mapping"]["top"] == "top"
    assert report["sources"]["baseline"]["sha256"] == "original"


def test_non_copper_region_error_with_renamed_layer_attaches_to_correct_sheet(monkeypatch):
    import viewbrd.comparison.regions as regions

    a = Board("a", [Layer("old", "old", "#ff0000", "mask")],
              [Entity("pad", "pad", "old", width=1, height=1)])
    b = deepcopy(a)
    b.layers[0].id = b.layers[0].name = "new"
    b.objects[0].layer = "new"
    b.objects[0].width = 2
    monkeypatch.setattr(regions, "MAX_TILES", 0)
    r = compare_boards(a, b, ComparisonOptions(layer_mapping={"old": "new"}))
    error = next(d for d in r.differences if d.id.startswith("region-limit-"))
    assert error.before["layer"] == "new"
    pair = layer_pairs(r)[0]
    assert difference_on_layer(error, pair)


def test_unmapped_same_named_layers_not_claimed_paired_in_overview():
    a = board([via()])
    b = deepcopy(a)
    r = compare_boards(a, b, ComparisonOptions(layer_mapping={}))
    rows = r.report()["by_layer"]
    row = next(row for row in rows if row["baseline_layer"] == "top")
    assert row["target_layer"] is None and row["target_objects"] is None
    assert any(row["baseline_layer"] == "—" and row["target_layer"] == "top" for row in rows)


def test_layer_unknown_svg_links_have_real_anchor_without_fake_coordinates():
    a = board([via()])
    a.import_report["negative_layers"] = ["top"]
    r = compare_boards(a, deepcopy(a))
    pair = next(p for p in layer_pairs(r) if p.key == "top")
    svg = io.StringIO()
    write_layer_svg(r, pair, svg)
    root = ET.fromstring(svg.getvalue())
    d = next(d for d in r.differences if d.status == "unsupported")
    marker = difference_numbers(r)[d.id]
    group = next(g for g in root.iter() if g.get("id") == marker)
    assert not any(child.tag.endswith(("rect", "path")) for child in group)
    assert any(child.tag.endswith("text") for child in group)


def test_excel_sanitizes_invalid_xml_unicode_and_rejects_nonfinite_coordinate(tmp_path):
    a = board([via()])
    r = compare_boards(a, deepcopy(a))
    r.differences.append(Difference("audit-text", "added", "text", "bad\ud800", after={"text": "bad\ufffe\udfff", "layers": ["top"]}))
    path = tmp_path / "review.xlsx"
    export_delivery(r, path)
    workbook = load_workbook(path)
    assert "�" in workbook["差异总表"]["E5"].value
    workbook.close()
    before = path.read_bytes()
    r.differences[0].after.update(x_mm=math.nan, y_mm=0)
    with pytest.raises(BoardError, match="NaN"):
        export_delivery(r, path)
    assert path.read_bytes() == before


@pytest.mark.parametrize("suffix", ["json", "JSON", "JsOn"])
def test_no_json_output_from_any_export_entry_even_when_target_already_exists(tmp_path, suffix):
    r = compare_boards(board([via()]), board([via()]))
    target = tmp_path / ("old." + suffix)
    target.write_bytes(b"user-report")
    for export in (lambda: export_comparison(r, target), lambda: export_comparison_report(r.report(), target),
                   lambda: export_delivery(r, target)):
        with pytest.raises(BoardError, match="JSON"):
            export()
        assert target.read_bytes() == b"user-report"
    assert list(tmp_path.iterdir()) == [target]


def test_output_hardlink_alias_of_source_refused(tmp_path):
    original, alias = tmp_path / "source.brd", tmp_path / "alias.xlsx"
    original.write_bytes(b"design")
    try:
        os.link(original, alias)
    except OSError:
        pytest.skip("Hardlinks unavailable")
    r = compare_boards(board([via()]), board([via()]), sources={"baseline": {"path": str(original)}})
    with pytest.raises(BoardError):
        export_delivery(r, alias)
    assert original.read_bytes() == alias.read_bytes() == b"design"


def test_cancel_requested_by_last_excel_progress_does_not_publish_output(tmp_path):
    r = compare_boards(board([via()]), board([via()]))
    output = tmp_path / "review.xlsx"
    output.write_bytes(b"old")
    cancelled = False
    def progress(message):
        nonlocal cancelled
        if "压缩" in message:
            cancelled = True
    with pytest.raises(ImportCancelled):
        export_delivery(r, output, cancelled=lambda: cancelled, progress=progress)
    assert output.read_bytes() == b"old"


def test_via_span_fields_not_hidden_when_no_common_layer():
    a = board([via()])
    a.objects[0].properties.update(start_layer="top", end_layer="bottom")
    b = deepcopy(a)
    b.objects[0].layer = "bottom"
    b.objects[0].properties.update(start_layer="bottom", end_layer="bottom")
    r = compare_boards(a, b)
    d = next(d for d in r.differences if d.kind == "via")
    assert {"layer", "start_layer"}.issubset(d.fields)


def test_split_merge_cancellation_is_not_swallowed_by_board_error_handler():
    a = board([Entity("whole", "track", "top", points=[(0, 0), (10, 0)], width=.2)])
    b = board([Entity("one", "track", "top", points=[(0, 0), (4, 0)], width=.2),
               Entity("two", "track", "top", points=[(4, 0), (10, 0)], width=.2)])
    checks = []
    def progress(message):
        if "指纹匹配" in message:
            checks.append(True)
    with pytest.raises(ImportCancelled):
        compare_boards(a, b, progress=progress, cancelled=lambda: bool(checks))


def test_cancel_inside_representation_equivalence_bubbles_out(monkeypatch):
    import viewbrd.comparison.engine as engine

    a = board([Entity("whole", "track", "top", points=[(0, 0), (10, 0)], width=.2)])
    b = board([Entity("one", "track", "top", points=[(0, 0), (4, 0)], width=.2),
               Entity("two", "track", "top", points=[(4, 0), (10, 0)], width=.2)])
    def cancel_inside(*args):
        raise ImportCancelled("cancel inside split/merge")
    monkeypatch.setattr(engine, "representation_equivalent", cancel_inside)
    with pytest.raises(ImportCancelled, match="inside split/merge"):
        compare_boards(a, b)
