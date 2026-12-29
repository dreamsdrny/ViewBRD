"""Parity harness: native C++ scene vs the reference Python convert_raw.

Runs the built parser on synthetic BRD fixtures in both modes and compares the
resulting Boards (strings/properties exact, coordinates within a tight tolerance
to absorb last-ulp math-library differences). Exits non-zero on any mismatch.
"""

from pathlib import Path
import importlib.util
import json
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from viewbrd.importers.allegro_geometry import convert_raw  # noqa: E402
from viewbrd.importers.allegro_scene import read_scene_file  # noqa: E402
from viewbrd.runtime.resources import binary_file  # noqa: E402

TOL = 1e-9


def load_fixture(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tests" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def boards_equal(a, b):
    problems = []
    if [(l.id, l.name, l.color, l.kind, l.visible, l.role) for l in a.layers] != [
        (l.id, l.name, l.color, l.kind, l.visible, l.role) for l in b.layers
    ]:
        problems.append("layers differ")
    if len(a.objects) != len(b.objects):
        problems.append(f"object count {len(a.objects)} vs {len(b.objects)}")
        return problems
    for i, (x, y) in enumerate(zip(a.objects, b.objects)):
        if (x.kind, x.layer, x.net, x.refdes, x.pin, x.package, x.text, x.shape) != (
            y.kind, y.layer, y.net, y.refdes, y.pin, y.package, y.text, y.shape
        ):
            problems.append(f"obj {i} identity differs: {x.kind}/{x.layer} vs {y.kind}/{y.layer}")
        if x.properties != y.properties:
            problems.append(f"obj {i} properties differ: {x.properties} vs {y.properties}")
        for f in ("x", "y", "width", "height", "rotation", "drill"):
            if abs(getattr(x, f) - getattr(y, f)) > TOL:
                problems.append(f"obj {i} {f}: {getattr(x, f)} vs {getattr(y, f)}")
        if len(x.points) != len(y.points):
            problems.append(f"obj {i} point count {len(x.points)} vs {len(y.points)}")
        else:
            for j, ((ax, ay), (bx, by)) in enumerate(zip(x.points, y.points)):
                if abs(ax - bx) > TOL or abs(ay - by) > TOL:
                    problems.append(f"obj {i} point {j}: ({ax},{ay}) vs ({bx},{by})")
        if len(x.holes) != len(y.holes):
            problems.append(f"obj {i} hole count differs")
        else:
            for ra, rb in zip(x.holes, y.holes):
                if len(ra) != len(rb):
                    problems.append(f"obj {i} hole ring length differs")
                for (ax, ay), (bx, by) in zip(ra, rb):
                    if abs(ax - bx) > TOL or abs(ay - by) > TOL:
                        problems.append(f"obj {i} hole point differs")
    if a.warnings != b.warnings:
        problems.append(f"warnings differ:\n  {a.warnings}\n  {b.warnings}")
    if a.import_report != b.import_report:
        problems.append("import_report differs")
    return problems


def main():
    write = load_fixture("test_independent_brd_write")
    parser = binary_file("viewbrd_allegro.exe")
    fixtures = {
        "synthetic-17.4": write.synthetic_brd(),
        "synthetic-17.2": write.synthetic_brd(magic=0x00140500),
        "synthetic-17.5": write.synthetic_brd(magic=0x00141502),
        "synthetic-start2": write.synthetic_brd(start=2),
    }
    failures = 0
    with tempfile.TemporaryDirectory(prefix="parity-") as directory:
        work = Path(directory)
        for name, data in fixtures.items():
            inp = work / "input.brd"
            inp.write_bytes(data)
            subprocess.run([str(parser), str(inp), str(work / "raw.json")], check=True,
                           capture_output=True)
            subprocess.run([str(parser), str(inp), str(work / "scene.vbs"), "--scene"], check=True,
                           capture_output=True)
            py = convert_raw(json.loads((work / "raw.json").read_text(encoding="utf-8")))
            native = read_scene_file(work / "scene.vbs")
            problems = boards_equal(py, native)
            if problems:
                failures += 1
                print(f"[FAIL] {name}: {len(problems)} problem(s)")
                for p in problems[:20]:
                    print("   ", p)
            else:
                print(f"[OK]   {name}: {len(py.objects)} objects, {len(py.layers)} layers identical")
    print("PARITY FAILED" if failures else "PARITY OK")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())