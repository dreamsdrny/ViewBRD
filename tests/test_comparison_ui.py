"""Native/Qt regression for the add-on workspace and background job lifecycle."""

import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from copy import deepcopy
from pathlib import Path
import time

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QFontDatabase, QRawFont
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QApplication
import pytest

from viewbrd.comparison import compare_boards, ComparisonOptions
from viewbrd.comparison.display import make_display_board
from viewbrd.domain.model import Board, Entity, Layer
from viewbrd.rendering.native import NativeRenderer
from viewbrd.services.comparison_worker import ComparisonLoader, ComparisonWorker
from viewbrd.ui.comparison.dialogs import LayerMappingDialog, AlignmentDialog
from viewbrd.ui.comparison.window import ComparisonWindow
from viewbrd.ui.main_window import MainWindow
from viewbrd.importers.board_json import save_board


def boards():
    a = Board("B", [Layer("top", "TOP", "#ff0000"), Layer("mask", "MASK", "#00ff00", "mask")],
              [Entity("c", "component", "top", refdes="R25", x=3, y=2, width=1, height=1),
               Entity("p", "pad", "top", refdes="R25", pin="1", x=3, y=2, width=1, height=1, net="GND"),
               Entity("t", "text", "top", x=5, y=6, height=1, text="REV B")])
    b = deepcopy(a)
    b.name = "C"
    b.objects[1].net = "VCC"
    b.objects[2].text = "REV C"
    return a, b


@pytest.fixture
def workspace():
    app = QApplication.instance() or QApplication([])
    window = ComparisonWindow()
    window.show()
    app.processEvents()
    yield window
    window.close()
    end = time.monotonic() + 10
    while window.worker and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()


def wait_spy(spy, timeout=15):
    end = time.monotonic() + timeout
    while not spy.count() and time.monotonic() < end:
        QApplication.instance().processEvents()
        time.sleep(0.01)
    assert spy.count()


def prepare(window, inputs=None):
    a, b = inputs or boards()
    result = compare_boards(a, b)
    scenes = {}
    for mode in ("baseline", "target", "overlay"):
        board, metadata = make_display_board(result, mode)
        renderer = NativeRenderer()
        renderer.set_board(board)
        scenes[mode] = board, renderer, metadata
    class ReadyWorker:
        def isInterruptionRequested(self):
            return False
    window.worker = ReadyWorker()
    window.present(result, scenes)
    window.worker = None
    window.update_review_state()
    window.baseline, window.target, window.mapping = a, b, result.layer_mapping
    return result


def test_workspace_linked_pan_zoom_overlay_navigation_properties(workspace):
    prepare(workspace)
    assert workspace.tree.topLevelItemCount() == 2
    workspace.canvases["baseline"].zoom(1.4)
    assert workspace.canvases["target"].scale == workspace.canvases["baseline"].scale
    workspace.mode.setCurrentIndex(1)
    assert workspace.stack.currentIndex() == 1
    workspace.navigate(1)
    assert "修改前" in workspace.details.toPlainText() and "修改后" in workspace.details.toPlainText()
    assert workspace.canvases["overlay"].selection >= 0
    workspace.canvases["overlay"].grab()


def test_standalone_workspace_fonts_have_cjk_glyphs_and_compact_titles(workspace):
    if os.name == "nt":
        assert "Microsoft YaHei" in QFontDatabase.families()
        font = workspace.font()
        font.setFamily("Microsoft YaHei")
        raw = QRawFont.fromFont(font)
        assert all(raw.supportsCharacter(ord(ch)) for ch in "版本核对修改前后AB12")
    QApplication.instance().processEvents()
    canvas = workspace.canvases["baseline"]
    parent = canvas.parentWidget()
    assert canvas.geometry().top() < 70
    assert canvas.height() > parent.height() * 0.7
    assert workspace.summary.height() < 80


