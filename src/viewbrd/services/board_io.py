"""Central file dispatch; a failed native BRD never falls back to old exports."""

from pathlib import Path

from ..domain.errors import BoardError, CadenceExportRequired, ImportCancelled
from ..domain.model import Board
from ..importers.board_json import save_board, load_json

MAX_INPUT_BYTES = 256 * 1024 * 1024


def load_board(
    filename: str | Path,
    *,
    native_brd=True,
    progress=None,
    cancelled=None,
    refresh=False,
) -> Board:
    path = Path(filename).resolve()
    if cancelled and cancelled():
        raise ImportCancelled("已取消读取")
    if not path.is_file():
        raise BoardError(f"文件不存在：{path}")
    if path.stat().st_size > MAX_INPUT_BYTES:
        raise BoardError("单文件大小限制为 256 MB")
    with path.open("rb") as stream:
        header = stream.read(1024)
    if header.startswith(b"\xef\xbb\xbf"):
        header = header[3:]
    header = header.lstrip(b" \t\r\n")
    if not header:
        raise BoardError("文件为空，无法识别 PCB 格式；请检查文件是否损坏。")
    if header.startswith((b"<?xml", b"<eagle", b"PCBNEW-BOARD", b"$PCBNEW-BOARD")):
        raise BoardError("识别到 EAGLE 或旧 KiCad 文件，当前尚未实现其导入。")
    if path.suffix.lower() == ".brd" and not header.startswith((b"{", b"(kicad_pcb")):
        if native_brd:
            from ..importers.allegro import load_allegro

            return load_allegro(path, progress, cancelled, refresh)
        sidecar = Path(str(path) + ".pcb.json")
        if sidecar.is_file():
            board = load_board(sidecar)
            board.warnings.append("使用旁路导出数据；不会验证它是否与原 BRD 同步。")
            board.source = f"{path} → {sidecar.name}"
            return board
        raise CadenceExportRequired(path)
    if header.startswith(b"(kicad_pcb"):
        from ..importers.kicad import load_kicad

        return load_kicad(path)
    if header.startswith(b"{"):
        return load_json(path)
    if path.suffix.lower() == ".kicad_pcb":
        raise BoardError("无法识别 KiCad PCB 内容；文件可能损坏或格式不受支持。")
    if path.suffix.lower() == ".json":
        raise BoardError("无法识别 ViewBRD JSON 内容；文件可能损坏或格式不受支持。")
    raise BoardError(
        "不支持的文件格式：支持原生 Allegro BRD、ViewBRD JSON、KiCad PCB。"
    )


__all__ = ["load_board", "save_board"]
