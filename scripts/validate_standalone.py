"""Validate project-local standalone BRD parsing. No vendor executable is used."""

import argparse
import hashlib
from pathlib import Path
import statistics
import time
import os
import subprocess

from viewbrd.allegro import load_allegro
from viewbrd.native import NativeRenderer

parser = argparse.ArgumentParser()
parser.add_argument("board", type=Path)
parser.add_argument("--refresh", action="store_true")
args = parser.parse_args()
# Validate with an empty vendor environment; intercept each subprocess to make
# accidental reintroduction of a vendor fallback fail loudly.
for variable in ("CDSROOT", "CDS_LIC_FILE", "CDS_LIC_ONLY", "VIEWBRD_EXTRACTA"):
    os.environ.pop(variable, None)
os.environ["PATH"] = ""
from viewbrd.allegro import parser_path

expected = parser_path().resolve()
original_popen = subprocess.Popen
commands = []


def guarded_popen(command, *a, **kw):
    if Path(command[0]).resolve() != expected:
        raise RuntimeError(f"External parser prohibited: {command[0]}")
    commands.append(command)
    return original_popen(command, *a, **kw)


subprocess.Popen = guarded_popen
before = hashlib.sha256(args.board.read_bytes()).hexdigest()
started = time.perf_counter()
board = load_allegro(args.board, progress=print, refresh=args.refresh)
print(f"Import: {time.perf_counter() - started:.3f} s")
print(f"External EDA disabled; project-local parser processes: {len(commands)}")
after = hashlib.sha256(args.board.read_bytes()).hexdigest()
if after != before:
    raise RuntimeError("Source BRD content changed")
print(f"Source unchanged: SHA256 {after}")
print(
    f"{board.name}: {sum(l.kind == 'copper' for l in board.layers)} copper layers, "
    f"{len(board.components)} components, {len(board.nets)} nets, {len(board.objects):,} objects"
)
print("Outline bounds (mm):", board.bounds())
renderer = NativeRenderer()
try:
    started = time.perf_counter()
    renderer.set_board(board)
    print(f"Scene upload + BVH: {(time.perf_counter() - started) * 1000:.2f} ms")
    a, b, c, d = board.bounds()
    scale = min(1180 / max(c - a, 1), 620 / max(d - b, 1))
    times = []
    for i in range(30):
        started = time.perf_counter()
        renderer.render(1280, 720, scale, (a + c) / 2 + i * 0.01, (b + d) / 2)
        times.append((time.perf_counter() - started) * 1000)
    print(
        f"C++ 1280x720: median {statistics.median(times):.2f} ms, max {max(times):.2f} ms"
    )
    for warning in board.warnings:
        print("Import note:", warning)
finally:
    renderer.close()
