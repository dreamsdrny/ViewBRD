"""Create a portable synthetic fixture using the application's data format."""

from pathlib import Path

from viewbrd.demo import demo_board
from viewbrd.io import save_board

path = Path(__file__).resolve().parents[1] / "examples" / "sensor-hub.pcb.json"
save_board(demo_board(), path)
print(path)
