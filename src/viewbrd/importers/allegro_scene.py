"""Streaming reader for the native "viewbrd-scene-1" binary geometry stream.

The C++ bridge converts the parsed Allegro database directly to millimetre
geometry and writes compact binary records. This reader builds the Board one
entity at a time, so a multi-GB board never materialises a giant JSON/dict tree
in Python memory (the old raw-protocol path peaked at many times the file size).
"""

from __future__ import annotations

import json
import math
import struct

from ..domain.errors import BoardError, ImportCancelled
from ..domain.model import Board, Entity, Layer
from .allegro_geometry import build_warnings_report

MAGIC = b"VBSCENE1"
KINDS = ("polygon", "component", "track", "silk", "outline", "pad", "via", "text")
SHAPES = ("rect", "circle", "oval")
MAX_OBJECTS = 1_000_000
MAX_TOTAL_POINTS = 5_000_000

_U32 = struct.Struct("<I")
_I32 = struct.Struct("<i")
_F64 = struct.Struct("<d")
_I64 = struct.Struct("<q")


class _Reader:
    def __init__(self, stream):
        self.stream = stream

    def read(self, n):
        data = self.stream.read(n)
        if len(data) != n:
            raise BoardError("原生场景数据截断，文件可能损坏")
        return data

    def u32(self):
        return _U32.unpack(self.read(4))[0]

    def i32(self):
        return _I32.unpack(self.read(4))[0]

    def f64(self):
        return _F64.unpack(self.read(8))[0]

    def i64(self):
        return _I64.unpack(self.read(8))[0]

    def u8(self):
        return self.read(1)[0]

    def string(self):
        return self.read(self.u32()).decode("utf-8")

    def points(self):
        count = self.u32()
        return [(self.f64(), self.f64()) for _ in range(count)]


def _number(value, label):
    if not math.isfinite(value) or abs(value) > 1_000_000:
        raise BoardError(f"{label} 超出有效范围")
    return value


def read_scene(stream, cancelled=None) -> Board:
    """Build a Board from a binary scene stream, one record at a time."""
    check = cancelled or (lambda: False)
    reader = _Reader(stream)
    if reader.read(8) != MAGIC:
        raise BoardError("原生场景协议不匹配，请重新构建内置解析器")
    if reader.u32() != 1:
        raise BoardError("原生场景版本不受支持")
    header = json.loads(reader.read(reader.u32()).decode("utf-8"))
    if header.get("schema") != "viewbrd-scene-1" or header.get("units") != "mm":
        raise BoardError("原生场景协议不匹配")

    layers = []
    layer_ids = set()
    for item in header["layers"]:
        lid = str(item["id"])
        if not lid or lid in layer_ids:
            raise BoardError(f"图层 ID 为空或重复：{lid}")
        layer_ids.add(lid)
        layers.append(Layer(lid, str(item.get("name", lid)), str(item["color"]),
                            str(item.get("kind", "copper")), bool(item.get("visible", True)),
                            str(item.get("role", ""))))
    if not layers:
        raise BoardError("缺少图层")
    nets = header.get("nets", [])

    count = reader.u32()
    if count > MAX_OBJECTS:
        raise BoardError("模型对象数量超过安全限制")
    objects = []
    point_budget = 0
    source_keys = set()
    for index in range(count):
        if index % 2000 == 0 and check():
            raise ImportCancelled("已取消场景读取")
        reader.u32()  # payload length (records are self-delimiting by fields)
        kind_code = reader.u8()
        if kind_code >= len(KINDS):
            raise BoardError("原生对象类型无效")
        kind = KINDS[kind_code]
        layer_index = reader.u32()
        if layer_index >= len(layers):
            raise BoardError("原生对象图层无效")
        layer = layers[layer_index].id
        net_index = reader.i32()
        net = nets[net_index] if 0 <= net_index < len(nets) else ""
        shape = SHAPES[reader.u8()]
        x, y, width, height, rotation, drill = (reader.f64() for _ in range(6))
        for label, value in (("x", x), ("y", y), ("width", width), ("height", height),
                             ("rotation", rotation), ("drill", drill)):
            _number(value, label)
        if width < 0 or height < 0 or drill < 0:
            raise BoardError("对象尺寸不能为负")
        refdes, pin, package, text = reader.string(), reader.string(), reader.string(), reader.string()
        properties = {}
        for _ in range(reader.u32()):
            key = reader.string()
            vtype = reader.u8()
            if vtype == 0:
                value = reader.string()
            elif vtype == 1:
                value = reader.i64()
            elif vtype == 2:
                value = bool(reader.u8())
            elif vtype == 3:
                value = reader.f64()
            else:
                raise BoardError("原生对象属性类型无效")
            properties[key] = value
        points = reader.points()
        holes = [reader.points() for _ in range(reader.u32())]
        point_budget += len(points) + sum(len(ring) for ring in holes)
        if point_budget > MAX_TOTAL_POINTS:
            raise BoardError("模型总顶点数超过安全限制")
        for px, py in points:
            _number(px, "points"); _number(py, "points")
        if kind in ("track", "outline", "silk") and len(points) < 2:
            raise BoardError("对象缺少线段坐标")
        if kind == "polygon" and len(points) < 3:
            raise BoardError("对象缺少多边形坐标")
        if any(len(ring) < 3 for ring in holes):
            raise BoardError("对象的孔洞轮廓无效")
        if kind in ("pad", "via", "component") and not points and width <= 0:
            raise BoardError("对象缺少尺寸")
        if isinstance(properties.get("source_key"), int):
            source_keys.add(properties["source_key"])
        objects.append(Entity(f"brd-{index + 1}", kind, layer, net=net, points=points,
                              holes=holes, x=x, y=y, width=width, height=height,
                              rotation=rotation, shape=shape, drill=drill, refdes=refdes,
                              pin=pin, package=package, text=text, properties=properties))
    if not objects:
        raise BoardError("文件没有可显示的 PCB 对象")

    notes = {message: n for message, n in header.get("notes", [])}
    warnings, report = build_warnings_report(
        notes, header.get("negative_layers", []), header.get("raw_blocks"),
        header.get("parser_blocks_total"), header.get("raw_by_type", {}), len(source_keys),
        header.get("coordinate_resolution_mm"),
    )
    return Board(str(header.get("name", "Allegro")), layers, objects, "", warnings, report)


def read_scene_file(path, cancelled=None) -> Board:
    with open(path, "rb") as stream:
        return read_scene(stream, cancelled)