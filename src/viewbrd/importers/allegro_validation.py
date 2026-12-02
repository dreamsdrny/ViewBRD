"""Validate the raw bridge contract before allocation/traversal of geometry."""

import math

from ..domain.errors import BoardError

MAX_BLOCKS = 1_000_000
MAX_COMPONENTS = 50_000


def validate_raw(raw):
    if not isinstance(raw, dict) or raw.get("schema") != "viewbrd-allegro-raw-1":
        raise BoardError("独立解析器协议不匹配")
    if type(raw.get("divisor")) is not int or raw["divisor"] <= 0:
        raise BoardError("BRD 单位除数无效")
    if type(raw.get("units")) is not int or raw["units"] not in range(1, 6):
        raise BoardError("未知 BRD 单位")
    if not isinstance(raw.get("blocks"), list) or len(raw["blocks"]) > MAX_BLOCKS:
        raise BoardError("BRD 原始对象数量无效或超过安全限制")
    if not isinstance(raw.get("strings"), dict) or len(raw["strings"]) > MAX_BLOCKS:
        raise BoardError("BRD 字符表无效")
    if not isinstance(raw.get("layer_map"), list) or len(raw["layer_map"]) > 256:
        raise BoardError("BRD 图层表无效")
    seen = set()
    layer_classes = set()

    def integer(value, label, maximum=0xFFFFFFFF):
        if type(value) is not int or not 0 <= value <= maximum:
            raise BoardError(f"BRD {label} 整数无效")

    def number(value, label):
        if (
            type(value) not in (int, float)
            or not math.isfinite(value)
            or abs(value) > 1e15
        ):
            raise BoardError(f"BRD {label} 数字无效")

    for key, text in raw["strings"].items():
        if (
            not isinstance(key, str)
            or not key.isdecimal()
            or not isinstance(text, str)
            or len(text) > 1_000_000
        ):
            raise BoardError("BRD 字符项无效或过长")
    for entry in raw["layer_map"]:
        if not isinstance(entry, dict):
            raise BoardError("BRD 图层记录无效")
        integer(entry.get("class"), "class", 255)
        if entry["class"] in layer_classes:
            raise BoardError("BRD 图层类重复")
        layer_classes.add(entry["class"])
        if not isinstance(entry.get("entries"), list) or len(entry["entries"]) > 256:
            raise BoardError("BRD 子层数量无效")
        for layer in entry["entries"]:
            if not isinstance(layer, dict) or not isinstance(layer.get("name"), str):
                raise BoardError("BRD 图层名称无效")
    refs = (
        "next",
        "parent",
        "assignment",
        "pad",
        "padstack",
        "segments",
        "holes",
        "table",
        "instance",
        "ref",
        "name",
        "refdes",
        "graphic",
        "graphics",
        "pads",
        "text",
        "net",
        "item",
    )
    for item in raw["blocks"]:
        if not isinstance(item, dict):
            raise BoardError("BRD 原始对象不是字典")
        integer(item.get("type"), "type", 255)
        integer(item.get("key"), "key")
        key = item["key"]
        if key and key in seen:
            raise BoardError(f"BRD 重复对象键 0x{key:x}")
        if key:
            seen.add(key)
        for field in refs:
            if field in item:
                integer(item[field], field)
        for field in ("definition_code", "definition_count"):
            if field in item:
                integer(item[field], field)
        if "ptrs" in item:
            if not isinstance(item["ptrs"], list) or len(item["ptrs"]) > MAX_BLOCKS:
                raise BoardError("BRD 引用表无效或过大")
            for pointer in item["ptrs"]:
                integer(pointer, "pointer")
        if "layer" in item:
            if not isinstance(item["layer"], list) or len(item["layer"]) != 2:
                raise BoardError("BRD 对象层无效")
            for value in item["layer"]:
                integer(value, "layer", 255)
        for field in ("x", "y", "width", "radius", "rotation"):
            if field in item:
                number(item[field], field)
        for field, length in (
            ("start", 2),
            ("end", 2),
            ("center", 2),
            ("coords", 4),
            ("slot", 2),
        ):
            if field in item:
                values = item[field]
                if not isinstance(values, list) or len(values) != length:
                    raise BoardError(f"BRD {field} 坐标无效")
                for value in values:
                    number(value, field)
        if "components" in item:
            comps = item["components"]
            if not isinstance(comps, list) or len(comps) > MAX_COMPONENTS:
                raise BoardError("padstack 表过大")
            for comp in comps:
                if not isinstance(comp, dict):
                    raise BoardError("padstack 项无效")
                integer(comp.get("type"), "pad type", 255)
                for field in ("w", "h", "x", "y", "z"):
                    number(comp.get(field), field)
            for field in ("fixed", "stride", "layer_count", "start_layer"):
                integer(item.get(field), field, MAX_COMPONENTS)
            if item["stride"] < 3 or item["fixed"] + item["stride"] * item[
                "layer_count"
            ] > len(comps):
                raise BoardError("BRD padstack 表范围无效")
    # References are not all mandatory: list terminators live in the header,
    # library data may be deliberately absent. Per-type traversal reports loss.
