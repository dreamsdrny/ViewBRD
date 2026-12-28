"""Semantic identity, representation invariance, geometry and honest scope."""

from copy import deepcopy
from dataclasses import replace
import math

import pytest

from viewbrd.comparison import ComparisonOptions, compare_boards
from viewbrd.comparison.alignment import fit_anchors
from viewbrd.comparison.normalize import canonical_path, physical_records, suggest_layer_mapping
from viewbrd.domain.errors import BoardError, ImportCancelled
from viewbrd.domain.model import Board, Entity, Layer
from viewbrd.services.comparison_exports import export_comparison


def board(objects, name="test"):
    return Board(name, [Layer("top", "TOP", "#ff0000"), Layer("bottom", "BOTTOM", "#0000ff"),
                        Layer("mask", "MASK TOP", "#00ff00", "mask")], objects)


def component(ref="R25", x=10, y=20, rotation=0, **kwargs):
    return Entity(ref, "component", "top", refdes=ref, x=x, y=y, width=2, height=1, rotation=rotation, package="0603", **kwargs)


def pad(pin="1", x=10, y=20, **kwargs):
    return Entity("pad" + pin, "pad", "top", refdes="R25", pin=pin, x=x, y=y, width=1, height=0.5, net="GND", **kwargs)


def track(name="track", points=None, **kwargs):
    return Entity(name, "track", "top", points=points or [(0, 0), (10, 0)], width=0.2, net="GND", **kwargs)


def object_diffs(result):
    return [d for d in result.differences if d.status not in ("region", "unsupported") and d.kind != "layer"]


def test_same_ids_order_visibility_colors_and_roundtrip_do_not_matter():
    a = board([component(), pad(), track(), Entity("txt", "text", "top", x=2, y=1, text="REV B")])
    original = deepcopy(a)
    b = deepcopy(a)
    b.objects.reverse()
    for i, o in enumerate(b.objects):
        o.id = str(i)
        o.properties["source_key"] = i + 50
    b.layers.reverse()
    # Copper layer order IS a design change; restore it but change UI state.
    b.layers = deepcopy(a.layers)
    b.layers[0].visible, b.layers[0].color = False, "#aabbcc"
    result = compare_boards(a, b)
    assert not result.differences
    assert a == original


def test_move_owner_aggregates_child_and_preserves_world_before_after():
    a = board([component(), pad()])
    b = deepcopy(a)
    for o in b.objects:
        o.x += 3
    result = compare_boards(a, b)
    entries = object_diffs(result)
    owner = next(d for d in entries if d.kind == "component")
    child = next(d for d in entries if d.kind == "pad")
    assert owner.fields == ["position"]
    assert child.parent_id == owner.id and child.fields == ["owner_placement"]
    assert child.before["x_mm"] == 10 and child.after["x_mm"] == 13


def test_pin_net_change_not_added_deleted_and_hidden_layers_participate():
    a = board([component(), pad()])
    b = deepcopy(a)
    b.objects[1].net = "VCC"
    a.layers[0].visible = b.layers[0].visible = False
    result = compare_boards(a, b)
    assert len(object_diffs(result)) == 1
    d = object_diffs(result)[0]
    assert d.status == "modified" and d.fields == ["net"]
    assert not any(d.status == "region" for d in result.differences)


def test_multi_layer_physical_via_count_and_drill_change():
    a = board([Entity(f"v{i}", "via", layer, x=5, y=5, width=0.8, height=0.8, drill=0.3, shape="circle", net="GND",
                      properties={"source_key": 23}) for i, layer in enumerate(("top", "bottom"))])
    b = deepcopy(a)
    for o in b.objects:
        o.drill = 0.4
        o.properties["source_key"] = 99
    result = compare_boards(a, b)
    diffs = object_diffs(result)
    assert len(diffs) == 1 and "drill" in diffs[0].fields
    assert len(diffs[0].before_indices) == 2


