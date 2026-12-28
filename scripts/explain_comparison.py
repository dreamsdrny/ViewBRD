"""Read a legacy JSON report and convert to Excel/readable output, never JSON."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from viewbrd.comparison.insights import enrich_report, overview_text
from viewbrd.services.comparison_exports import export_comparison_report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.suffix.lower() not in (".xlsx", ".html", ".htm", ".csv"):
        parser.error("输出请选择 .xlsx、.html 或 .csv，不生成 JSON 差异报告")
    if args.report.resolve() == args.output.resolve():
        parser.error("请选择新的输出文件，不覆盖原核对报告")
    report = enrich_report(json.loads(args.report.read_text(encoding="utf-8-sig")))
    export_comparison_report(report, args.output)
    print(overview_text(report))


if __name__ == "__main__":
    main()
