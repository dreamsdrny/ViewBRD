"""Pure editing transactions, placement ownership and adapter round trips."""

import json
from pathlib import Path

import pytest

from viewbrd.adapters import default_registry, AdapterRegistry
from viewbrd.design import DesignDocument
from viewbrd.design.geometry import snap_grid, route_points
from viewbrd.domain.errors import BoardError
from viewbrd.domain.model import Board, Layer, Entity
from viewbrd.editing import Editor
from viewbrd.editing.commands import SetPlacement, SetLocked, AddTrack, DeleteTrack


def design():
    board = Board(
        "editable",
        [Layer("top", "Top", "#ff0000"), Layer("bottom", "Bottom", "#0000ff")],
        [
            Entity(
                "body", "component", "top", x=10, y=10, width=5, height=4, refdes="U1"
            ),
            Entity(
                "pad",
                "pad",
                "top",
                x=12,
                y=10,
                width=2,
                height=1,
                refdes="U1",
                pin="1",
                net="GND",
                drill=0.4,
                points=[(11, 9.5), (13, 9.5), (13, 10.5), (11, 10.5)],
                holes=[[(11.8, 9.8), (12.2, 9.8), (12.2, 10.2)]],
            ),
            Entity(
                "pad-bottom",
                "pad",
                "bottom",
                x=12,
                y=10,
                width=2,
                height=1,
                refdes="U1",
                pin="1",
                net="GND",
            ),
            Entity(
                "silk", "silk", "top", width=0.1, points=[(8, 8), (12, 8)], refdes="U1"
            ),
            Entity("text", "text", "top", x=9, y=13, text="U1", refdes="U1"),
            Entity(
                "track",
                "track",
                "top",
                points=[(12, 10), (20, 10)],
                width=0.2,
                net="GND",
            ),
        ],
    )
    return DesignDocument(board, source_path="private.brd", source_sha256="a" * 64)


def test_import_does_not_mutate_input_and_clean_projection_is_identical():
    document = design()
    before = document.base_board()
    assert document.to_board() == before
    editor = Editor(document)
    editor.execute(SetPlacement("body", 20, 30, 90))
    assert document.base_board() == before
    assert document.to_board() == before


def test_move_rotate_linked_geometry_all_layers_but_leave_tracks():
    editor = Editor(design())
    editor.execute(SetPlacement("body", 20, 30, 90))
    objects = {o.id: o for o in editor.document.to_board().objects}
    assert (objects["pad"].x, objects["pad"].y) == pytest.approx((20, 32))
    assert (objects["pad-bottom"].x, objects["pad-bottom"].y) == pytest.approx((20, 32))
    assert objects["pad"].points[0] == pytest.approx((20.5, 31))
    assert objects["pad"].holes[0][0] == pytest.approx((20.2, 31.8))
    assert objects["track"].points == [(12, 10), (20, 10)]
    assert objects["pad"].net == "GND" and objects["pad"].drill == 0.4
    assert objects["text"].rotation == 90


def test_undo_redo_exact_savepoint_and_branch():
    editor = Editor(design())
    before = editor.document.to_board()
    editor.execute(SetPlacement("body", 20, 30, 90))
    after = editor.document.to_board()
    editor.mark_saved()
    assert not editor.dirty
    revision = editor.document.revision
    editor.undo()
    assert editor.document.to_board() == before and editor.dirty
    assert editor.document.revision > revision
    editor.redo()
    assert editor.document.to_board() == after and not editor.dirty
    editor.undo()
    editor.execute(SetPlacement("body", 7, 8, 0))
    assert not editor.can_redo and editor.dirty


def test_no_op_and_failed_prepare_leave_history_and_document_untouched():
    editor = Editor(design())
    assert editor.execute(SetPlacement("body", 10, 10, 0)) is None
    assert not editor.dirty and not editor.can_undo

    def fail(candidate):
        raise RuntimeError("renderer upload failed")

    original = editor.document
    with pytest.raises(RuntimeError):
        editor.execute(SetPlacement("body", 20, 10, 0), fail)
    assert editor.document is original and not editor.can_undo
    editor.execute(SetPlacement("body", 20, 10, 0))
    original = editor.document
    with pytest.raises(RuntimeError):
        editor.undo(fail)
    assert editor.document is original and editor.can_undo


