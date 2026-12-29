"""Self-contained editable project. Never writes a native BRD or executes scripts."""

from dataclasses import asdict
import json
import os
from pathlib import Path
import tempfile

from ..design.document import DesignDocument, Placement
from ..design.features import Via
from ..domain.errors import BoardError
from ..domain.limits import MAX_INPUT_BYTES
from ..importers.board_json import board_from_dict, board_to_dict

SCHEMA = "evan-layout-2"
MAX_PROJECT_BYTES = MAX_INPUT_BYTES


def atomic_json(path, data):
    target = Path(path)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=target.parent, suffix=".tmp", delete=False
        ) as stream:
            temporary = Path(stream.name)
            json.dump(data, stream, ensure_ascii=False, allow_nan=False)
        os.replace(temporary, target)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()


class ProjectAdapter:
    id = "evan-project"

    def accepts(self, path):
        return Path(path).suffix.lower() == ".evpcb"

    def load(self, path, **kwargs):
        path = Path(path)
        if path.stat().st_size > MAX_PROJECT_BYTES:
            raise BoardError("工程文件超过 2 GB")
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if (
                not isinstance(data, dict)
                or data.get("schema") not in (SCHEMA, "evan-layout-1")
                or data.get("units") != "mm"
            ):
                raise BoardError("不支持的布局工程版本")
            if data["schema"] == SCHEMA and any(
                field not in data for field in ("shapes", "overrides", "vias")
            ):
                raise BoardError(
                    "v2 工程缺少开窗/铜区/过孔记录，不使用空值掩盖数据丢失"
                )
            source = data.get("source", {})
            if not isinstance(source, dict) or any(
                not isinstance(source.get(k, ""), str)
                for k in ("path", "sha256", "adapter")
            ):
                raise BoardError("工程来源记录无效")
            document = DesignDocument(
                board_from_dict(data["base"]),
                source_path=source.get("path", ""),
                source_sha256=source.get("sha256", ""),
                adapter=source.get("adapter", ""),
            )
            entries = data["placements"]
            if not isinstance(entries, list) or len(entries) != len(
                document.placements
            ):
                raise BoardError("工程元件数量不一致")
            poses = {}
            for entry in entries:
                pose = Placement(**entry)
                if pose.id in poses:
                    raise BoardError("工程元件 ID 重复")
                poses[pose.id] = pose
            routes = data.get("routes", [])
            if not isinstance(routes, list) or len(routes) > 100_000:
                raise BoardError("工程新增走线记录无效")
            entities = []
            if routes:
                model = board_to_dict(document.base_board())
                model["objects"] = routes
                entities = board_from_dict(model).objects
            shapes = {}
            overrides = {}
            # New feature records are optional only for the old schema.
            from ..design.features import mask_layer

            for field, result in (("shapes", shapes), ("overrides", overrides)):
                records = data.get(field, [])
                if not isinstance(records, list) or len(records) > 100_000:
                    raise BoardError("图形记录数量无效")
                if records:
                    model = board_to_dict(document.base_board())
                    ids = {item["id"] for item in model["layers"]}
                    for side in ("top", "bottom"):
                        layer = mask_layer(document._base, side)
                        if layer.id not in ids:
                            model["layers"].append(asdict(layer))
                            ids.add(layer.id)
                    model["objects"] = records
                    result.update((o.id, o) for o in board_from_dict(model).objects)
            vias = {}
            records = data.get("vias", [])
            if not isinstance(records, list) or len(records) > 100_000:
                raise BoardError("过孔记录数量无效")
            for record in records:
                via = Via(**record)
                if via.id in vias:
                    raise BoardError("过孔 ID 重复")
                vias[via.id] = via
            return document.with_changes(
                placements=poses,
                routes={o.id: o for o in entities},
                shapes=shapes,
                overrides=overrides,
                vias=vias,
            )
        except (ValueError, TypeError, KeyError, RecursionError, OverflowError) as exc:
            if isinstance(exc, BoardError):
                raise
            raise BoardError(f"布局工程数据错误：{exc}") from exc

    def save(self, document, path):
        if not self.accepts(path):
            raise BoardError("布局工程只能保存为 .evpcb，不能覆盖 BRD / KiCad 原文件")
        document.validate()
        # Validate transformed contours as well as placement metadata before writing.
        board_from_dict(board_to_dict(document.to_board()))
        atomic_json(
            path,
            {
                "schema": SCHEMA,
                "units": "mm",
                "base": board_to_dict(document.base_board()),
                "placements": [asdict(p) for p in document.placements.values()],
                "routes": [asdict(o) for o in document.routes.values()],
                "shapes": [asdict(o) for o in document.shapes.values()],
                "overrides": [asdict(o) for o in document.overrides.values()],
                "vias": [asdict(v) for v in document.vias.values()],
                "source": {
                    "path": document.source_path,
                    "sha256": document.source_sha256,
                    "adapter": document.adapter,
                },
                "limitations": [
                    "Imported 2D geometry; not a native BRD database",
                    "Tracks/fills are not rerouted or refilled after placement",
                    "No DRC signoff",
                ],
            },
        )