def test_pad_geometry_net_and_layer_change_still_matched_by_pin():
    a = board([component(), pad()])
    b = deepcopy(a)
    b.objects[1].layer = "bottom"
    b.objects[1].net = "SIG"
    result = compare_boards(a, b)
    d = next(d for d in object_diffs(result) if d.kind == "pad")
    assert d.status == "modified" and set(d.fields) >= {"layer", "net"}


@pytest.mark.parametrize("reverse", [False, True])
def test_track_split_merge_is_not_a_change(reverse):
    a = board([track()])
    b = board([track("one", [(0, 0), (4, 0)]), track("two", [(4, 0), (10, 0)])])
    if reverse:
        a, b = b, a
    result = compare_boards(a, b)
    assert not result.differences
    assert result.ignored["equivalent_split_merge_groups"] == 1


def test_duplicate_multiplicity_is_preserved():
    a = board([track()])
    b = board([track("x"), track("y")])
    result = compare_boards(a, b)
    assert len(object_diffs(result)) == 1 and object_diffs(result)[0].status == "added"
    assert not any(d.status == "region" for d in result.differences)


def test_polygon_ring_start_direction_hole_order_and_reversed_path():
    points = [(0, 0), (10, 0), (10, 10), (0, 10)]
    holes = [[(1, 1), (2, 1), (1, 2)], [(7, 7), (8, 7), (8, 8)]]
    a = board([Entity("p", "polygon", "top", points=points, holes=holes), track(points=[(0, 12), (10, 12)])])
    b = deepcopy(a)
    b.objects[0].points = list(reversed(points[2:] + points[:2]))
    b.objects[0].holes = [list(reversed(r)) for r in reversed(holes)]
    b.objects[1].points.reverse()
    assert not compare_boards(a, b).differences
    assert canonical_path(points, True) == canonical_path(points[1:] + points[:1], True)


def test_polygon_hole_change_yields_localized_added_copper():
    obj = Entity("p", "polygon", "top", points=[(0, 0), (10, 0), (10, 10), (0, 10)],
                 holes=[[(2, 2), (4, 2), (4, 4), (2, 4)]], net="GND")
    a, b = board([obj]), board([replace(obj, holes=[])])
    result = compare_boards(a, b)
    regions = [r for d in result.differences for r in d.regions]
    assert sum(r.get("area_mm2", 0) for r in regions if r["status"] == "added") == pytest.approx(4)


def test_geometry_covered_by_unchanged_copper_not_claimed_as_new_copper():
    pour = Entity("pour", "polygon", "top", points=[(-1, -1), (11, -1), (11, 1), (-1, 1)])
    a, b = board([pour]), board([deepcopy(pour), track()])
    result = compare_boards(a, b)
    assert any(d.kind == "track" and d.status == "added" for d in result.differences)
    assert not any(d.status == "region" for d in result.differences)


def test_negative_plane_regions_are_explicitly_unsupported():
    a, b = board([track()]), board([track(points=[(0, 1), (10, 1)])])
    a.import_report = {"negative_layers": ["top"]}
    result = compare_boards(a, b)
    assert any(d.status == "unsupported" and d.kind == "layer" for d in result.differences)
    assert not any(d.status == "region" for d in result.differences)


def test_duplicate_empty_refdes_and_ambiguous_proximity_not_forced():
    a = board([component(""), component("R1"), component("R1", x=12)])
    b = deepcopy(a)
    result = compare_boards(a, b)
    assert len([d for d in result.differences if d.status == "unresolved"]) == 6
    a = board([Entity("a", "via", "top", x=0, width=0.6, shape="circle")])
    b = board([Entity("b", "via", "top", x=-0.2, width=0.6, shape="circle"), Entity("c", "via", "top", x=0.2, width=0.6, shape="circle")])
    result = compare_boards(a, b)
    assert len([d for d in result.differences if d.status == "unresolved"]) == 3


