"""Return a failure for a missing or stale DLL before launching the UI."""

from viewbrd.native import NativeRenderer
from viewbrd.allegro import parser_path

try:
    renderer = NativeRenderer()
    renderer.close()
    parser_path()
except (RuntimeError, OSError, AttributeError):
    raise SystemExit(1)