def test_filters_only_changes_and_locate_hidden_layer(workspace):
    prepare(workspace)
    workspace.search.setText("VCC")
    workspace.filters_changed()
    assert workspace.tree.topLevelItemCount() == 1
    canvas = workspace.canvases["target"]
    assert sum(canvas.renderer.object_mask) == 1
    assert canvas.renderer.pick(5, 6, 0.1) == -1
    workspace.search.clear()
    workspace.filters_changed()
    workspace.only_changes.setChecked(True)
    board, renderer, metadata = workspace.scenes["baseline"]
    for layer in board.layers:
        assert bool(renderer.visible[renderer.layer_ids[layer.id]]) == (metadata[layer.id]["status"] != "unchanged")
    workspace.kind_filter.setCurrentIndex(workspace.kind_filter.findData("text"))
    assert workspace.tree.topLevelItemCount() == 1
    workspace.navigate(1)
    assert "REV B" in workspace.details.toPlainText() and "REV C" in workspace.details.toPlainText()
    QApplication.instance().processEvents()
    assert workspace.tree.currentItem() is not None
    assert not workspace.search_timer.isActive()
    workspace.pours.setCurrentIndex(1)
    assert all(canvas.renderer.pour_mode == 1 for canvas in workspace.canvases.values())
    workspace.pours.setCurrentIndex(2)
    assert all(canvas.renderer.pour_mode == 2 for canvas in workspace.canvases.values())


def test_fab_note_visible_in_conclusion_and_full_line_focus(workspace):
    a, b = boards()
    note = Entity("fab", "text", "top", x=258.082542, y=78.547722, height=1.905,
                  text="10) FINAL FINISH SHALL BE IN ACCORDANCE WITH IPC-6012E, TYPE ENIG.")
    a.layers.append(Layer("MANUFACTURING/FAB_NOTES", "FAB_NOTES", "#aaaaaa", "technical"))
    b.layers.append(deepcopy(a.layers[-1]))
    note.layer = a.layers[-1].id
    a.objects.append(note)
    b.objects.append(deepcopy(note))
    b.objects[-1].text = note.text.replace("ENIG", "IMSN")
    prepare(workspace, (a, b))
    assert "ENIG" in workspace.summary.text() and "IMSN" in workspace.overview.toPlainText()
    assert "导入对象统计" in workspace.overview.toPlainText()
    workspace.search.setText("ENIG")
    workspace.filters_changed()
    assert len(workspace.visible_entries) == 1
    item = workspace.visible_entries[0]
    assert "ENIG" in item.text(5) and "IMSN" in item.text(6)
    workspace.tree.setCurrentItem(item)
    assert "浸锡" in workspace.details.toPlainText()
    canvas = workspace.canvases["target"]
    assert canvas.cx > 258 and canvas.cx < 400
    assert canvas.scale < 15  # full long note, not a degenerate anchor point
    assert canvas.selection >= 0 and canvas.renderer.object_visible(canvas.board.objects[canvas.selection])
    assert "被筛选隐藏" in workspace.filter_count.text()
    workspace.reset_filters()
    assert len(workspace.visible_entries) == len(workspace.result.differences)
    assert workspace.info_tabs.count() == 3
    workspace.locate_priority()
    assert workspace.tree.currentItem().text(0).startswith("★")
    assert "ENIG" in workspace.details.toPlainText()


def test_layer_mapping_dialog_preserves_explicit_choices_and_rejects_duplicates(workspace):
    a, b = boards()
    dialog = LayerMappingDialog(a, b, {}, workspace)
    assert dialog.mapping() == {}
    dialog.combos[0].setCurrentIndex(dialog.combos[0].findData("top"))
    assert dialog.mapping() == {"top": "top"}


