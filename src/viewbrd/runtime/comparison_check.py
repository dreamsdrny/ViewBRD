"""Source/frozen end-to-end verification without confidential board inputs."""

from copy import deepcopy
import json
from pathlib import Path

from PySide6.QtCore import QObject, QTimer

from ..demo import demo_board
from ..domain.errors import BoardError
from ..services.comparison_exports import export_comparison
from ..services.comparison_worker import ComparisonWorker


class ComparisonCheck(QObject):
    def __init__(self, app, main_window, filename):
        super().__init__(main_window)
        self.app, self.main_window, self.path = app, main_window, Path(filename)
        self.code = 0

    def start(self):
        self.main_window.open_comparison()
        self.window = self.main_window.comparison_window
        baseline = demo_board()
        target = deepcopy(baseline)
        target.name = "Synthetic revision C"
        for obj in target.objects:
            if obj.refdes == "C1":
                obj.x += 2
                obj.points = [(x + 2, y) for x, y in obj.points]
        next(o for o in target.objects if o.kind == "text").text = "REV C / 版本核对测试"
        worker = ComparisonWorker(baseline, target, self.window.options, parent=self.window)
        self.window.worker = worker
        worker.failed.connect(self.failed)
        worker.ready.connect(self.ready)
        worker.finished.connect(self.finished)
        worker.start()

    def failed(self, message):
        self.code = 6
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({"passed": False, "error": message}, ensure_ascii=False), encoding="utf-8")

    def ready(self, result, scenes):
        try:
            if not any(d.kind == "component" and d.label == "C1" for d in result.differences):
                raise BoardError("Comparison component change missing")
            self.window.present(result, scenes)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            export_comparison(result, self.path.with_name(self.path.stem + "-report.xlsx"))
            export_comparison(result, self.path.with_name(self.path.stem + "-layers.zip"))
            from openpyxl import load_workbook
            import zipfile

            workbook = load_workbook(self.path.with_name(self.path.stem + "-report.xlsx"), read_only=True)
            if "差异总表" not in workbook.sheetnames or not any(n.startswith("L001") for n in workbook.sheetnames):
                raise BoardError("Excel layer sheets missing")
            workbook.close()
            with zipfile.ZipFile(self.path.with_name(self.path.stem + "-layers.zip")) as archive:
                if any(n.endswith(".json") for n in archive.namelist()) or not any(n.endswith(".svg") for n in archive.namelist()):
                    raise BoardError("Vector delivery must contain single-layer SVG and no JSON")
            self.result = result
        except Exception as exc:
            self.failed(str(exc))

    def finished(self):
        self.window.finish_worker()
        QTimer.singleShot(100, self.capture)

    def capture(self):
        try:
            if not self.code:
                self.app.processEvents()
                if not self.window.grab().save(str(self.path.with_suffix(".png"))):
                    raise BoardError("Comparison screenshot failed")
                self.window.mode.setCurrentIndex(1)
                self.window.navigate(1)
                self.app.processEvents()
                self.window.grab().save(str(self.path.with_name(self.path.stem + "-overlay.png")))
                self.path.write_text(json.dumps({"passed": True, "summary": self.result.report()["summary"],
                                                "font": self.window.font().families(), "viewer_preserved": self.main_window.board is None}, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as exc:
            self.failed(str(exc))
        self.main_window.close()
        self.app.exit(self.code)
