import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from viewbrd.app import MainWindow
from viewbrd.demo import demo_board
from viewbrd.importers.gerber import load_gerber
from viewbrd.native import NativeRenderer


def inch_square():
    return (
        "G04 synthetic square*\n"
        "%FSLAX26Y26*%\n%MOIN*%\n"
        "%ADD10C,0.010000*%\n%LPD*%\nD10*\n"
        "X0Y0D02*\nX1000000Y0D01*\nX1000000Y1000000D01*\n"
        "X0Y1000000D01*\nX0Y0D01*\nM02*\n"
    )


@pytest.fixture
def window(tmp_path):
    app = QApplication.instance() or QApplication([])
    win = MainWindow(
        NativeRenderer(),
        QSettings(str(tmp_path / "gv.ini"), QSettings.Format.IniFormat),
        restore_session=False,
    )
    win.show()
    app.processEvents()
    yield win
    win.close()
    app.processEvents()


def test_fit_on_open_flag(window, tmp_path):
    path = tmp_path / "l1p"
    path.write_text(inch_square(), encoding="ascii")
    gerber = load_gerber(path)
    # No board yet -> first load must fit.
    assert window._fit_on_open(gerber) is True
    window.set_board(demo_board())
    # Gerber over an existing board keeps the viewport.
    assert window._fit_on_open(gerber) is False
    # A non-Gerber board still fits on open.
    assert window._fit_on_open(demo_board()) is True


def test_first_gerber_open_fits(window, tmp_path):
    path = tmp_path / "l1p"
    path.write_text(inch_square(), encoding="ascii")
    default_scale = window.canvas.scale
    assert window.open_file(str(path))
    assert window.canvas.scale != default_scale  # fitted to the artwork


def test_gerber_reopen_preserves_viewport(window, tmp_path):
    first = tmp_path / "l1p"
    second = tmp_path / "l8p"
    first.write_text(inch_square(), encoding="ascii")
    second.write_text(inch_square(), encoding="ascii")
    assert window.open_file(str(first))
    # Zoom into a region manually.
    window.canvas.scale = 50.0
    window.canvas.cx, window.canvas.cy = 12.0, 8.0
    window.canvas.update()
    # Opening another Gerber layer must NOT reset the view.
    assert window.open_file(str(second))
    assert window.canvas.scale == pytest.approx(50.0)
    assert window.canvas.cx == pytest.approx(12.0)
    assert window.canvas.cy == pytest.approx(8.0)


def test_non_gerber_open_restores_fit(window, tmp_path):
    path = tmp_path / "l1p"
    path.write_text(inch_square(), encoding="ascii")
    assert window.open_file(str(path))
    window.canvas.scale = 50.0
    window.canvas.cx, window.canvas.cy = 12.0, 8.0
    # Opening a non-Gerber board fits again (default behaviour preserved).
    window.set_board(demo_board(), fit=window._fit_on_open(demo_board()))
    assert window.canvas.scale != pytest.approx(50.0)
