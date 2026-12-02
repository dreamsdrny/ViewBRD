import copy

import pytest

from test_standalone import raw_board
from viewbrd.domain.errors import BoardError
from viewbrd.importers.allegro_geometry import convert_raw
from viewbrd.importers.allegro_primitives import transform_point, segment_points


@pytest.mark.parametrize(
    "change", ["duplicate", "type", "layer", "nan", "size", "string", "divisor"]
)
def test_malformed_raw_rejected_before_geometry(change):
    raw = copy.deepcopy(raw_board())
    if change == "duplicate":
        raw["blocks"].append(raw["blocks"][0])
    elif change == "type":
        raw["blocks"][0]["type"] = "pad"
    elif change == "layer":
        raw["blocks"][-1]["layer"] = [6, -1]
    elif change == "nan":
        raw["blocks"][-1]["start"] = [float("nan"), 0]
    elif change == "size":
        raw["blocks"][7]["components"] = []
    elif change == "string":
        raw["strings"]["1"] = []
    else:
        raw["divisor"] = True
    with pytest.raises(BoardError):
        convert_raw(raw)


def test_quality_report_has_honest_counts_and_no_percent():
    board = convert_raw(raw_board())
    report = board.import_report
    assert report["raw_blocks"] == len(raw_board()["blocks"])
    assert report["origin"] == "standalone-allegro" and report["status"] == "limited"
    assert not any("percent" in k for k in report)
    assert report["represented_source_blocks"] > 0 and report["limitations"]


def test_coordinate_and_arc_helpers():
    assert transform_point((2, 0), (10, 20), 90, True) == pytest.approx((10, 18))
    item = {
        "type": 1,
        "start": [1, 0],
        "end": [-1, 0],
        "center": [0, 0],
        "radius": 1,
        "cw": False,
    }
    points = segment_points(item, 1)
    assert max(p[1] for p in points) > 0.99
