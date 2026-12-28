"""CLI and Qt startup. Used by python -m viewbrd and the frozen executable."""

import argparse
import logging
import sys
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from ..demo import demo_board
from ..rendering.native import NativeRenderer
from ..ui.main_window import MainWindow
from ..ui.theme import STYLE, configure_fonts
from .resources import user_data_dir, resource_file
from .branding import APP_NAME


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Qiao_Layout standalone PCB layout prototype"
    )
    parser.add_argument("file", nargs="?", help="Allegro BRD / KiCad PCB / PCB JSON")
    parser.add_argument(
        "--screenshot", help="Save a screenshot and exit for smoke tests"
    )
    parser.add_argument(
        "--demo", action="store_true", help="Open synthetic demo explicitly"
    )
    parser.add_argument(
        "--refresh", action="store_true", help="Ignore cache and parse input again"
    )
    parser.add_argument(
        "--inspection-self-test",
        help="Run headless GEOS/CSV release smoke test and exit",
    )
    parser.add_argument(
        "--display-self-test", help="Run the GUI layer-control release self-test"
    )
    parser.add_argument(
        "--layout-self-test", help="Run editable layout/project release self-test"
    )
    parser.add_argument("--comparison-self-test", help="Verify revision workspace, native scenes and reports in the release")
    parser.add_argument("--native-write-self-test", help="Verify experimental standalone binary writer using synthetic records only")
    args = parser.parse_args(argv)
    if args.native_write_self_test:
        from .native_write_check import run_native_write_check

        return run_native_write_check(args.native_write_self_test)
    if args.inspection_self_test:
        from .inspection_check import run_inspection_check

        return run_inspection_check(args.inspection_self_test)
    log_directory = user_data_dir() / "logs"
    log_directory.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=log_directory / "viewbrd.log",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        encoding="utf-8",
    )
    app = QApplication.instance() or QApplication(sys.argv[:1])
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "Qiao.Qiao_Layout"
        )
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setWindowIcon(QIcon(str(resource_file("Cedric.ico"))))
    app.setStyle("Fusion")
    configure_fonts(app)
    app.setStyleSheet(STYLE)
    try:
        renderer = NativeRenderer()
    except (RuntimeError, OSError, AttributeError) as exc:
        logging.exception("Native renderer startup failure")
        if sys.stderr:
            print(str(exc), file=sys.stderr)
        if not args.screenshot:
            QMessageBox.critical(None, "ViewBRD 启动失败", str(exc))
        return 1
    window = MainWindow(
        renderer,
        restore_session=not bool(
            args.screenshot or args.display_self_test or args.layout_self_test or args.comparison_self_test
        ),
        report_errors=not bool(
            args.screenshot or args.display_self_test or args.layout_self_test or args.comparison_self_test
        ),
    )
    window.show()
    if args.comparison_self_test:
        from .comparison_check import ComparisonCheck

        check = ComparisonCheck(app, window, args.comparison_self_test)
        QTimer.singleShot(0, check.start)
        return app.exec()
    if args.layout_self_test:
        from .layout_check import run_layout_check

        def check_layout(ok=True):
            code = 0
            try:
                if not ok:
                    raise RuntimeError("Layout input import failed")
                run_layout_check(window, args.layout_self_test)
            except Exception:
                logging.exception("Layout self-test failed")
                code = 5
            if window.layout_editor.editor:
                window.layout_editor.editor.mark_saved()
            window.close()
            app.exit(code)

        if args.file:
            window.loadFinished.connect(
                lambda ok: QTimer.singleShot(100, lambda: check_layout(ok))
            )
            QTimer.singleShot(
                0, lambda: window.start_open(args.file, refresh=args.refresh)
            )
        else:
            QTimer.singleShot(100, check_layout)
        return app.exec()
    if args.display_self_test:
        from .display_check import run_display_check

        def check_display():
            code = 0
            try:
                run_display_check(window, args.display_self_test)
            except Exception:
                logging.exception("Display self-test failed")
                code = 4
            window.close()
            app.exit(code)

        QTimer.singleShot(100, check_display)
        return app.exec()
    if args.screenshot:

        def capture():
            target = Path(args.screenshot)
            ok = window.grab().save(str(target))
            window.close()
            app.exit(0 if ok else 3)

        if args.file:
            window.loadFinished.connect(
                lambda ok: QTimer.singleShot(400, capture) if ok else app.exit(2)
            )
        else:
            QTimer.singleShot(800, capture)
    if args.file:
        QTimer.singleShot(0, lambda: window.start_open(args.file, refresh=args.refresh))
    elif args.demo:
        window.set_board(demo_board())
        QTimer.singleShot(0, window.canvas.fit)
    return app.exec()
