"""Headless release smoke check for the bundled GEOS runtime and CSV exports."""

import json
from pathlib import Path

from ..domain.model import Board, Entity, Layer
from ..services.measurement import MeasurementEngine
from ..services.exports import export_measurements


def run_inspection_check(filename):
    board = Board(
        "release-self-test",
        [Layer("top", "TOP", "#ff0000")],
        [
            Entity("a", "pad", "top", width=2, height=2),
            Entity("b", "pad", "top", x=5, width=2, height=2),
        ],
    )
    result = MeasurementEngine(board).measure(0, 1)
    annulus = Entity(
        "annulus", "pad", "top", width=10, height=10, shape="circle", drill=6
    )
    island = Entity("island", "pad", "top", width=2, height=2, shape="circle")
    holes = MeasurementEngine(
        Board("hole-check", board.layers, [annulus, island])
    ).measure(0, 1)
    if not 1.99 < holes.distance_mm < 2.01:
        raise RuntimeError("GEOS hole handling self-test failed")
    target = Path(filename)
    export_measurements([result], target.with_suffix(".csv"))
    target.write_text(
        json.dumps(
            {
                "distance_mm": result.distance_mm,
                "csv_exported": target.with_suffix(".csv").is_file(),
                "method": result.method,
                "hole_gap_mm": holes.distance_mm,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return 0