def test_lock_is_undoable_and_forbids_movement():
    editor = Editor(design())
    editor.execute(SetLocked("body", True))
    with pytest.raises(BoardError, match="锁定"):
        editor.execute(SetPlacement("body", 20, 10, 0))
    editor.undo()
    editor.execute(SetPlacement("body", 20, 10, 0))
    assert editor.document.placements["body"].x == 20


@pytest.mark.parametrize("value", [float("nan"), float("inf"), True, 1e10])
def test_invalid_position_atomic(value):
    editor = Editor(design())
    with pytest.raises(BoardError):
        editor.execute(SetPlacement("body", value, 10, 0))
    assert not editor.dirty


def test_snap_and_45_degree_routes():
    assert snap_grid((1.13, -1.13), 0.25) == (1.25, -1.25)
    for start, end in [
        ((0, 0), (5, 2)),
        ((5, 2), (0, 0)),
        ((1, 2), (1, 8)),
        ((0, 0), (3, 3)),
    ]:
        points = route_points(start, end)
        for a, b in zip(points, points[1:]):
            dx, dy = abs(a[0] - b[0]), abs(a[1] - b[1])
            assert dx == 0 or dy == 0 or dx == pytest.approx(dy)
    with pytest.raises(BoardError):
        route_points((0, 0), (0, 0))


def test_add_delete_route_stable_id_and_reject_bad_layer_net():
    editor = Editor(design())
    editor.execute(AddTrack("top", "GND", (0, 0), (5, 2)))
    key = next(iter(editor.document.routes))
    assert key.startswith("edit-track-")
    editor.undo()
    assert not editor.document.routes
    editor.redo()
    assert key in editor.document.routes
    editor.execute(DeleteTrack(key))
    assert not editor.document.routes
    with pytest.raises(BoardError):
        editor.execute(DeleteTrack("track"))
    for layer, net in [("absent", "GND"), ("top", "invented")]:
        with pytest.raises(BoardError):
            editor.execute(AddTrack(layer, net, (0, 0), (5, 2)))
    document = design()
    document._base.import_report["negative_layers"] = ["bottom"]
    with pytest.raises(BoardError, match="负片"):
        Editor(document).execute(AddTrack("bottom", "GND", (0, 0), (5, 2)))


def test_self_contained_project_roundtrip_without_original_board(tmp_path):
    editor = Editor(design())
    editor.execute(SetPlacement("body", 20, 30, 90))
    editor.execute(SetLocked("body", True))
    editor.execute(AddTrack("top", "GND", (20, 32), (25, 34)))
    registry = default_registry()
    path = tmp_path / "布局.evpcb"
    registry.save("evan-project", editor.document, path)
    restored = registry.load(path)
    assert restored.to_board() == editor.document.to_board()
    assert restored.placements == editor.document.placements
    assert restored.source_sha256 == "a" * 64
    changes = tmp_path / "layout.changes.json"
    registry.save("change-set", restored, changes)
    assert json.loads(changes.read_text(encoding="utf-8"))["executable"] is False


@pytest.mark.parametrize(
    "kind", ["duplicate", "nan", "missing", "route-layer", "schema", "locked"]
)
def test_corrupt_project_rejected(tmp_path, kind):
    path = tmp_path / "project.evpcb"
    registry = default_registry()
    registry.save("evan-project", design(), path)
    data = json.loads(path.read_text(encoding="utf-8"))
    if kind == "duplicate":
        data["placements"].append(data["placements"][0])
    elif kind == "nan":
        data["placements"][0]["x"] = float("nan")
    elif kind == "missing":
        data["placements"][0]["id"] = "missing"
    elif kind == "route-layer":
        data["routes"] = [
            {
                "id": "bad",
                "kind": "track",
                "layer": "missing",
                "width": 1,
                "points": [[0, 0], [1, 1]],
            }
        ]
    elif kind == "schema":
        data["schema"] = "unknown"
    else:
        data["placements"][0]["locked"] = "false"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(BoardError):
        registry.load(path)


