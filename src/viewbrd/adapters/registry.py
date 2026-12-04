"""Explicit adapter registration permits alternate implementations without UI changes."""

import hashlib
from pathlib import Path
from typing import Protocol

from ..design.document import DesignDocument
from ..domain.errors import BoardError
from ..services.board_io import load_board
from .project import ProjectAdapter, atomic_json


class DocumentImporter(Protocol):
    id: str

    def accepts(self, path) -> bool: ...
    def load(self, path, **kwargs) -> DesignDocument: ...


class DocumentExporter(Protocol):
    id: str

    def save(self, document: DesignDocument, path) -> None: ...


class GeometryImporter:
    id = "standalone-geometry"

    def accepts(self, path):
        return Path(path).suffix.lower() in (".brd", ".kicad_pcb", ".json")

    def load(self, path, **kwargs):
        path = Path(path).resolve()
        if path.stat().st_size > 256 * 1024 * 1024:
            raise BoardError("输入文件超过 256 MB")
        before = hashlib.sha256(path.read_bytes()).hexdigest()
        board = load_board(path, **kwargs)
        if hashlib.sha256(path.read_bytes()).hexdigest() != before:
            raise BoardError("读取期间源文件变化，请重新导入")
        return DesignDocument(
            board, source_path=str(path), source_sha256=before, adapter=self.id
        )


class ChangeSetExporter:
    id = "change-set"

    def save(self, document, path):
        from dataclasses import asdict

        if not str(path).lower().endswith(".changes.json"):
            raise BoardError("修改集必须保存为 .changes.json，不是原生 BRD")
        document.validate()
        atomic_json(
            path,
            {
                "schema": "evan-layout-changes-2",
                "source_path": document.source_path,
                "source_sha256": document.source_sha256,
                "placements": [asdict(p) for p in document.placements.values()],
                "routes": [asdict(o) for o in document.routes.values()],
                "shapes": [asdict(o) for o in document.shapes.values()],
                "overrides": [asdict(o) for o in document.overrides.values()],
                "vias": [asdict(v) for v in document.vias.values()],
                "executable": False,
                "note": "For adapter development only; no native BRD writer supplied",
            },
        )


class AdapterRegistry:
    def __init__(self):
        self.importers = []
        self.exporters = {}

    def register_importer(self, adapter):
        self.importers = [item for item in self.importers if item.id != adapter.id]
        self.importers.insert(0, adapter)

    def register_exporter(self, adapter):
        self.exporters[adapter.id] = adapter

    def load(self, path, **kwargs):
        path = Path(path)
        if not path.is_file() or path.stat().st_size > 256 * 1024 * 1024:
            raise BoardError("文件不存在或超过 256 MB")
        for adapter in self.importers:
            if adapter.accepts(path):
                return adapter.load(path, **kwargs)
        raise BoardError("没有支持此文件的编辑导入适配器")

    def save(self, adapter_id, document, path):
        if adapter_id not in self.exporters:
            raise BoardError("未注册此导出适配器；当前不支持原生 BRD 写回")
        if (
            document.source_path
            and Path(path).resolve() == Path(document.source_path).resolve()
        ):
            raise BoardError("不能覆盖原始导入文件，请另存工程或修改集")
        self.exporters[adapter_id].save(document, path)


def default_registry():
    registry = AdapterRegistry()
    project = ProjectAdapter()
    registry.register_importer(project)
    registry.register_importer(GeometryImporter())
    registry.register_exporter(project)
    registry.register_exporter(ChangeSetExporter())
    return registry
