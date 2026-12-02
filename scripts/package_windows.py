"""Build runnable Windows bundle plus corresponding-source and release archives."""

from pathlib import Path
import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import zipfile
import tomllib

ROOT = Path(__file__).resolve().parents[1]
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
    "project"
]["version"]


def zip_paths(target: Path, base: Path, paths, prefix=""):
    with zipfile.ZipFile(
        target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
    ) as archive:
        for path in sorted(paths):
            if path.is_file():
                archive.write(path, prefix + path.relative_to(base).as_posix())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--skip-native", action="store_true", help="Use already-built C++ artifacts"
    )
    args = parser.parse_args()
    if platform.system() != "Windows" or platform.machine().lower() not in (
        "amd64",
        "x86_64",
    ):
        parser.error("Windows x64 build environment required")
    if not args.skip_native:
        for script in ("build_native.py", "build_allegro.py"):
            subprocess.run(
                [sys.executable, str(ROOT / "scripts" / script)], cwd=ROOT, check=True
            )
    env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
    subprocess.run(
        [sys.executable, "-m", "pytest", "-q"], cwd=ROOT, env=env, check=True
    )
    subprocess.run(
        [
            sys.executable,
            "-m",
            "ruff",
            "check",
            "src/viewbrd",
            "scripts",
            "tests",
            "--select",
            "F",
        ],
        cwd=ROOT,
        check=True,
    )
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--noconfirm",
            "--distpath",
            str(ROOT / "dist"),
            "--workpath",
            str(ROOT / "build/pyinstaller"),
            str(ROOT / "packaging/ViewBRD.spec"),
        ],
        cwd=ROOT,
        check=True,
    )
    bundle = ROOT / "dist/Evan_View"
    if not (bundle / "Evan_View.exe").is_file():
        raise RuntimeError("PyInstaller did not produce Evan_View.exe")
    (bundle / "使用说明.txt").write_text(
        f"Evan_View {VERSION} Windows x64 便携版\n\n"
        "双击 Evan_View.exe，打开或拖入 BRD / KiCad PCB / PCB JSON。\n"
        "左侧眼睛图标控制图层；Alt+单击或双击单层查看；Objects & Areas 方格控制各层对象。\n"
        "Views 选择顶/底/所有层；颜色、不透明度可调，恢复默认显示可清除对象过滤。\n"
        "详见 _internal/docs/evan-view-0.6.md。\n"
        "不需要安装 Python、Cadence 或 KiCad；必须保留整个目录和 _internal。\n"
        "源码与教程在同版本 source.zip；运行包内文档位于 _internal/docs。\n"
        "原板只读。负片铜层/槽孔/复杂焊盘仍有限制，不能用于制造签核。\n"
        "程序未进行商业代码签名，Windows 可能提示未知发布者。\n"
        "许可 GPL-3.0-or-later，详情见 _internal/LICENSE 和 THIRD_PARTY.md。\n",
        encoding="utf-8-sig",
    )
    # Include interpreter terms next to the dynamically bundled runtime.
    python_license = Path(sys.base_prefix) / "LICENSE.txt"
    if python_license.is_file():
        import shutil

        license_dir = bundle / "_internal/licenses/Python"
        license_dir.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(python_license, license_dir / "LICENSE.txt")
    source_roots = (
        "src",
        "native",
        "third_party",
        "scripts",
        "packaging",
        "tests",
        "docs",
        "examples",
        "skill",
        "legacy",
        "cadence",
        "assets",
    )
    source_paths = [
        ROOT / f
        for f in (
            "pyproject.toml",
            "uv.lock",
            "README.md",
            "LICENSE",
            "THIRD_PARTY.md",
            "开发文档.md",
            ".gitignore",
            "启动查看器.bat",
            "Cedric.ico",
        )
    ]
    for directory in source_roots:
        source_paths.extend(
            path
            for path in (ROOT / directory).rglob("*")
            if path.is_file()
            and "__pycache__" not in path.parts
            and path.suffix != ".pyc"
        )
    version = VERSION
    release = ROOT / "release"
    release.mkdir(exist_ok=True)
    source_zip = release / f"Evan_View-{version}-source.zip"
    portable_zip = release / f"Evan_View-{version}-windows-x64.zip"
    zip_paths(source_zip, ROOT, source_paths, prefix=f"Evan_View-{version}-source/")
    zip_paths(portable_zip, bundle.parent, bundle.rglob("*"))
    manifests = []
    for path in (portable_zip, source_zip):
        manifests.append(
            {
                "file": path.name,
                "bytes": path.stat().st_size,
                "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            }
        )
    (release / f"Evan_View-{version}-SHA256SUMS.txt").write_text(
        "\n".join(f"{item['sha256']}  {item['file']}" for item in manifests) + "\n",
        encoding="utf-8",
    )
    (release / f"Evan_View-{version}-manifest.json").write_text(
        json.dumps(
            {
                "version": version,
                "platform": "windows-x64",
                "python": sys.version,
                "files": manifests,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"Executable: {bundle / 'Evan_View.exe'}")
    print(f"Portable: {portable_zip}")
    print(f"Corresponding source: {source_zip}")


if __name__ == "__main__":
    main()
