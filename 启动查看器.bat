@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto setup
if not exist "build\viewbrd_renderer.dll" goto setup
".venv\Scripts\python.exe" scripts\check_native.py
if errorlevel 1 goto setup
".venv\Scripts\python.exe" -m viewbrd %*
if errorlevel 1 pause
exit /b
:setup
where uv >nul 2>nul
if errorlevel 1 (
  echo Please install uv first: https://docs.astral.sh/uv/getting-started/installation/
  pause
  exit /b 1
)
uv sync --python 3.12
if errorlevel 1 (
  pause
  exit /b 1
)
uv run python scripts/build_native.py
if errorlevel 1 (
  pause
  exit /b 1
)
uv run python scripts/build_allegro.py
if errorlevel 1 (
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m viewbrd %*
if errorlevel 1 pause
