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
            str(ROOT / f"dist/{VERSION}"),
            "--workpath",
            str(ROOT / "build/pyinstaller"),
            str(ROOT / "packaging/ViewBRD.spec"),
        ],
        cwd=ROOT,
        check=True,
    )
    bundle = ROOT / f"dist/{VERSION}/Qiao_Layout"
    if not (bundle / "Qiao_Layout.exe").is_file():
        raise RuntimeError("PyInstaller did not produce Qiao_Layout.exe")
    (bundle / "使用说明.txt").write_text(
        f"Qiao_Layout {VERSION} Windows x64 便携版\n\n"
        "双击 Qiao_Layout.exe，打开或拖入 BRD / KiCad PCB / PCB JSON / .evpcb。\n"
        "Ctrl+Shift+D 打开版本核对：双文件、确认图层映射、左右联动/红旧绿新叠加、差异筛选定位、报告导出。\n"
        "坐标默认不对齐，可显式确认平移/旋转及锚点残差；负片层真实铜面和完整约束不在本版核对范围。\n"
        "核对操作与限制见 _internal/docs/revision-comparison.md。\n"
        "核对结论页列制造说明等重点差异；定位重点变化可跳到板外 FAB_NOTES。\n"
        "核对交付：Excel多sheet、当前单层SVG、全部逐层交付ZIP；相同D编号在表格与矢量图中逐项定位。\n"
        "铜皮：顶点/孔洞表格、同层合并覆盖、挖空、裁切。孔：输入坐标或勾选画布点选放孔，Esc取消。\n"
        "Layout菜单另存原生BRD（独立实验性子集）：只支持受限静态铜皮及源板已有精确padstack的孔，遇到不支持项拒绝。\n"
        "不调用Cadence；仅通过本软件往返验证，不保证完整CAD数据库兼容，禁止直接用于生产。详见 _internal/docs/layout-copper-native.md。\n"
        "左侧板层/对象矩阵分页；眼睛控制图层；Alt+单击或双击单层查看。\n"
        "全局全开/全关/上次可恢复显示开关；矩阵支持方向键和空格；右侧 Find 仅过滤拾取。\n"
        "Views 选择顶/底/所有层；颜色、不透明度可调，恢复默认显示可清除对象过滤。\n"
        "按 W 打开线宽/线距查询：选铜层点击线宽档位（或输入 5.5mil/4.0mm 等目标值与公差），"
        "匹配走线画布高亮、点击列表逐条定位；线距按目标值（等于±公差或不大于）查询同层铜对象对，"
        "可指定网络 A/B（如差分对），点击结果定位两对象与间隙。基于导入几何近似，非设计规则、非 DRC。\n"
        "画布标注：焊盘放大后自动显示引脚编号＋网络名（字号自适应、网络名沿焊盘长轴排布、密集自动避让）；点击走线或高亮网络时沿线显示网络名；两者可在视图菜单开关并记忆设置。\n"
        "Gerber 光绘可直接打开（.gbr/.gtl/.gts 或 m1p/nth 等无扩展名）：按 FS 格式与 MO 单位精确解码，尺寸真实；单文件=单图层。制造图像，非设计规则、非 DRC。\n"
        "Ctrl+E 开启 Layout，拖动元件，R 旋转；Ctrl+Z/Y 撤销/重做；Ctrl+S 保存 .evpcb 工程。\n"
        "T 基础45度布线，先选层/网络/线宽，两次点击提交；Esc 取消；Delete 仅删除新增走线。\n"
        "不写回原生 BRD；既有走线/铜区不会跟随布局、不会重新填铜，没有 DRC/推挤/自动布线。\n"
        "Layout 菜单：表面开窗/铜区/盲埋孔。开窗支持圆半径（如0.5mm）、矩形和自定义轮廓。\n"
        "铜区可按宽高缩放（保留孔洞）；盲埋孔指定网络、起止铜层、焊盘及钻孔直径。\n"
        "详见 _internal/docs/qiao-layout-0.9.md。\n"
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
    source_zip = release / f"Qiao_Layout-{version}-source.zip"
    portable_zip = release / f"Qiao_Layout-{version}-windows-x64.zip"
    zip_paths(source_zip, ROOT, source_paths, prefix=f"Qiao_Layout-{version}-source/")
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
    (release / f"Qiao_Layout-{version}-SHA256SUMS.txt").write_text(
        "\n".join(f"{item['sha256']}  {item['file']}" for item in manifests) + "\n",
        encoding="utf-8",
    )
    (release / f"Qiao_Layout-{version}-manifest.json").write_text(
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
    print(f"Executable: {bundle / 'Qiao_Layout.exe'}")
    print(f"Portable: {portable_zip}")
    print(f"Corresponding source: {source_zip}")


if __name__ == "__main__":
    main()
