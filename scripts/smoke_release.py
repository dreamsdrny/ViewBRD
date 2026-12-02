"""Smoke test copied frozen build with no Python/PATH/EDA dependency.

Optionally accepts a user's BRD for a cold import without shipping that design.
"""

from pathlib import Path
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
    "project"
]["version"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, default=ROOT / "dist/Evan_View")
    parser.add_argument(
        "--brd",
        type=Path,
        help="Optional real board; never copied into release archives",
    )
    parser.add_argument(
        "--desktop",
        action="store_true",
        help="Also test the actual Windows Qt platform plugin",
    )
    args = parser.parse_args()
    if not (args.bundle / "Evan_View.exe").is_file():
        parser.error("Build the executable with scripts/package_windows.py first")
    temp_base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Temp/opencode"
    temp_base.mkdir(parents=True, exist_ok=True)
    evidence = ROOT / "build/evan-view-release-smoke"
    evidence.mkdir(parents=True, exist_ok=True)
    results = []
    with tempfile.TemporaryDirectory(
        prefix="viewbrd-release-", dir=temp_base
    ) as directory:
        work = Path(directory)
        copied = work / "独立发布包"
        shutil.copytree(args.bundle, copied)
        env = {
            key: value
            for key, value in os.environ.items()
            if key
            not in (
                "CDSROOT",
                "CDS_LIC_FILE",
                "CDS_LIC_ONLY",
                "PYTHONPATH",
                "PYTHONHOME",
                "VIEWBRD_RENDERER",
                "QT_PLUGIN_PATH",
            )
        }
        env.update(
            {
                "PATH": "",
                "QT_QPA_PLATFORM": "offscreen",
                "VIEWBRD_DATA_DIR": str(work / "fresh-user-state"),
            }
        )
        exe = copied / "Evan_View.exe"

        def run(name, arguments, expect=0):
            output = evidence / f"{name}.png"
            if output.exists():
                output.unlink()  # Only this script's own test output.
            command = [str(exe), *arguments, "--screenshot", str(output)]
            completed = subprocess.run(command, env=env, cwd=work, timeout=180)
            if completed.returncode != expect:
                raise RuntimeError(
                    f"{name}: expected {expect}, got {completed.returncode}"
                )
            if expect == 0:
                if not output.is_file() or output.stat().st_size < 5000:
                    raise RuntimeError(f"{name}: screenshot missing/empty")
            elif output.exists():
                raise RuntimeError(
                    f"{name}: invalid data should not create a successful screenshot"
                )
            results.append(
                {
                    "case": name,
                    "exit_code": completed.returncode,
                    "png_bytes": output.stat().st_size if output.exists() else 0,
                }
            )

        run("welcome", [])
        if args.desktop:
            env["QT_QPA_PLATFORM"] = "windows"
            run("desktop-welcome", [])
            env["QT_QPA_PLATFORM"] = "offscreen"
        run("demo", ["--demo"])
        display_report = work / "display.json"
        completed = subprocess.run(
            [str(exe), "--display-self-test", str(display_report)],
            env=env,
            cwd=work,
            timeout=60,
        )
        if completed.returncode or not display_report.is_file():
            raise RuntimeError("Frozen GUI visibility test failed")
        display = json.loads(display_report.read_text(encoding="utf-8"))
        if display.get("product") != "Evan_View" or not display.get("icon_loaded"):
            raise RuntimeError("Frozen branding incorrect")
        shutil.copyfile(
            display_report.with_suffix(".png"), evidence / "layer-controls.png"
        )
        results.append({"case": "gui-layer-controls", "exit_code": 0, **display})
        inspection_report = work / "inspection.json"
        completed = subprocess.run(
            [str(exe), "--inspection-self-test", str(inspection_report)],
            env=env,
            cwd=work,
            timeout=60,
        )
        if completed.returncode or not inspection_report.is_file():
            raise RuntimeError("Frozen GEOS/CSV inspection test failed")
        inspection = json.loads(inspection_report.read_text(encoding="utf-8"))
        if inspection.get("distance_mm") != 3 or not inspection.get("csv_exported"):
            raise RuntimeError("Frozen inspection output incorrect")
        results.append(
            {"case": "inspection-geos-csv", "exit_code": 0, "distance_mm": 3}
        )
        run("kicad", [str(copied / "_internal/examples/minimal.kicad_pcb")])
        broken = work / "错误输入.brd"
        broken.write_bytes(b"not-a-board")
        run("invalid-brd", [str(broken), "--refresh"], expect=2)
        if args.brd:
            source = args.brd.resolve()
            before = hashlib.sha256(source.read_bytes()).hexdigest()
            run("real-brd", [str(source), "--refresh"])
            if hashlib.sha256(source.read_bytes()).hexdigest() != before:
                raise RuntimeError("Source BRD was modified")
            results[-1]["source_unchanged"] = True
        report = {
            "version": VERSION,
            "copied_bundle": True,
            "unicode_path": True,
            "PATH": "empty",
            "external_python": "not invoked",
            "EDA_environment": "removed",
            "fresh_cache": True,
            "cases": results,
        }
        (evidence / "report.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
