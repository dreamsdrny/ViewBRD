"""Isolated read-only loading and cancellable revision jobs with scene handoff."""

import hashlib
import logging
from pathlib import Path

from PySide6.QtCore import QThread, Signal

from ..comparison import compare_boards
from ..comparison.display import make_display_board
from ..domain.errors import BoardError, ImportCancelled
from ..domain.limits import MAX_INPUT_BYTES
from ..importers.allegro_geometry import ADAPTER_VERSION
from ..rendering.native import NativeRenderer
from .board_io import load_board


def source_hash(path, cancelled):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            if cancelled():
                raise ImportCancelled("已取消读取")
            digest.update(chunk)
    return digest.hexdigest()


class ComparisonLoader(QThread):
    progress = Signal(str)
    ready = Signal(object, object, object)
    failed = Signal(str)

    def __init__(self, baseline, target, parent=None):
        super().__init__(parent)
        self.paths = baseline, target

    def run(self):
        try:
            boards, sources = [], {}
            for name, filename in zip(("baseline", "target"), self.paths):
                path = Path(filename).resolve()
                if not path.is_file() or path.stat().st_size > MAX_INPUT_BYTES:
                    raise BoardError("输入文件不存在或超过 2 GB，请重新选择")
                self.progress.emit(f"读取 {'基准' if name == 'baseline' else '目标'}：{path.name}")
                digest = source_hash(path, self.isInterruptionRequested)
                board = load_board(path, progress=self.progress.emit, cancelled=self.isInterruptionRequested)
                if source_hash(path, self.isInterruptionRequested) != digest:
                    raise BoardError("读取过程中源文件变化，请重新导入")
                sources[name] = {"path": str(path), "sha256": digest, "bytes": path.stat().st_size,
                                 "adapter_version": ADAPTER_VERSION, "import": board.import_report.get("origin", "unknown")}
                if board.import_report.get("origin") == "standalone-allegro":
                    from ..importers.allegro import parser_path

                    sources[name]["parser_sha256"] = source_hash(parser_path(), self.isInterruptionRequested)
                boards.append(board)
            if self.isInterruptionRequested():
                raise ImportCancelled("已取消双文件加载")
            self.ready.emit(*boards, sources)
        except ImportCancelled:
            self.progress.emit("导入已取消，原核对结果保留")
        except Exception as exc:
            logging.exception("Comparison loading failed")
            self.failed.emit(str(exc))


class ComparisonWorker(QThread):
    progress = Signal(str)
    ready = Signal(object, object)
    failed = Signal(str)

    def __init__(self, baseline, target, options, sources=None, parent=None):
        super().__init__(parent)
        self.baseline, self.target, self.options, self.sources = baseline, target, options, sources

    def run(self):
        scenes = {}
        try:
            result = compare_boards(self.baseline, self.target, self.options, sources=self.sources,
                                    progress=self.progress.emit, cancelled=self.isInterruptionRequested)
            for mode in ("baseline", "target", "overlay"):
                if self.isInterruptionRequested():
                    raise ImportCancelled("已取消核对")
                self.progress.emit(f"准备只读核对画布：{mode}…")
                board, metadata = make_display_board(result, mode)
                renderer = NativeRenderer()
                scenes[mode] = (board, renderer, metadata)
                renderer.set_board(board, cancelled=self.isInterruptionRequested)
                renderer.set_style(opacity=0.14)
            if self.isInterruptionRequested():
                raise ImportCancelled("已取消核对")
            self.ready.emit(result, scenes)
            scenes = {}  # GUI owns scene handles after signal delivery.
        except ImportCancelled:
            self.progress.emit("核对已取消，原结果保留")
        except Exception as exc:
            logging.exception("Comparison failed")
            self.failed.emit(str(exc))
        finally:
            for board, renderer, metadata in scenes.values():
                renderer.close()


class ComparisonExportWorker(QThread):
    progress = Signal(str)
    ready = Signal(str)
    failed = Signal(str)

    def __init__(self, result, filename, layer_key=None, parent=None):
        super().__init__(parent)
        self.result, self.filename, self.layer_key = result, filename, layer_key

    def run(self):
        from .comparison_delivery import export_delivery

        try:
            path = export_delivery(self.result, self.filename, layer_key=self.layer_key,
                                   cancelled=self.isInterruptionRequested, progress=self.progress.emit)
            self.ready.emit(str(path))
        except ImportCancelled:
            self.progress.emit("导出已取消，原输出文件保留")
        except Exception as exc:
            logging.exception("Comparison export failed")
            self.failed.emit(str(exc))
