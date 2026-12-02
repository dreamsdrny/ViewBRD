"""Deterministic local benchmark, not a claim about arbitrary production boards."""

import argparse
import statistics
import time

from viewbrd.model import Board, Entity, Layer
from viewbrd.native import NativeRenderer

parser = argparse.ArgumentParser()
parser.add_argument("--objects", type=int, default=10000)
parser.add_argument("--frames", type=int, default=30)
args = parser.parse_args()
if args.objects < 1 or args.frames < 1:
    parser.error("Counts must be positive")
objects = []
for i in range(args.objects):
    x, y = (i % 200) * 0.5, (i // 200) * 0.5
    objects.append(
        Entity(
            str(i),
            "track",
            "top",
            net=f"NET{i % 100}",
            points=[(x, y), (x + 0.35, y + 0.2)],
            width=0.12,
        )
    )
board = Board("benchmark", [Layer("top", "TOP", "#f47778")], objects)
renderer = NativeRenderer()
try:
    start = time.perf_counter()
    renderer.set_board(board)
    print(
        f"Geometry upload: {(time.perf_counter() - start) * 1000:.2f} ms / {len(objects)} tracks"
    )
    renderer.render(1280, 720, 10, 50, 25)
    times = []
    for frame in range(args.frames):
        start = time.perf_counter()
        renderer.render(1280, 720, 10, 50 + frame * 0.01, 25)
        times.append((time.perf_counter() - start) * 1000)
    print(
        f"1280x720 C++ CPU render: median {statistics.median(times):.2f} ms, max {max(times):.2f} ms"
    )
    start = time.perf_counter()
    for i in range(1000):
        renderer.pick((i % 100) * 0.5, (i % 50) * 0.5, 0.1)
    print(f"Pick average: {(time.perf_counter() - start):.4f} ms (1000 queries)")
finally:
    renderer.close()
