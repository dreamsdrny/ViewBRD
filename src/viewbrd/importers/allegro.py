"""Project-local parser execution and cache; geometry conversion is separate."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

from ..domain.errors import BoardError, ImportCancelled
from ..domain.model import Board
from ..runtime.resources import binary_file, user_data_dir
from .allegro_geometry import ADAPTER_VERSION, convert_raw
from .board_json import board_from_dict, board_to_dict

PARSER_TIMEOUT_SECONDS = 120


def parser_path() -> Path:
    path = binary_file("viewbrd_allegro.exe" if os.name == "nt" else "viewbrd_allegro")
    if not path.is_file():
        raise BoardError(
            "项目内独立 BRD 解析器缺失，请重新解压完整发布包；"
            "开发环境请运行 uv run python scripts/build_allegro.py。"
        )
    return path


def cache_root() -> Path:
    return user_data_dir() / "standalone"


def load_allegro(path: Path, progress=None, cancelled=None, refresh=False) -> Board:
    report = progress or (lambda message: None)
    check = cancelled or (lambda: False)
    path = Path(path)
    if path.stat().st_size > 256 * 1024 * 1024:
        raise BoardError("单文件大小限制为 256 MB")
    tool = parser_path()
    report("项目内 C++ 解析器 · 读取原生 BRD…")
    # Freeze input before hashing; never open a user board for writing.
    with path.open("rb") as stream:
        chunks = []
        while chunk := stream.read(1024 * 1024):
            if check():
                raise ImportCancelled("已取消读取")
            chunks.append(chunk)
    source = b"".join(chunks)
    identity = (
        hashlib.sha256(source).hexdigest()
        + ":"
        + str(ADAPTER_VERSION)
        + ":"
        + hashlib.sha256(tool.read_bytes()).hexdigest()
    )
    folder = cache_root() / hashlib.sha256(identity.encode()).hexdigest()
    folder.mkdir(parents=True, exist_ok=True)
    cached = folder / "board.pcb.json"
    if cached.is_file() and not refresh:
        try:
            board = board_from_dict(json.loads(cached.read_text(encoding="utf-8")))
            if check():
                raise ImportCancelled("已取消缓存读取")
            board.name = path.stem
            board.source = (
                f"{path}\nViewBRD 内置独立解析器 · 内容哈希缓存（非 Cadence 导出）"
            )
            return board
        except ImportCancelled:
            raise
        except (ValueError, OSError, TypeError):
            pass
    with tempfile.TemporaryDirectory(prefix="parse-", dir=folder) as directory:
        work = Path(directory)
        input_file = work / "input.bin"
        input_file.write_bytes(source)
        raw, error = work / "raw.json", work / "error.txt"
        with (
            input_file.open("rb") as stdin,
            raw.open("wb") as stdout,
            error.open("wb") as stderr,
        ):
            process = subprocess.Popen(
                [str(tool), "-", "-"],
                stdin=stdin,
                stdout=stdout,
                stderr=stderr,
                cwd=work,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            started = time.monotonic()
            try:
                while process.poll() is None:
                    if check():
                        raise ImportCancelled("已取消独立 BRD 解析")
                    if time.monotonic() - started > PARSER_TIMEOUT_SECONDS:
                        raise BoardError("独立 BRD 解析超过 120 秒，已停止")
                    time.sleep(0.02)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        if check():
            raise ImportCancelled("已取消")
        if process.returncode != 0:
            message = error.read_text(encoding="utf-8", errors="replace")[-6000:]
            raise BoardError(
                "内置独立 BRD 解析失败：文件可能损坏或版本/格式不受支持。"
                "不会调用本机 Cadence 或使用旧导出缓存。\n" + message
            )
        if raw.stat().st_size > 512 * 1024 * 1024:
            raise BoardError("原始对象协议输出超过 512 MB，停止解析以限制内存使用。")
        report("Python 适配 · 建立铜层、网络、焊盘与铜皮…")
        try:
            board = convert_raw(json.loads(raw.read_text(encoding="utf-8")), check)
        except (ValueError, KeyError, TypeError, OverflowError) as exc:
            if isinstance(exc, (BoardError, ImportCancelled)):
                raise
            raise BoardError(f"BRD 几何转换失败：{exc}") from exc
    board.name = path.stem
    board.source = (
        f"{path}\nViewBRD 内置 C++ 独立解析器（KiCad GPL 源码适配，无 Cadence 依赖）"
    )
    if check():
        raise ImportCancelled("已取消转换")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=folder, suffix=".tmp", delete=False
        ) as stream:
            temporary = Path(stream.name)
            json.dump(board_to_dict(board), stream, ensure_ascii=False)
        temporary.replace(cached)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()
    report(f"独立解析完成 · {len(board.objects):,} 个对象")
    return board
