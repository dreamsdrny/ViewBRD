"""Return a failure for a missing or stale DLL before launching the UI."""

from viewbrd.native import NativeRenderer
from viewbrd.allegro import parser_path
import subprocess

try:
    renderer = NativeRenderer()
    renderer.close()
    completed = subprocess.run([str(parser_path()), "--capabilities"], capture_output=True, timeout=10,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if completed.returncode or b"write-map-1" not in completed.stdout:
        raise SystemExit(1)
except (RuntimeError, OSError, AttributeError):
    raise SystemExit(1)
