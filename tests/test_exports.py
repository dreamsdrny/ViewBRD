import csv
import json

import pytest

from viewbrd.demo import demo_board
from viewbrd.domain.errors import BoardError
from viewbrd.services.exports import (
    export_components,
    export_net_objects,
    export_measurements,
    export_quality,
)
from viewbrd.services.measurement import MeasurementEngine
from viewbrd.services.quality import quality_text
from viewbrd.importers.board_json import board_to_dict, board_from_dict
from viewbrd.domain.model import Board, Entity, Layer


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def test_components_csv_excel_encoding_and_formula_protection(tmp_path):
    board = demo_board()
    board.components[0].refdes = "=cmd()"
    path = tmp_path / "器件.csv"
    export_components(board, path)
    data = rows(path)
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")
    assert len(data) == len(board.components) and data[0]["refdes"] == "'=cmd()"
    assert "非完整" in data[0]["notes"]


def test_net_filter_hidden_layers_and_mm(tmp_path):
    board = demo_board()
    path = tmp_path / "net.csv"
    export_net_objects(board, path, "+3V3")
    data = rows(path)
    assert len(data) == sum(o.net == "+3V3" for o in board.objects)
    assert all(r["net"] == "'+3V3" for r in data)
    assert "width_mm" in data[0]


def test_measurement_csv_witness_points_and_notes(tmp_path):
    board = Board(
        "test",
        [Layer("top", "TOP", "#ff0000")],
        [
            Entity("a", "pad", "top", width=2, height=2),
            Entity("b", "pad", "top", x=5, width=2, height=2),
        ],
    )
    result = MeasurementEngine(board).measure(0, 1)
    path = tmp_path / "measure.csv"
    export_measurements([result], path)
    row = rows(path)[0]
    assert float(row["distance_mm"]) == 3 and row["method"] == "displayed-2d-geometry"
    assert "非 DRC" in row["notes"]


def test_quality_survives_json_roundtrip(tmp_path):
    board = demo_board()
    board.import_report = {
        "origin": "test",
        "negative_layers": ["INNER1"],
        "issues": [{"message": "未支持", "count": 3}],
        "limitations": ["不是 DRC"],
    }
    restored = board_from_dict(board_to_dict(board))
    assert restored.import_report == board.import_report
    path = tmp_path / "report.json"
    export_quality(restored, path)
    report = json.loads(path.read_text(encoding="utf-8"))
    assert (
        report["model_objects"] == len(board.objects)
        and report["issues"][0]["count"] == 3
    )
    assert "不是 DRC" in quality_text(restored)


@pytest.mark.parametrize("name", ["board.brd", "board.kicad_pcb", "table.txt"])
def test_csv_never_overwrites_original_file(tmp_path, name):
    path = tmp_path / name
    path.write_bytes(b"original")
    with pytest.raises(BoardError):
        export_components(demo_board(), path)
    assert path.read_bytes() == b"original"


@pytest.mark.parametrize(
    "report",
    [
        {"issues": "wrong"},
        {"negative_layers": [1]},
        {"limitations": [{}]},
        {"issues": [{"message": "skip", "count": "3"}]},
    ],
)
def test_invalid_quality_metadata_rejected(report):
    data = board_to_dict(demo_board())
    data["import_report"] = report
    with pytest.raises(BoardError):
        board_from_dict(data)


@pytest.mark.parametrize(
    "report",
    [
        {"raw_blocks": "many"},
        {"raw_blocks": True},
        {"parser_blocks_total": -1},
        {"origin": []},
        {"issues": [{"message": "skip", "count": -2}]},
    ],
)
def test_quality_count_contract_prevents_report_ui_crash(report):
    data = board_to_dict(demo_board())
    data["import_report"] = report
    with pytest.raises(BoardError):
        board_from_dict(data)


def test_model_point_budget_rejected_before_conversion(monkeypatch):
    from viewbrd.importers import board_json

    monkeypatch.setattr(board_json, "MAX_TOTAL_POINTS", 2)
    with pytest.raises(BoardError, match="顶点数"):
        board_from_dict(board_to_dict(demo_board()))


def test_optional_null_quality_counts_do_not_crash_report():
    board = demo_board()
    board.import_report = {"raw_blocks": None, "represented_source_blocks": None}
    restored = board_from_dict(board_to_dict(board))
    assert "导入质量报告" in quality_text(restored)
    restored.import_report["raw_blocks"] = 10
    assert "来源块：0" in quality_text(restored)
