"""Prepare a complete board AND native scene away from the UI thread."""

import logging

from PySide6.QtCore import QThread, Signal

from ..domain.errors import ImportCancelled
from ..rendering.native import NativeRenderer
from ..adapters import default_registry


class BoardLoader(QThread):
    progress = Signal(str)
    ready = Signal(object, object)
    failed = Signal(str)
    cancelled = Signal()

    def __init__(self, path, refresh=False, parent=None, registry=None):
        super().__init__(parent)
        self.path, self.refresh = path, refresh
        self.registry = registry or default_registry()

    def run(self):
        renderer = None
        try:
            document = self.registry.load(
                self.path,
                native_brd=True,
                progress=self.progress.emit,
                cancelled=self.isInterruptionRequested,
                refresh=self.refresh,
            )
            board = document.to_board()
            if self.isInterruptionRequested():
                raise ImportCancelled("已取消")
            self.progress.emit(f"构建 C++ 场景 · {len(board.objects):,} 个对象…")
            renderer = NativeRenderer()
            renderer.edit_document = document
            renderer.set_board(board, cancelled=self.isInterruptionRequested)
            if self.isInterruptionRequested():
                raise ImportCancelled("已取消")
            self.ready.emit(board, renderer)
            renderer = (
                None  # Ownership transferred to UI; old scene stays intact on failure.
            )
        except ImportCancelled:
            self.cancelled.emit()
        except Exception as exc:
            logging.exception("Board loading failed")
            self.failed.emit(str(exc))
        finally:
            if renderer:
                renderer.close()
