"""Actual GUI/core/project round-trip acceptance, also executed in frozen builds."""

import hashlib
import json
from pathlib import Path

from PySide6.QtWidgets import QApplication

from ..demo import demo_board
from ..domain.errors import BoardError
from .branding import APP_NAME


def run_layout_check(window, filename):
    target = Path(filename)
    target.parent.mkdir(parents=True, exist_ok=True)
    if window.board is None:
        window.set_board(demo_board())
    control = window.layout_editor
    if control.editor is None or not control.editor.document.placements:
        raise RuntimeError("No editable placements")
    original = control.editor.document
    source = Path(original.source_path) if original.source_path else None
    source_hash = (
        hashlib.sha256(source.read_bytes()).hexdigest()
        if source and source.is_file()
        else None
    )
    window.resize(1366, 768)
    QApplication.instance().processEvents()
    control.set_enabled(True)
    owner = next(iter(original.placements))
    pose = original.placements[owner]
    window.canvas.choose_candidate(
        next(i for i, o in enumerate(window.board.objects) if o.id == owner)
    )
    if not control.place(owner, pose.x + 1, pose.y + 1, pose.rotation + 90):
        raise RuntimeError("Placement command failed")
    changed = control.editor.document.to_board()
    control.travel(False)
    if control.editor.document.to_board() != original.to_board():
        raise RuntimeError("Undo did not restore imported geometry exactly")
    control.travel(True)
    if control.editor.document.to_board() != changed:
        raise RuntimeError("Redo geometry differs")
    control.toggle_locked()
    if control.place(owner, pose.x + 5, pose.y + 5):
        raise RuntimeError("Locked component moved")
    control.toggle_locked()
    if not control.add_route((pose.x, pose.y), (pose.x + 2, pose.y + 1)):
        raise RuntimeError("Basic route creation failed")
    route_id = next(iter(control.editor.document.routes))
    from .feature_check import run_feature_check

    features = run_feature_check(window)
    project = target.with_suffix(".evpcb")
    control.registry.save("evan-project", control.editor.document, project)
    restored = control.registry.load(project)
    if restored.to_board() != control.editor.document.to_board():
        raise RuntimeError("Project round trip changed edited geometry")
    try:
        control.registry.save("evan-project", restored, target.with_suffix(".brd"))
    except BoardError:
        pass
    else:
        raise RuntimeError("Native BRD overwrite protection failed")
    control.registry.save("change-set", restored, target.with_suffix(".changes.json"))
    if source_hash and hashlib.sha256(source.read_bytes()).hexdigest() != source_hash:
        raise RuntimeError("Original design modified")
    control.editor.mark_saved()
    control.update_actions()
    window.canvas.fit()
    QApplication.instance().processEvents()
    if not window.grab().save(str(target.with_suffix(".png"))):
        raise RuntimeError("Layout screenshot failed")
    report = {
        "passed": True,
        "product": APP_NAME,
        "source_unchanged": True,
        "component": pose.refdes,
        "stable_component_id": owner,
        "route_id": route_id,
        "move_rotate": True,
        "undo_redo_exact": True,
        "lock_enforced": True,
        "project_roundtrip": True,
        "changes_exported": True,
        "native_brd_write_blocked": True,
        "native_brd_writer": "experimental-standalone-subset; external CAD compatibility unverified",
        "project_export_not_disguised_as_brd": True,
        "drc": False,
        "features": features,
    }
    target.write_text(json.dumps(report, indent=2), encoding="utf-8")