def test_anchor_dialog_suggests_without_applying(workspace):
    a, b = boards()
    a.objects.append(Entity("j", "component", "top", refdes="J1", x=20, y=2, width=1))
    b.objects.append(Entity("j", "component", "top", refdes="J1", x=23, y=2, width=1))
    b.objects[0].x += 3
    from viewbrd.comparison import RigidAlignment

    dialog = AlignmentDialog(a, b, RigidAlignment(), workspace)
    dialog.base_anchors.setText("R25,J1")
    dialog.target_anchors.setText("R25,J1")
    dialog.fit()
    assert dialog.result_alignment.dx == 0 and dialog.proposal.dx == pytest.approx(-3)
    dialog.accept()
    assert dialog.result_alignment.dx == pytest.approx(-3)
    assert dialog.result_alignment.residual_mm == pytest.approx(0)


def test_async_worker_builds_complete_native_scenes(workspace):
    a, b = boards()
    worker = ComparisonWorker(a, b, ComparisonOptions(), parent=workspace)
    ready, finished = QSignalSpy(worker.ready), QSignalSpy(worker.finished)
    worker.start()
    wait_spy(finished)
    assert ready.count() == 1
    result, scenes = ready.at(0)
    assert len(result.differences) == 2
    for board, renderer, metadata in scenes.values():
        assert renderer.handle and metadata
        renderer.render(200, 150, 5, 5, 5)
        renderer.close()


def test_loader_hash_provenance_and_cancel(workspace, tmp_path):
    a, b = boards()
    paths = tmp_path / "b.json", tmp_path / "c.json"
    for board, path in zip((a, b), paths):
        save_board(board, path)
    worker = ComparisonLoader(*paths, parent=workspace)
    ready, finished = QSignalSpy(worker.ready), QSignalSpy(worker.finished)
    worker.start()
    wait_spy(finished)
    assert ready.count() == 1
    sources = ready.at(0)[2]
    assert len(sources["baseline"]["sha256"]) == 64
    assert Path(sources["target"]["path"]) == paths[1]
    worker = ComparisonWorker(a, b, ComparisonOptions(), parent=workspace)
    # Cancel while processing, not a forced thread termination.
    ready, finished = QSignalSpy(worker.ready), QSignalSpy(worker.finished)
    worker.start()
    worker.requestInterruption()
    wait_spy(finished)
    assert not ready.count()


def test_add_on_preserves_main_board_unsaved_document_and_reopens(tmp_path):
    app = QApplication.instance() or QApplication([])
    window = MainWindow(NativeRenderer(), QSettings(str(tmp_path / "main.ini"), QSettings.Format.IniFormat), restore_session=False)
    a, b = boards()
    window.set_board(a)
    source = window.board
    document = window.layout_editor.editor.document
    window.open_comparison()
    comparison = window.comparison_window
    prepare(comparison)
    comparison.close()
    window.open_comparison()
    app.processEvents()
    assert comparison.isVisible() and comparison.canvases["baseline"].renderer.handle
    assert window.board is source and window.layout_editor.editor.document is document
    comparison.canvases["baseline"].grab()
    window.close()
    app.processEvents()


def test_close_active_comparison_defers_until_worker_done(workspace):
    a, b = boards()
    worker = ComparisonWorker(a, b, ComparisonOptions(), parent=workspace)
    workspace.launch(worker, workspace.finish_worker)
    workspace.close()
    assert workspace._closing
    end = time.monotonic() + 10
    while workspace.worker and time.monotonic() < end:
        QApplication.instance().processEvents()
        time.sleep(0.01)
    assert workspace.worker is None


def test_engineering_review_layout_layer_directory_and_structured_fields(workspace):
    prepare(workspace)
    assert workspace.objectName() == "revisionReview"
    assert "未认证" in workspace.review_state.text()
    assert workspace.layer_tree.topLevelItemCount() == len(workspace.layer_pairs) + 1
    item = workspace.layer_tree.topLevelItem(1)
    workspace.layer_tree.setCurrentItem(item)
    assert workspace.layer_filter.currentData() == item.data(0, Qt.ItemDataRole.UserRole)
    assert workspace.svg_button.isEnabled()
    workspace.navigate(1)
    assert workspace.value_table.rowCount() >= 3
    assert workspace.canvases["target"].review_markers[0][0].startswith("D")
    assert "Excel" in workspace.export_button.text()