def test_layer_mapping_no_index_guess_and_order_reported():
    a, b = board([track()]), board([track()])
    b.layers[0].id = b.layers[0].name = "renamed"
    b.objects[0].layer = "renamed"
    assert "top" not in suggest_layer_mapping(a, b)
    result = compare_boards(a, b, ComparisonOptions(layer_mapping={"top": "renamed", "bottom": "bottom", "mask": "mask"}))
    assert not object_diffs(result)
    assert any(d.kind == "layer" and d.status == "modified" for d in result.differences)
    b = deepcopy(a)
    b.layers[0], b.layers[1] = b.layers[1], b.layers[0]
    assert any(d.id == "layer-order" for d in compare_boards(a, b).differences)
    with pytest.raises(BoardError):
        compare_boards(a, b, ComparisonOptions(layer_mapping={"top": "top", "bottom": "top"}))


def test_explicit_alignment_no_silent_registration_and_original_coordinates():
    a = board([component("J1", 0, 0), component("J2", 10, 0)])
    b = board([component("J1", 3, 4), component("J2", 3, 14)])
    assert len(object_diffs(compare_boards(a, b))) == 2
    transform = fit_anchors([(0, 0), (10, 0)], [(3, 4), (3, 14)], (("J1", "J1"), ("J2", "J2")))
    assert transform.angle == pytest.approx(-90)
    assert transform.residual_mm == pytest.approx(0)
    for obj in b.objects:
        obj.rotation = 90
    result = compare_boards(a, b, ComparisonOptions(alignment=transform))
    assert not object_diffs(result)
    b.objects[0].package = "new"
    result = compare_boards(a, b, ComparisonOptions(alignment=transform))
    assert object_diffs(result)[0].after["original_coordinates"][0]["x_mm"] == 3
    with pytest.raises(BoardError):
        fit_anchors([(0, 0), (1, 0)], [(2, 2), (2, 2)])


def test_tolerances_not_rounding_and_cancellation():
    a, b = board([component()]), board([component(x=10.0005)])
    result = compare_boards(a, b)
    assert not object_diffs(result)
    assert object_diffs(compare_boards(a, b, ComparisonOptions(position_tolerance_mm=0)))
    with pytest.raises(ImportCancelled):
        compare_boards(a, b, cancelled=lambda: True)
    with pytest.raises(BoardError):
        compare_boards(a, b, ComparisonOptions(geometry_tolerance_mm=math.nan))


def test_invalid_geometry_and_missing_slots_never_silent():
    a = board([Entity("bow", "polygon", "top", points=[(0, 0), (2, 2), (0, 2), (2, 0)])])
    b = board([Entity("p", "polygon", "top", points=[(0, 0), (2, 0), (2, 2), (0, 2)])])
    result = compare_boards(a, b)
    assert any(d.status == "unsupported" for d in result.differences)
    a, b = board([pad(properties={"measurement_blocked": "slot omitted"})]), board([pad(x=10.1)])
    result = compare_boards(a, b)
    assert any(d.status == "unsupported" for d in result.differences)


def test_exports_atomic_context_and_protect_input(tmp_path):
    a, b = board([component()]), board([component(x=11)])
    original = tmp_path / "source.json"
    original.write_text("original")
    result = compare_boards(a, b, sources={"baseline": {"path": str(original), "sha256": "abc"}})
    with pytest.raises(BoardError):
        export_comparison(result, original)
    assert original.read_text() == "original"
    with pytest.raises(BoardError, match="JSON"):
        export_comparison(result, tmp_path / "compare.json")
    report = tmp_path / "compare.xlsx"
    export_comparison(result, report)
    data = result.report()
    assert data["sources"]["baseline"]["sha256"] == "abc" and data["limitations"]
    export_comparison(result, tmp_path / "compare.csv")
    assert "baseline_sha256" in (tmp_path / "compare.csv").read_text(encoding="utf-8-sig")
    assert len(physical_records(board([pad(), replace(pad(), id="duplicate")]))) == 2


