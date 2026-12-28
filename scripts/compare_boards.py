"""Read-only batch revision verification, also useful for private real-board acceptance.

Example: python scripts/compare_boards.py baseline.brd target.brd --output report.xlsx
No automatic registration, no vendor software, no modification of the inputs.
"""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from viewbrd.comparison import ComparisonOptions, RigidAlignment, compare_boards
from viewbrd.comparison.normalize import suggest_layer_mapping
from viewbrd.services.board_io import load_board
from viewbrd.services.comparison_delivery import export_delivery


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--layer", help="SVG 所需的基准层ID；目标独有层用 target:前缀")
    parser.add_argument("--mapping", type=Path, help="Explicit baseline -> target layer JSON object")
    parser.add_argument("--dx", type=float, default=0)
    parser.add_argument("--dy", type=float, default=0)
    parser.add_argument("--angle", type=float, default=0)
    parser.add_argument("--no-regions", action="store_true")
    args = parser.parse_args(argv)
    if args.output.suffix.lower() not in (".xlsx", ".zip", ".svg"):
        parser.error("核对输出请选择 .xlsx、.zip 或单层 .svg，不再输出 JSON 报告")
    sources, boards = {}, []
    start = time.perf_counter()
    for name, path in (("baseline", args.baseline.resolve()), ("target", args.target.resolve())):
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        board = load_board(path, progress=lambda message: print(message, flush=True))
        if digest != hashlib.sha256(path.read_bytes()).hexdigest():
            raise RuntimeError("Input changed during loading")
        boards.append(board)
        sources[name] = {"path": str(path), "sha256": digest, "bytes": path.stat().st_size}
    mapping = json.loads(args.mapping.read_text(encoding="utf-8-sig")) if args.mapping else suggest_layer_mapping(*boards)
    result = compare_boards(*boards, ComparisonOptions(layer_mapping=mapping, alignment=RigidAlignment(args.dx, args.dy, args.angle), region_diff=not args.no_regions),
                            progress=lambda message: print(message, flush=True), sources=sources)
    export_delivery(result, args.output, layer_key=args.layer, progress=lambda message: print(message, flush=True))
    print(json.dumps({"seconds": round(time.perf_counter() - start, 3), "summary": dict(Counter(d.status for d in result.differences if not d.parent_id)),
                      "ignored": result.ignored, "report": str(args.output.resolve())}, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
