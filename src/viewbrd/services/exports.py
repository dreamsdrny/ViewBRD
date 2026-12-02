"""Read-only inspection exports; UTF-8 BOM and spreadsheet-formula protection."""

from dataclasses import asdict
from pathlib import Path
import csv
import json
import os
import tempfile

from ..domain.errors import BoardError
from ..domain.model import Board
from .quality import quality_report


def safe_cell(value):
    text = str(value) if value is not None else ""
    if isinstance(value, str) and text.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + text
    return value


def write_csv(path, fields, rows):
    target = Path(path)
    if target.suffix.lower() != ".csv":
        raise BoardError("表格只允许保存为 .csv，不覆盖 BRD/PCB 原文件。")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8-sig",
            newline="",
            dir=target.parent,
            delete=False,
            suffix=".tmp",
        ) as stream:
            temporary = Path(stream.name)
            writer = csv.DictWriter(stream, fieldnames=fields)
            writer.writeheader()
            for row in rows:
                writer.writerow(
                    {field: safe_cell(row.get(field, "")) for field in fields}
                )
        os.replace(temporary, target)
    finally:
        if temporary and temporary.exists():
            temporary.unlink()


def export_components(board: Board, path):
    fields = [
        "object_id",
        "refdes",
        "package",
        "layer",
        "x_mm",
        "y_mm",
        "rotation_deg",
        "notes",
    ]
    write_csv(
        path,
        fields,
        (
            {
                "object_id": o.id,
                "refdes": o.refdes,
                "package": o.package,
                "layer": o.layer,
                "x_mm": o.x,
                "y_mm": o.y,
                "rotation_deg": o.rotation,
                "notes": "查看数据，非完整制造 BOM；"
                + str(o.properties.get("body", "")),
            }
            for o in board.components
        ),
    )


def export_net_objects(board: Board, path, net=""):
    fields = [
        "object_id",
        "kind",
        "layer",
        "net",
        "refdes",
        "pin",
        "x_mm",
        "y_mm",
        "width_mm",
        "height_mm",
        "drill_mm",
        "notes",
    ]
    write_csv(
        path,
        fields,
        (
            {
                "object_id": o.id,
                "kind": o.kind,
                "layer": o.layer,
                "net": o.net,
                "refdes": o.refdes,
                "pin": o.pin,
                "x_mm": o.x,
                "y_mm": o.y,
                "width_mm": o.width,
                "height_mm": o.height,
                "drill_mm": o.drill,
                "notes": "x/y 为导入参考点；轨迹坐标请看 PCB JSON；隐藏层也包含",
            }
            for o in board.objects
            if o.net and (not net or o.net == net)
        ),
    )


def export_measurements(measurements, path):
    fields = [
        "first_id",
        "second_id",
        "first_layer",
        "second_layer",
        "first_net",
        "second_net",
        "distance_mm",
        "first_x_mm",
        "first_y_mm",
        "second_x_mm",
        "second_y_mm",
        "method",
        "notes",
    ]

    def rows():
        for result in measurements:
            row = asdict(result)
            row.update(
                first_x_mm=result.first_point[0],
                first_y_mm=result.first_point[1],
                second_x_mm=result.second_point[0],
                second_y_mm=result.second_point[1],
                notes=" | ".join(result.notes),
            )
            yield row

    write_csv(path, fields, rows())


def export_quality(board: Board, path):
    target = Path(path)
    if target.suffix.lower() != ".json":
        raise BoardError("质量报告只允许保存为 .json")
    target.write_text(
        json.dumps(quality_report(board), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
