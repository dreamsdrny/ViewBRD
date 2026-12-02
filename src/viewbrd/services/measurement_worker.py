"""Run expensive polygon distance outside the UI thread; GEOS calls release GIL."""

from PySide6.QtCore import QThread, Signal


class MeasurementWorker(QThread):
    ready = Signal(object)
    failed = Signal(str)

    def __init__(self, engine, first, second, parent=None):
        super().__init__(parent)
        self.engine, self.first, self.second = engine, first, second

    def run(self):
        try:
            if self.isInterruptionRequested():
                return
            result = self.engine.measure(self.first, self.second)
            if not self.isInterruptionRequested():
                self.ready.emit(result)
        except Exception as exc:
            if not self.isInterruptionRequested():
                self.failed.emit(str(exc))
