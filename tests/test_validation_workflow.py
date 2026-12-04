from pathlib import Path
import json
import subprocess
import tomllib

import pytest

from scripts import validate_project
from scripts.validate_project import ROOT, main, source_inventory, validation_steps
from viewbrd import __version__


def test_validation_gate_orders_native_before_tests_and_exe_before_smoke():
    steps = validation_steps(package=True, verify_source=True, brd=Path("private.brd"))
    names = [name for name, _ in steps]
    assert names.index("build-parser") < names.index("pytest")
    assert (
        names.index("package")
        < names.index("frozen-smoke")
        < names.index("source-rebuild")
    )
    assert "--brd" in dict(steps)["frozen-smoke"]
    assert not any("package" in name for name, _ in validation_steps())


def test_source_inventory_covers_live_legacy_native_and_vendored_code():
    inventory = source_inventory()
    paths = {entry["path"] for entry in inventory}
    assert {
        "src/viewbrd/ui/main_window.py",
        "native/renderer.cpp",
        "legacy/cadence_extracta.py",
        "third_party/kicad_allegro/convert/allegro_parser.cpp",
        "skill/export_viewbrd.il",
    } <= paths
    assert all(entry["lines"] > 0 and len(entry["sha256"]) == 64 for entry in inventory)
    assert not any("__pycache__" in p or p.startswith("build/") for p in paths)


def test_release_version_metadata_agrees():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    assert project["project"]["version"] == __version__
    assert (
        next(p for p in lock["package"] if p["name"] == "view-brd")["version"]
        == __version__
    )
    assert f"'{__version__}'" in (ROOT / "packaging/version_info.txt").read_text()
    from viewbrd.runtime.branding import APP_NAME

    assert APP_NAME == "Qiao_Layout"
    assert (
        "'OriginalFilename', 'Qiao_Layout.exe'"
        in (ROOT / "packaging/version_info.txt").read_text()
    )
    assert 'name="Qiao_Layout"' in (ROOT / "packaging/ViewBRD.spec").read_text(
        encoding="utf-8"
    )


def test_source_rebuild_cannot_accidentally_validate_old_release():
    with pytest.raises(SystemExit) as exc:
        main(["--verify-source"])
    assert exc.value.code == 2


@pytest.mark.parametrize("exit_code", [0, 7])
def test_gate_records_logs_and_stops_after_failure(tmp_path, monkeypatch, exit_code):
    monkeypatch.setattr(validate_project, "ROOT", tmp_path)
    monkeypatch.setattr(validate_project, "source_inventory", lambda: [])
    monkeypatch.setattr(
        validate_project,
        "validation_steps",
        lambda **kw: [("first", ["first.py"]), ("second", ["second.py"])],
    )
    calls = []

    def run(command, **kwargs):
        calls.append(command)
        kwargs["stdout"].write("test evidence\n")
        return subprocess.CompletedProcess(command, exit_code)

    monkeypatch.setattr(validate_project.subprocess, "run", run)
    assert main([]) == exit_code
    report = json.loads((tmp_path / "build/validation/report.json").read_text())
    assert report["passed"] is (exit_code == 0)
    assert len(calls) == (1 if exit_code else 2)
    assert len(report["steps"]) == len(calls)
    assert (tmp_path / "build/validation/first.log").read_text() == "test evidence\n"


def test_gate_refuses_success_when_source_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(validate_project, "ROOT", tmp_path)
    inventories = iter([[], [{"changed": True}]])
    monkeypatch.setattr(validate_project, "source_inventory", lambda: next(inventories))
    monkeypatch.setattr(validate_project, "validation_steps", lambda **kw: [])
    assert main([]) == 1
    report = json.loads((tmp_path / "build/validation/report.json").read_text())
    assert not report["passed"] and "Source changed" in report["error"]
