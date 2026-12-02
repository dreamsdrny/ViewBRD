"""Fetch pinned GPL sources (no Cadence files), retaining all upstream notices."""

from pathlib import Path
import hashlib
import json
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
REV = "4f2695149356f0b451602e613ff7ff40aa041d0f"
BASE = f"https://raw.githubusercontent.com/KiCad/kicad-source-mirror/{REV}/"
files = [
    f"pcbnew/pcb_io/allegro/convert/{name}"
    for name in (
        "allegro_db.cpp",
        "allegro_db.h",
        "allegro_parser.cpp",
        "allegro_parser.h",
        "allegro_pcb_structs.h",
        "allegro_stream.h",
    )
]
files += [
    "pcbnew/pcb_io/allegro/FORMAT.md",
    "pcbnew/pcb_io/allegro/allegro_builder.cpp",
    "AUTHORS.txt",
    "LICENSE",
    "LICENSE.GPLv3",
]
dest = ROOT / "third_party" / "kicad_allegro"
manifest = {
    "project": "KiCad",
    "url": "https://github.com/KiCad/kicad-source-mirror",
    "revision": REV,
    "files": [],
}
for file in files:
    target = dest / (
        "convert/" + Path(file).name if "/convert/" in file else Path(file).name
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    data = urllib.request.urlopen(BASE + file).read()
    if target.exists() and target.read_bytes() != data:
        raise RuntimeError(f"Will not overwrite modified source {target}")
    if not target.exists():
        target.write_bytes(data)
    manifest["files"].append(
        {
            "upstream": file,
            "local": str(target.relative_to(dest)),
            "sha256": hashlib.sha256(data).hexdigest(),
        }
    )
    print(target)
(dest / "UPSTREAM.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
