"""Compile the vendored independent BRD parser; no installed KiCad/Cadence needed."""

from pathlib import Path
import platform
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "native/allegro"))
from parser_compat import make_parser_source

root = Path(__file__).resolve().parents[1]
out = root / "build"
out.mkdir(exist_ok=True)
name = "viewbrd_allegro.exe" if platform.system() == "Windows" else "viewbrd_allegro"
source = root / "third_party" / "kicad_allegro"
parser_source = out / "viewbrd_allegro_parser.cpp"
make_parser_source(source / "convert/allegro_parser.cpp", parser_source)
args = [
    sys.executable,
    "-m",
    "ziglang",
    "c++",
    "-std=c++20",
    "-O2",
    "-I",
    str(root / "native/allegro/compat"),
    "-I",
    str(source),
    str(parser_source),
    str(source / "convert/allegro_db.cpp"),
    str(root / "native/allegro/geometry.cpp"),
    str(root / "native/allegro/main.cpp"),
    "-o",
    str(out / name),
]
subprocess.run(args, cwd=root, check=True)
print(out / name)