def test_track_width_text_and_outline_changes_include_before_after_coordinates():
    a = board([track(), Entity("text", "text", "top", text="REV B", x=2, y=4, height=1),
               Entity("edge", "outline", "top", points=[(0, 0), (0, 10)], width=0.1)])
    b = deepcopy(a)
    b.objects[0].width = 0.4
    b.objects[1].text = "REV C"
    b.objects[2].points = [(0.2, 0), (0.2, 10)]
    result = compare_boards(a, b)
    changes = object_diffs(result)
    assert any(d.kind == "track" and "width" in d.fields for d in changes)
    assert any(d.kind == "text" and "text" in d.fields for d in changes)
    edge = next(d for d in changes if d.kind == "outline")
    assert edge.before["instances"][0]["points_mm"] == [(0, 0), (0, 10)]
    assert edge.after["instances"][0]["points_mm"] == [(0.2, 0), (0.2, 10)]


def test_dense_vias_same_location_network_change_has_unique_geometry_match():
    a = board([Entity(f"v{i}", "via", "top", x=i * 0.4, y=0, width=0.3, shape="circle", net="GND") for i in range(4)])
    b = deepcopy(a)
    b.objects[1].net = "VCC"
    result = compare_boards(a, b)
    changes = object_diffs(result)
    assert len(changes) == 1 and changes[0].status == "modified" and changes[0].fields == ["net"]


def test_region_tiles_no_false_seams_and_conserve_area():
    a = board([Entity("p", "polygon", "top", points=[(-5, -5), (25, -5), (25, 15), (-5, 15)])])
    b = deepcopy(a)
    b.objects[0].holes = [[(5, 5), (15, 5), (15, 12), (5, 12)]]
    result = compare_boards(a, b)
    regions = [r for d in result.differences for r in d.regions]
    assert not [r for r in regions if r["status"] == "added"]
    assert sum(r.get("area_mm2", 0) for r in regions if r["status"] == "deleted") == pytest.approx(70)


def test_region_budget_reports_unknown_not_empty_success(monkeypatch):
    import viewbrd.comparison.regions as regions

    monkeypatch.setattr(regions, "MAX_TILE_VERTICES", 1)
    a, b = board([track()]), board([track(points=[(0, 0.2), (10, 0.2)])])
    result = compare_boards(a, b)
    assert any(d.status == "unsupported" and "预算" in d.note for d in result.differences)


def test_package_change_does_not_claim_child_movement():
    a, b = board([component(), pad()]), board([component(), pad()])
    b.objects[0].package = "0805"
    result = compare_boards(a, b)
    assert len(object_diffs(result)) == 1
    assert object_diffs(result)[0].fields == ["package"]


def test_owner_rotation_normalizes_pads_but_keeps_real_geometry_diff():
    a = board([component(x=0, y=0), pad(x=2, y=0)])
    b = board([component(x=0, y=0, rotation=90), pad(x=0, y=2, rotation=90)])
    result = compare_boards(a, b)
    child = next(d for d in object_diffs(result) if d.kind == "pad")
    assert child.fields == ["owner_placement"]
    assert child.after["delta_from_baseline"]["dy_mm"] == pytest.approx(2)


def test_unmapped_layer_not_cancelled_by_exact_same_id():
    a, b = board([track()]), board([track()])
    result = compare_boards(a, b, ComparisonOptions(layer_mapping={}))
    assert any(d.kind == "track" and "layer" in d.fields for d in result.differences)


def test_layer_switch_does_not_hide_width_edit():
    a, b = board([pad()]), board([pad()])
    b.objects[0].layer = "bottom"
    b.objects[0].width = 2
    fields = object_diffs(compare_boards(a, b))[0].fields
    assert "layer" in fields and "width" in fields and "geometry" in fields


def test_dense_vias_diameter_edit_matched_by_unique_placement():
    a = board([Entity(f"v{i}", "via", "top", x=i * 0.4, y=0, width=0.3, drill=0.1, shape="circle") for i in range(4)])
    b = deepcopy(a)
    b.objects[1].drill = 0.12
    b.objects[1].width = 0.35
    result = compare_boards(a, b)
    changes = object_diffs(result)
    assert len(changes) == 1 and changes[0].status == "modified"
    assert {"drill", "width"}.issubset(changes[0].fields)
