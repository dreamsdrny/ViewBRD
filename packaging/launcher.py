"""PyInstaller entry point. Source startup remains python -m viewbrd."""

from viewbrd.runtime.bootstrap import main

if __name__ == "__main__":
    raise SystemExit(main())
