"""Collect upstream open-source license texts for dynamically bundled Qt."""

from pathlib import Path
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
destination = ROOT / "packaging/licenses"
destination.mkdir(parents=True, exist_ok=True)
urls = {
    "Qt-LGPL-3.0.txt": "https://raw.githubusercontent.com/qt/qtbase/v6.12.0/LICENSES/LGPL-3.0-only.txt",
    "Qt-GPL-3.0.txt": "https://raw.githubusercontent.com/qt/qtbase/v6.12.0/LICENSES/GPL-3.0-only.txt",
    "Qt-GPL-exception-1.0.txt": "https://raw.githubusercontent.com/qt/qtbase/v6.12.0/LICENSES/Qt-GPL-exception-1.0.txt",
}
for name, url in urls.items():
    data = urllib.request.urlopen(url, timeout=30).read()
    (destination / name).write_bytes(data)
    print(name)
