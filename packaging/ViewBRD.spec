# GPL-3.0-or-later. Portable directory bundle; no external EDA runtime.
from pathlib import Path
import PySide6

root = Path(SPECPATH).parent
qt_root = Path(PySide6.__file__).parent
binaries = [
    (str(root / "build/viewbrd_renderer.dll"), "bin"),
    (str(root / "build/viewbrd_allegro.exe"), "bin"),
]
datas = [(str(root / name), ".") for name in ("LICENSE", "THIRD_PARTY.md", "README.md", "开发文档.md", "Cedric.ico")]
datas += [(str(root / "assets"), "assets")]
datas += [(str(root / "docs"), "docs"), (str(root / "skill"), "skill"),
          (str(root / "examples/minimal.kicad_pcb"), "examples"),
          (str(root / "examples/sensor-hub.pcb.json"), "examples")]
datas += [(str(root / "third_party/kicad_allegro" / name), "licenses/kicad_allegro")
          for name in ("AUTHORS.txt", "LICENSE", "LICENSE.GPLv3", "UPSTREAM.json", "README.md")]
for package in ("PySide6", "PySide6_Essentials", "shiboken6", "pyinstaller", "shapely", "numpy", "openpyxl", "et_xmlfile"):
    for metadata in qt_root.parent.glob(f"{package.lower()}-*.dist-info/licenses"):
        datas.append((str(metadata), f"licenses/{package}"))
        datas.append((str(metadata.parent / "METADATA"), f"licenses/{package}"))
    # Some MIT wheels place LICENCE.rst at dist-info root rather than licenses/.
    for metadata in qt_root.parent.glob(f"{package.lower()}-*.dist-info"):
        for licence in metadata.glob("LICEN[CS]E*"):
            if licence.is_file():
                datas.append((str(licence), f"licenses/{package}"))
if (root / "packaging/licenses").is_dir():
    datas.append((str(root / "packaging/licenses"), "licenses/third_party"))
analysis = Analysis(
    [str(root / "packaging/launcher.py")], pathex=[str(root / "src")],
    binaries=binaries, datas=datas,
    hiddenimports=[
        "viewbrd.importers.kicad",
        "viewbrd.importers.allegro",
        "viewbrd.services.width_spacing",
        "viewbrd.services.spacing_worker",
        "viewbrd.ui.width_spacing_dialog",
    ],
    hookspath=[], hooksconfig={}, runtime_hooks=[],
    excludes=["tkinter", "pytest", "ziglang", "ruff", "PySide6.QtWebEngineCore",
              "PySide6.QtWebEngineWidgets", "PySide6.QtQml", "PySide6.QtQuick",
              "PySide6.QtPdf", "PySide6.QtMultimedia"], noarchive=False,
)
pyz = PYZ(analysis.pure)
exe = EXE(pyz, analysis.scripts, [], exclude_binaries=True, name="Qiao_Layout",
          debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
          console=False, disable_windowed_traceback=False,
           icon=str(root / "Cedric.ico"), version=str(root / "packaging/version_info.txt"))
collection = COLLECT(exe, analysis.binaries, analysis.datas, strip=False, upx=False, name="Qiao_Layout")
