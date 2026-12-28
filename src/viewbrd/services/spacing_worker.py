"""Run the bulk spacing query outside the UI thread; GEOS calls release the GIL."""

from PySide6.QtCore import QThread, Signal

from ..domain.errors import ImportCancelled
from .width_spacing import spacing_pairs


class SpacingWorker(QThread):
    progressed = Signal(int, int, str)
    ready = Signal(object)
    failed = Signal(str)

    def __init__(self, board, params, parent=None):
        super().__init__(parent)
        self.board = board
        self.params = dict(params)

    def run(self):
        try:
            report = spacing_pairs(
                self.board,
                cancelled=lambda: self.isInterruptionRequested(),
                progress=self._progress,
                **self.params,
            )
            if not self.isInterruptionRequested():
                self.ready.emit(report)
        except ImportCancelled:
            pass
        except Exception as exc:
            if not self.isInterruptionRequested():
                self.failed.emit(str(exc))

    def _progress(self, done, total, phase):
        if not self.isInterruptionRequested():
            self.progressed.emit(done, total, phase)
