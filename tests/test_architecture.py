import ast
from pathlib import Path
import sys

import pytest

from viewbrd.demo import demo_board
from viewbrd.domain.model import Board, Entity
from viewbrd.services.queries import BoardIndex, describe_entity, format_length
from viewbrd.runtime import resources

ROOT = Path(__file__).resolve().parents[1]


def test_domain_importers_and_query_service_have_no_qt_dependency():
    paths = list((ROOT / "src/viewbrd/domain").glob("*.py"))
    paths += list((ROOT / "src/viewbrd/importers").glob("*.py"))
    paths += [
        ROOT / "src/viewbrd/services/queries.py",
        ROOT / "src/viewbrd/services/board_io.py",
    ]
    for path in paths:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert not any(
                    alias.name.startswith("PySide6") for alias in node.names
                ), path
            if isinstance(node, ast.ImportFrom):
                assert not (node.module or "").startswith("PySide6"), path


def test_query_limit_total_and_net_index():
    board = demo_board()
    index = BoardIndex(board)
    matches, total = index.search("u1", "pad", limit=3)
    assert len(matches) == 3 and total == 48
    assert all(board.objects[i].refdes == "U1" for i in matches)
    assert all(board.objects[i].net == "GND" for i in index.net_indices["GND"])
    assert index.search("no such component")[1] == 0


def test_inspection_units_and_track_length_without_gui():
    track = Entity("1", "track", "top", points=[(0, 0), (3, 4)], width=0.0254)
    rows = dict(describe_entity(track, "mil"))
    assert rows["线宽"] == "1.0000 mil"
    assert rows["路径长度"] == format_length(5, "mil")
    with pytest.raises(ValueError):
        format_length(1, "inch")


def test_resources_source_and_frozen_paths(monkeypatch, tmp_path):
    assert resources.resource_root() == ROOT
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert resources.resource_file("LICENSE") == tmp_path / "LICENSE"
    assert (
        resources.binary_file("viewbrd_allegro.exe")
        == tmp_path / "bin/viewbrd_allegro.exe"
    )
    monkeypatch.setenv("VIEWBRD_DATA_DIR", str(tmp_path / "writable"))
    assert resources.user_data_dir() == tmp_path / "writable"


def test_compatibility_imports_refer_to_same_implementations():
    from viewbrd.model import Board as OldBoard
    from viewbrd.native import NativeRenderer as OldRenderer
    from viewbrd.rendering.native import NativeRenderer
    from viewbrd import allegro
    from viewbrd.importers import allegro as implementation
    from viewbrd.app import MainWindow
    from viewbrd.ui.main_window import MainWindow as NewWindow

    assert OldBoard is Board and OldRenderer is NativeRenderer
    assert MainWindow is NewWindow and allegro is implementation


def test_no_vendor_discovery_anywhere_in_live_package():
    for path in (ROOT / "src/viewbrd").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        assert "find_extracta" not in source and "CDSROOT" not in source, path
