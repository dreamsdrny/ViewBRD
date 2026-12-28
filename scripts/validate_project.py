"""Repeatable validation gate with logs, JUnit results and optional EXE acceptance.

Run from the project environment. Real design data is never added to archives.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]


def validation_steps(*, package=False, verify_source=False, brd=None):
    steps = [
        ("build-renderer", ["scripts/build_native.py"]),
        ("build-parser", ["scripts/build_allegro.py"]),
        ("compile", ["-m", "compileall", "-q", "src", "scripts", "tests", "legacy"]),
        (
            "lint",
            ["-m", "ruff", "check", "src/viewbrd", "scripts", "tests", "--select", "F"],
        ),
        ("pytest", ["-m", "pytest", "-q", "--junitxml=build/validation/pytest.xml"]),
        (
            "display",
            ["-m", "viewbrd", "--display-self-test", "build/validation/display.json"],
        ),
        (
            "layout",
            ["-m", "viewbrd", "--layout-self-test", "build/validation/layout.json"],
        ),
        ("comparison", ["-m", "viewbrd", "--comparison-self-test", "build/validation/comparison.json"]),
        ("native-write", ["-m", "viewbrd", "--native-write-self-test", "build/validation/native-write.json"]),
        ("welcome", ["-m", "viewbrd", "--screenshot", "build/validation/welcome.png"]),
        (
            "kicad",
            [
                "-m",
                "viewbrd",
                "examples/minimal.kicad_pcb",
                "--screenshot",
                "build/validation/kicad.png",
            ],
        ),
    ]
    if brd:
        steps.append(
            ("real-brd", ["scripts/validate_standalone.py", str(brd), "--refresh"])
        )
    if package:
        steps.append(("package", ["scripts/package_windows.py", "--skip-native"]))
        smoke = ["scripts/smoke_release.py", "--desktop"]
        if brd:
            smoke.extend(["--brd", str(brd)])
        steps.append(("frozen-smoke", smoke))
    if verify_source:
        steps.append(("source-rebuild", ["scripts/verify_source_release.py"]))
    return steps


def source_inventory():
    """Inventory first-party and vendored code; do not mistake caches for source."""
    suffixes = {".py", ".cpp", ".h", ".il", ".spec", ".toml", ".bat"}
    paths = {ROOT / "pyproject.toml", ROOT / "启动查看器.bat"}
    for folder in (
        "src",
        "native",
        "scripts",
        "tests",
        "packaging",
        "legacy",
        "skill",
        "third_party",
    ):
        paths.update(
            p
            for p in (ROOT / folder).rglob("*")
            if p.suffix in suffixes and "__pycache__" not in p.parts
        )
    return [
        {
            "path": p.relative_to(ROOT).as_posix(),
            "lines": len(p.read_bytes().splitlines()),
            "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
        }
        for p in sorted(paths)
        if p.is_file()
    ]


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--package",
        action="store_true",
        help="Build and test the Windows portable release",
    )
    parser.add_argument(
        "--verify-source",
        action="store_true",
        help="Rebuild the source ZIP; requires --package",
    )
    parser.add_argument(
        "--brd",
        type=Path,
        help="Optional private BRD; read-only validation, not packaged",
    )
    args = parser.parse_args(argv)
    if args.verify_source and not args.package:
        parser.error("--verify-source requires --package")
    if args.brd and not args.brd.is_file():
        parser.error("BRD file does not exist")
    output = ROOT / "build/validation"
    output.mkdir(parents=True, exist_ok=True)
    report = {
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "passed": False,
        "source_inventory": source_inventory(),
        "steps": [],
    }
    environment = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONUTF8": "1"}
    environment.pop("VIEWBRD_RENDERER", None)
    try:
        for name, arguments in validation_steps(
            package=args.package,
            verify_source=args.verify_source,
            brd=args.brd.resolve() if args.brd else None,
        ):
            command = [sys.executable, *arguments]
            print(f"[{name}] {' '.join(command)}", flush=True)
            started = time.perf_counter()
            log = output / f"{name}.log"
            with log.open("w", encoding="utf-8") as stream:
                result = subprocess.run(
                    command,
                    cwd=ROOT,
                    env=environment,
                    stdout=stream,
                    stderr=subprocess.STDOUT,
                    timeout=1800,
                )
            report["steps"].append(
                {
                    "name": name,
                    "command": command,
                    "exit_code": result.returncode,
                    "seconds": round(time.perf_counter() - started, 3),
                    "log": str(log.relative_to(ROOT)),
                }
            )
            if result.returncode:
                print(log.read_text(encoding="utf-8", errors="replace"))
                return result.returncode
        if source_inventory() != report["source_inventory"]:
            raise RuntimeError(
                "Source changed during validation; rerun against a stable tree before release"
            )
        report["passed"] = True
        return 0
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        report["error"] = str(exc)
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        report["finished_utc"] = datetime.now(timezone.utc).isoformat()
        (output / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"Validation report: {output / 'report.json'}", flush=True)


if __name__ == "__main__":
    raise SystemExit(main())
