"""Build the standalone C++ library using Zig's bundled clang toolchain."""

from pathlib import Path
import platform
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
out = ROOT / "build"
out.mkdir(exist_ok=True)
name = {"Windows": "viewbrd_renderer.dll", "Darwin": "libviewbrd_renderer.dylib"}.get(
    platform.system(), "libviewbrd_renderer.so"
)
command = [
    sys.executable,
    "-m",
    "ziglang",
    "c++",
    "-std=c++17",
    "-O3",
    "-shared",
    str(ROOT / "native" / "renderer.cpp"),
    "-o",
    str(out / name),
]
if platform.system() != "Windows":
    command.insert(5, "-fPIC")
print("Building C++ renderer…", flush=True)
subprocess.run(command, check=True, cwd=ROOT)
print(f"Built: {out / name}")
