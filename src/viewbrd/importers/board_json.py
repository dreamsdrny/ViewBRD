"""ViewBRD JSON validation/serialization. Format dispatch is a service."""

from __future__ import annotations

import json
import math
from pathlib import Path

from ..domain.model import Board, Entity, Layer
from ..domain.errors import BoardError

SCHEMA = "viewbrd-1"
KINDS = {"outline", "polygon", "track", "pad", "via", "component", "silk", "text"}
MAX_OBJECTS = 1_000_000
MAX_TOTAL_POINTS = 5_000_000


def _number(value, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        raise BoardError(f"{label} 必须是数字")
    result = float(value)
    if not math.isfinite(result) or abs(result) > 1_000_000:
        raise BoardError(f"{label} 超出有效范围")
    return result


def _points(value, label: str):
    if not isinstance(value, list):
        raise BoardError(f"{label} 必须是坐标数组")
    result = []
    for point in value:
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise BoardError(f"{label} 包含无效坐标")
        result.append((_number(point[0], label), _number(point[1], label)))
    return result


def board_from_dict(data: dict) -> Board:
    if not isinstance(data, dict) or data.get("schema") != SCHEMA:
        raise BoardError(f"不支持的数据格式，需要 schema={SCHEMA}")
    if data.get("units") != "mm":
        raise BoardError("数据必须使用 mm；导出时请转换单位")
    layers, objects = [], []
    layer_ids, object_ids = set(), set()
    if not isinstance(data.get("layers"), list) or not isinstance(
        data.get("objects"), list
    ):
        raise BoardError("layers 和 objects 必须是数组")
    if len(data["objects"]) > MAX_OBJECTS or len(data["layers"]) > 4096:
        raise BoardError("模型对象/图层数量超过安全限制")
    point_budget = 0
    for item in data.get("layers", []):
        if not isinstance(item, dict):
            raise BoardError("无效图层")
        lid = str(item.get("id", ""))
        color = str(item.get("color", "#58a6ff"))
        if not lid or lid in layer_ids:
            raise BoardError(f"图层 ID 为空或重复：{lid}")
        if len(color) != 7 or not color.startswith("#"):
            raise BoardError(f"无效颜色：{color}")
        try:
            int(color[1:], 16)
        except ValueError as exc:
            raise BoardError(f"无效颜色：{color}") from exc
        layer_ids.add(lid)
        layers.append(
            Layer(
                lid,
                str(item.get("name", lid)),
                color,
                str(item.get("kind", "copper")),
                bool(item.get("visible", True)),
                str(item.get("role", "")),
            )
        )
    if not layers:
        raise BoardError("缺少图层")
    for item in data.get("objects", []):
        if not isinstance(item, dict):
            raise BoardError("无效对象")
        oid, kind, layer = str(item.get("id", "")), item.get("kind"), item.get("layer")
        if not oid or oid in object_ids:
            raise BoardError(f"对象 ID 为空或重复：{oid}")
        if kind not in KINDS or layer not in layer_ids:
            raise BoardError(f"对象 {oid} 的类型或图层无效")
        object_ids.add(oid)
        if not isinstance(item.get("points", []), list) or not isinstance(
            item.get("holes", []), list
        ):
            raise BoardError(f"对象 {oid} 几何必须为数组")
        if any(not isinstance(ring, list) for ring in item.get("holes", [])):
            raise BoardError(f"对象 {oid} 孔洞必须为数组")
        point_budget += len(item.get("points", [])) + sum(
            len(ring) for ring in item.get("holes", [])
        )
        if point_budget > MAX_TOTAL_POINTS:
            raise BoardError("模型总顶点数超过安全限制")
        numbers = {
            key: _number(item.get(key, 0), f"{oid}.{key}")
            for key in ("x", "y", "width", "height", "rotation", "drill")
        }
        if any(numbers[k] < 0 for k in ("width", "height", "drill")):
            raise BoardError(f"对象 {oid} 尺寸不能为负")
        points = _points(item.get("points", []), f"{oid}.points")
        if not isinstance(item.get("holes", []), list):
            raise BoardError(f"对象 {oid} holes 必须是数组")
        holes = [_points(ring, f"{oid}.holes") for ring in item.get("holes", [])]
        if kind in ("track", "outline", "silk") and len(points) < 2:
            raise BoardError(f"对象 {oid} 缺少线段坐标")
        if kind == "polygon" and len(points) < 3:
            raise BoardError(f"对象 {oid} 缺少多边形坐标")
        if any(len(ring) < 3 for ring in holes):
            raise BoardError(f"对象 {oid} 的孔洞轮廓无效")
        if kind in ("pad", "via", "component") and not points and numbers["width"] <= 0:
            raise BoardError(f"对象 {oid} 缺少尺寸")
        if item.get("shape", "rect") not in ("rect", "circle", "oval"):
            raise BoardError(f"对象 {oid} 的焊盘形状不支持，请导出 points 轮廓")
        properties = item.get("properties", {})
        if not isinstance(properties, dict):
            raise BoardError(f"对象 {oid} properties 必须是对象")
        objects.append(
            Entity(
                oid,
                kind,
                layer,
                **numbers,
                points=points,
                holes=holes,
                **{
                    k: str(item.get(k, ""))
                    for k in ("net", "refdes", "pin", "package", "text")
                },
                shape=item.get("shape", "rect"),
                properties=properties,
            )
        )
    if not objects:
        raise BoardError("文件没有可显示的 PCB 对象")
    warnings = data.get("warnings", [])
    if not isinstance(warnings, list):
        raise BoardError("warnings 必须是数组")
    report = data.get("import_report", {})
    if not isinstance(report, dict):
        raise BoardError("import_report 必须是对象")
    for field in ("raw_blocks", "parser_blocks_total", "represented_source_blocks"):
        if (
            field in report
            and report[field] is not None
            and (type(report[field]) is not int or report[field] < 0)
        ):
            raise BoardError(f"导入报告 {field} 计数无效")
    for field in ("origin", "status"):
        if field in report and not isinstance(report[field], str):
            raise BoardError(f"导入报告 {field} 必须为字符串")
    if not isinstance(report.get("negative_layers", []), list) or any(
        not isinstance(v, str) for v in report.get("negative_layers", [])
    ):
        raise BoardError("negative_layers 必须是图层名称数组")
    if not isinstance(report.get("issues", []), list) or any(
        not isinstance(v, dict)
        or not isinstance(v.get("message"), str)
        or type(v.get("count")) is not int
        or v.get("count", 0) < 0
        for v in report.get("issues", [])
    ):
        raise BoardError("导入报告事件格式无效")
    if not isinstance(report.get("limitations", []), list) or any(
        not isinstance(v, str) for v in report.get("limitations", [])
    ):
        raise BoardError("导入报告限制说明格式无效")
    return Board(
        str(data.get("name", "Untitled")),
        layers,
        objects,
        str(data.get("source", "")),
        [str(w) for w in warnings],
        report,
    )


def load_json(path: Path) -> Board:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        board = board_from_dict(data)
    except (
        json.JSONDecodeError,
        UnicodeError,
        TypeError,
        KeyError,
        RecursionError,
    ) as exc:
        raise BoardError(f"PCB 数据格式错误：{exc}") from exc
    board.source = str(path)
    return board


def board_to_dict(board: Board) -> dict:
    from dataclasses import asdict

    return {
        "schema": SCHEMA,
        "units": "mm",
        "name": board.name,
        "source": board.source,
        "warnings": board.warnings,
        "import_report": board.import_report,
        "layers": [asdict(layer) for layer in board.layers],
        "objects": [asdict(obj) for obj in board.objects],
    }


def save_board(board: Board, filename: str | Path) -> None:
    path = Path(filename)
    if path.suffix.lower() != ".json":
        raise BoardError(
            "查看数据只能保存为 .json / .pcb.json，不能覆盖原始 .brd 或 .kicad_pcb。"
        )
    data = board_to_dict(board)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