def test_failed_job_and_unmapped_layer_do_not_claim_completed_or_show_wrong_side(workspace):
    a, b = boards()
    # Deliberately unmap top: baseline-only entry must not show target top.
    r = compare_boards(a, b, ComparisonOptions(layer_mapping={"mask": "mask"}))
    scenes = {}
    for mode in ("baseline", "target", "overlay"):
        board, meta = make_display_board(r, mode)
        renderer = NativeRenderer()
        renderer.set_board(board)
        scenes[mode] = board, renderer, meta
    class Worker:
        def isInterruptionRequested(self):
            return False
    workspace.worker = Worker()
    workspace.present(r, scenes)
    workspace.worker = None
    workspace.layer_filter.setCurrentIndex(workspace.layer_filter.findData("top"))
    renderer = workspace.canvases["target"].renderer
    assert not any(renderer.visible)
    workspace.error("test failure")
    assert "失败" in workspace.review_state.text()
    assert workspace.result is r


def test_background_excel_export_leaves_result_and_original_view_intact(workspace, tmp_path):
    from openpyxl import load_workbook

    r = prepare(workspace)
    out = tmp_path / "report.xlsx"
    workspace.start_export(out)
    assert workspace.worker is not None and not workspace.run_button.isEnabled()
    end = time.monotonic() + 15
    while workspace.worker and time.monotonic() < end:
        QApplication.instance().processEvents()
        time.sleep(.01)
    assert workspace.worker is None and workspace.result is r
    assert out.is_file()
    workbook = load_workbook(out)
    assert "差异总表" in workbook.sheetnames
    workbook.close()


def test_failed_rerun_restores_original_inputs_and_settings(workspace):
    from dataclasses import replace
    from viewbrd.comparison import RigidAlignment

    r = prepare(workspace)
    a, b = boards()
    workspace.baseline, workspace.target = a, b
    workspace.sources = {"baseline": {"path": "old-A.brd"}, "target": {"path": "old-B.brd"}}
    workspace.mapping = dict(r.layer_mapping)
    workspace.alignment = RigidAlignment()
    workspace.alignment_history = []
    workspace._committed_configuration = (a, b, deepcopy(workspace.sources), dict(workspace.mapping), workspace.alignment, [], workspace.options)
    workspace.baseline = deepcopy(a)
    workspace.target = deepcopy(b)
    workspace.sources = {"baseline": {"path": "new-A.brd"}}
    workspace.mapping = {}
    workspace.alignment = RigidAlignment(dx=10)
    workspace.options = replace(workspace.options, geometry_tolerance_mm=10)
    worker = ComparisonWorker(workspace.baseline, workspace.target, workspace.options, parent=workspace)
    workspace.worker = worker
    workspace._job_failed = True
    workspace.finish_worker()
    assert workspace.baseline is a and workspace.target is b
    assert workspace.alignment.dx == 0 and workspace.options.geometry_tolerance_mm == .001
    assert workspace.base_path.text() == "old-A.brd"
    assert workspace.result is r and "失败" in workspace.review_state.text()


def test_comparison_loader_rejects_oversize_before_hashing(workspace, tmp_path, monkeypatch):
    import viewbrd.services.comparison_worker as module

    oversized = tmp_path / "oversized.brd"
    with oversized.open("wb") as stream:
        stream.truncate(module.MAX_INPUT_BYTES + 1)
    def should_not_hash(*args):
        raise AssertionError("oversized input must be rejected before hashing")
    monkeypatch.setattr(module, "source_hash", should_not_hash)
    worker = ComparisonLoader(oversized, oversized, workspace)
    failed, finished = QSignalSpy(worker.failed), QSignalSpy(worker.finished)
    worker.start()
    wait_spy(finished)
    assert failed.count() == 1 and "2 GB" in failed.at(0)[0]
