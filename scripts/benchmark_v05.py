"""Same-board CPU benchmark with model/measurement stats; no EDA executable."""

from pathlib import Path
import argparse
import json
import statistics
import time

from viewbrd.services.board_io import load_board
from viewbrd.services.measurement import MeasurementEngine
from viewbrd.rendering.native import NativeRenderer
from viewbrd.services.quality import quality_report

parser = argparse.ArgumentParser()
parser.add_argument("board", type=Path)
parser.add_argument("--report", type=Path, default=Path("build/v05-benchmark.json"))
args = parser.parse_args()
start = time.perf_counter()
board = load_board(args.board)
load_ms = (time.perf_counter() - start) * 1000
renderer = NativeRenderer()
try:
    start = time.perf_counter()
    renderer.set_board(board)
    upload_ms = (time.perf_counter() - start) * 1000
    a, b, c, d = board.bounds()
    scale = min(1180 / max(c - a, 1), 620 / max(d - b, 1))
    samples = []
    for i in range(30):
        start = time.perf_counter()
        renderer.render(1280, 720, scale, (a + c) / 2 + i * 0.01, (b + d) / 2)
        samples.append((time.perf_counter() - start) * 1000)
    start = time.perf_counter()
    for i in range(1000):
        renderer.pick_many(
            a + (c - a) * (i % 100) / 100, b + (d - b) * (i % 50) / 50, 0.1
        )
    pick_ms = time.perf_counter() - start
    pads = [
        i
        for i, o in enumerate(board.objects)
        if o.kind == "pad"
        and o.refdes
        and o.layer == board.layers[0].id
        and not o.properties.get("measurement_blocked")
    ]
    engine = MeasurementEngine(board)
    measurements = []
    for i in range(min(20, len(pads) - 1)):
        start = time.perf_counter()
        result = engine.measure(pads[i], pads[i + 1])
        measurements.append(
            {
                "ms": (time.perf_counter() - start) * 1000,
                "distance_mm": result.distance_mm,
            }
        )
    report = {
        "board": board.name,
        "model_objects": len(board.objects),
        "cached_or_cold_load_ms": load_ms,
        "upload_bvh_ms": upload_ms,
        "render_1280x720_median_ms": statistics.median(samples),
        "render_max_ms": max(samples),
        "pick_many_mean_ms": pick_ms,
        "measurement_samples": measurements,
        "scope": "Local single-board benchmark; not a production-board guarantee or controlled v0.4 comparison",
        "quality": quality_report(board),
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        {
            key: value
            for key, value in report.items()
            if key not in ("quality", "measurement_samples")
        }
    )
finally:
    renderer.close()
