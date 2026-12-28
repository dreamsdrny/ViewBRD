"""Background standalone experimental binary save; never invokes vendor software."""

import logging
from PySide6.QtCore import QThread, Signal

from ..domain.errors import ImportCancelled


class NativeSaveWorker(QThread):
    progress = Signal(str)
    ready = Signal(str)
    failed = Signal(str)

    def __init__(self, document, filename, parent=None):
        super().__init__(parent)
        self.document, self.filename = document, filename

    def run(self):
        from ..writers.allegro import save_native_brd

        try:
            path = save_native_brd(self.document, self.filename, progress=self.progress.emit,
                                   cancelled=self.isInterruptionRequested)
            self.ready.emit(str(path))
        except ImportCancelled:
            self.progress.emit("保存已取消，原始 BRD 和已有输出保留")
        except Exception as exc:
            logging.exception("Standalone experimental native save failed")
            self.failed.emit(str(exc))