def test_native_files_cannot_be_overwritten(tmp_path):
    registry = default_registry()
    for suffix in (".brd", ".kicad_pcb", ".json"):
        path = tmp_path / ("original" + suffix)
        path.write_bytes(b"original")
        with pytest.raises(BoardError):
            registry.save("evan-project", design(), path)
        assert path.read_bytes() == b"original"
    with pytest.raises(BoardError, match="BRD"):
        registry.save("native-brd", design(), tmp_path / "out.brd")


def test_registry_replacement_and_no_qt_in_core():
    import ast

    class Adapter:
        id = "custom"

        def accepts(self, path):
            return True

        def load(self, path, **kwargs):
            return design()

    registry = AdapterRegistry()
    registry.register_importer(Adapter())
    assert registry.load(Path(__file__)).placements["body"].refdes == "U1"
    registry.register_importer(Adapter())
    assert len(registry.importers) == 1
    root = Path(__file__).resolve().parents[1] / "src/viewbrd"
    for folder in ("design", "editing", "adapters"):
        for path in (root / folder).rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            assert not any(
                isinstance(n, ast.ImportFrom) and (n.module or "").startswith("PySide6")
                for n in ast.walk(tree)
            )


def test_repeated_rotation_uses_original_geometry_without_drift():
    editor = Editor(design())
    before = editor.document.to_board()
    for _ in range(4):
        pose = editor.document.placements["body"]
        editor.execute(SetPlacement("body", pose.x, pose.y, pose.rotation + 90))
    assert editor.document.to_board() == before


def test_changed_projection_carries_explicit_layout_warning():
    editor = Editor(design())
    editor.execute(SetPlacement("body", 11, 11, 0))
    board = editor.document.to_board()
    assert board.import_report["layout_edited"]
    assert any("未跟随" in text for text in board.warnings)
    editor.undo()
    assert not editor.document.to_board().import_report.get("layout_edited")


def test_project_atomic_replace_failure_preserves_existing_file(tmp_path, monkeypatch):
    from viewbrd.adapters import project

    path = tmp_path / "saved.evpcb"
    path.write_bytes(b"previous")

    def fail(*args):
        raise OSError("disk failure")

    monkeypatch.setattr(project.os, "replace", fail)
    with pytest.raises(OSError):
        project.ProjectAdapter().save(design(), path)
    assert path.read_bytes() == b"previous"
    assert not list(tmp_path.glob("*.tmp"))


def test_original_json_cannot_be_overwritten_by_changes_export(tmp_path):
    document = design()
    path = tmp_path / "source.changes.json"
    path.write_bytes(b"original")
    document.source_path = str(path)
    with pytest.raises(BoardError, match="原始"):
        default_registry().save("change-set", document, path)
    assert path.read_bytes() == b"original"


def test_ambiguous_component_refuses_edit_without_breaking_view():
    board = design().base_board()
    board.objects.append(Entity("duplicate", "component", "top", width=2, refdes="U1"))
    document = DesignDocument(board)
    assert not document.placements and not document.owner("pad")
    assert document.to_board() == board
    assert set(document.uneditable_components) == {"body", "duplicate"}


def test_bounded_history_keeps_one_hundred_commands():
    editor = Editor(design())
    for index in range(110):
        editor.execute(SetPlacement("body", 20 + index, 10, 0))
    for _ in range(100):
        editor.undo()
    assert not editor.can_undo
    assert editor.document.placements["body"].x == 29


def test_project_rejects_non_mm_units(tmp_path):
    registry = default_registry()
    path = tmp_path / "bad-units.evpcb"
    registry.save("evan-project", design(), path)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["units"] = "mil"
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(BoardError):
        registry.load(path)
