"""Experimental, preservation-based Allegro 17.x binary edit writer.

Not a reconstruction from viewer JSON: original bytes/unknown records survive.
Supports placed copper polygon replacement/addition and physical vias using an
EXISTING exact round padstack. No EDA program or licence is invoked. Database
compatibility with external editors is NOT established by our parser roundtrip.
"""

from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import tempfile

from ..domain.errors import BoardError, ImportCancelled
from ..domain.limits import MAX_INPUT_BYTES, MAX_RAW_BYTES
from ..importers.allegro import parser_path, parser_timeout_seconds
from ..importers.allegro_geometry import convert_raw, decode_bytes
from ..design.features import check_polygon
from shapely.geometry import Polygon

SUPPORTED_MAGIC = {0x00140400, 0x00140500, 0x00140600, 0x00140700, 0x00140900, 0x00140902, 0x00140E00, 0x00141500, 0x00141502}


def parse_bytes(source, work, stem, cancelled=None):
    check = cancelled or (lambda: False)
    if check():
        raise ImportCancelled("已取消 BRD 保存")
    input_path, output_path = work / (stem + ".bin"), work / (stem + ".raw")
    input_path.write_bytes(source)
    with input_path.open("rb") as stdin, output_path.open("wb") as stdout, (work / (stem + ".log")).open("wb") as stderr:
        process = subprocess.Popen([str(parser_path()), "-", "-", "--write-map"], stdin=stdin, stdout=stdout, stderr=stderr,
                                   cwd=work, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        import time

        start = time.monotonic()
        timeout = parser_timeout_seconds(len(source))
        try:
            while process.poll() is None:
                if check():
                    raise ImportCancelled("已取消原生 BRD 写入验证")
                if time.monotonic() - start > timeout:
                    raise BoardError("BRD 解析验证超时，未发布输出")
                time.sleep(.02)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    if process.returncode:
        message = (work / (stem + ".log")).read_text(encoding="utf-8", errors="replace")[-2000:]
        raise BoardError("独立 BRD 解析/字节映射失败，请更新内置解析器；未调用外部软件。\n" + message)
    if output_path.stat().st_size > MAX_RAW_BYTES:
        raise BoardError("原始协议超过内存安全预算，停止保存")
    raw = json.loads(output_path.read_text(encoding="utf-8"))
    if "write_map" not in raw:
        raise BoardError("内置解析器不提供写入映射，请重新构建")
    return raw


class BinaryEdits:
    """Only explicit field patches plus new typed records; no offset relocation."""

    def __init__(self, source, raw):
        self.original = bytes(source)
        self.data = bytearray(source)
        self.raw = raw
        self.blocks = {b["key"]: b for b in raw["blocks"]}
        self.locations = {b["key"]: b for b in raw["write_map"] if b["key"]}
        self.allowed = set()
        self.new_records = []
        self.new_raw = []
        self.next_key = max([struct.unpack_from("<I", source, 0x138)[0], *self.locations]) + 1
        self.scale = {1: .0254, 2: 25.4, 3: 1., 4: 10., 5: .001}[raw["units"]] / raw["divisor"]
        self.copper = next(e["entries"] for e in raw["layer_map"] if e["class"] == 6)
        self.layers = ["ETCH/" + decode_bytes(e["name"]) for e in self.copper]
        self.negative = {self.layers[i] for i, e in enumerate(self.copper) if e.get("flags", 0) & 0x100}
        self.strings = {int(k): decode_bytes(v) for k, v in raw["strings"].items()}
        # Unknown trailer records after the parsed stream must not be displaced.
        # Append only if last parsed record ends at EOF and source is word aligned.
        if len(source) % 4 or not raw["write_map"] or raw["write_map"][-1]["end"] != len(source):
            raise BoardError("原始对象流布局不满足独立追加写入条件")
        for record in raw["write_map"]:
            start, end = record["offset"], record["end"]
            if not 0 <= start < end <= len(source) or start % 4 or source[start] != record["type"]:
                raise BoardError("对象字节映射无效，拒绝猜测写入")
        if any(a["end"] != b["offset"] for a, b in zip(raw["write_map"], raw["write_map"][1:])):
            raise BoardError("原生对象字节映射不连续，拒绝追加写入")
        self.via_templates = []

    def key(self):
        value = self.next_key
        self.next_key += 1
        if value >= 0xFFFFFF00:
            raise BoardError("对象 ID 空间不足")
        return value

    def patch(self, offset, data):
        if not 0 <= offset <= len(self.original) - len(data):
            raise BoardError("原生记录写入越界")
        self.data[offset:offset + len(data)] = data
        self.allowed.update(range(offset, offset + len(data)))

    def u32(self, offset, value):
        self.patch(offset, struct.pack("<I", value))

    def loc(self, key, typ, size=None):
        item = self.locations.get(key)
        if item is None or item["type"] != typ:
            raise BoardError(f"原生来源记录 {key} 类型不符")
        if size is not None and item["end"] - item["offset"] != size:
            raise BoardError(f"原生 0x{typ:02x} 记录长度不受支持")
        if typ in (0x1b, 0x28, 0x33) and struct.unpack_from("<I", self.original, item["offset"] + 4)[0] != key:
            raise BoardError("来源记录 ID 与原始字节不一致")
        return item["offset"]

    def integer(self, value):
        if type(value) not in (float, int) or not math.isfinite(value):
            raise BoardError("坐标必须是有限数字")
        integer = round(value / self.scale)
        if not -0x7FFFFFFF <= integer <= 0x7FFFFFFF:
            raise BoardError("坐标超出 BRD 整数单位范围")
        if abs(integer * self.scale - value) > self.scale * .501:
            raise BoardError("BRD 单位量化误差超限")
        return integer

    def append(self, record):
        if len(record) % 4:
            raise BoardError("新记录未按四字节对齐")
        self.new_records.append(bytes(record))

    def assignment(self, net_name):
        nets = [b for b in self.blocks.values() if b["type"] == 0x1b and self.strings.get(b.get("name"), "") == net_name]
        if len(nets) != 1:
            raise BoardError("网络不存在或不唯一，不能原生保存：" + net_name)
        net = nets[0]
        offset = self.loc(net["key"], 0x1b, 60)
        first = struct.unpack_from("<I", self.data, offset + 28)[0]
        if first and first != net["key"] and self.blocks.get(first, {}).get("type") != 4 and first not in {b["key"] for b in self.new_raw}:
            raise BoardError("网络对象链入口不受支持")
        assignment = self.key()
        self.u32(offset + 28, assignment)
        return assignment, net["key"], first or net["key"]

    def attach(self, assignment, net, next_assignment, item):
        record = struct.pack("<5I", 4, assignment, next_assignment, net, item)
        if (self.raw["magic"] & 0xFFFFFF00) >= 0x00140900:
            record += struct.pack("<I", 0)
        self.append(record)
        self.new_raw.append({"type": 4, "key": assignment, "next": next_assignment, "net": net, "item": item})

    def ring(self, points, owner):
        pts = [(self.integer(x), self.integer(y)) for x, y in points]
        if pts and pts[-1] == pts[0]:
            pts = pts[:-1]
        if len(pts) < 3 or len(set(pts)) < 3:
            raise BoardError("量化后轮廓不足三个有效顶点")
        keys = [self.key() for p in pts]
        for i, ((x0, y0), (x1, y1)) in enumerate(zip(pts, pts[1:] + pts[:1])):
            if (x0, y0) == (x1, y1):
                raise BoardError("量化后出现零长度边，请调整顶点间距")
            typ = 0x15 if y0 == y1 else 0x17 if x0 == x1 else 0x16
            record = struct.pack("<7I4i", typ, keys[i], keys[i+1] if i+1 < len(keys) else owner, owner, 32, 0, 0, x0, y0, x1, y1)
            self.append(record)
        return keys[0]

    def copper_shape(self, obj, source_key=None):
        if obj.layer not in self.layers or obj.layer in self.negative or not obj.net:
            raise BoardError("只支持明确网络的正片铜层静态铜皮保存")
        check_polygon(obj.points, obj.holes)
        quantized_points = [(self.integer(x) * self.scale, self.integer(y) * self.scale) for x, y in obj.points]
        quantized_holes = [[(self.integer(x) * self.scale, self.integer(y) * self.scale) for x, y in ring] for ring in obj.holes]
        quantized = Polygon(quantized_points, quantized_holes)
        if not quantized.is_valid or quantized.is_empty or quantized.area <= 0:
            raise BoardError("铜皮按 BRD 单位量化后拓扑无效，不能保存")
        if source_key is not None:
            original = self.blocks.get(source_key, {})
            offset = self.loc(source_key, 0x28, 76)
            flags = struct.unpack_from("<I", self.original, offset + 20)[0]
            parents = {b["key"] for b in self.blocks.values() if b["type"] in (0x2b, 0x2d)}
            # 0x101 / boundary/table-associated fills are dynamic/generated; do
            # not silently replace a generated child and leave its parent stale.
            if flags != 1 or original.get("table") or original.get("parent") in parents or original.get("layer") != [6, self.layers.index(obj.layer)]:
                raise BoardError("该铜皮是动态/生成/封装铜或类型未知，不支持独立原生覆盖保存；原板不变")
            shape_key = source_key
            record = bytearray(self.original[offset:offset+76])
            expected_net = self.strings.get(self.blocks.get(self.blocks.get(original.get("parent"), {}).get("net"), {}).get("name"), "")
            if expected_net and expected_net != obj.net:
                raise BoardError("静态铜皮网络不一致，拒绝将原板对象改接其他网络")
        else:
            shape_key = self.key()
            record = bytearray(struct.pack("<19I", 0x28 | (6 << 16) | (self.layers.index(obj.layer) << 24), shape_key, 0, 0, 32, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0))
        first = self.ring(obj.points, shape_key)
        holes = [self.key() for ring in obj.holes]
        for index, ring in enumerate(obj.holes):
            hole_key = holes[index]
            segments = self.ring(ring, hole_key)
            self.append(struct.pack("<9I", 0x34 | (6 << 16) | (self.layers.index(obj.layer) << 24), hole_key,
                                    holes[index+1] if index+1 < len(holes) else shape_key, shape_key, 0, 0, segments, 0, 0))
        struct.pack_into("<II", record, 36, holes[0] if holes else 0, first)
        bounds = obj.bounds()
        struct.pack_into("<4i", record, 60, *(self.integer(v) for v in bounds))
        if source_key is not None:
            self.patch(offset + 36, record[36:44])
            self.patch(offset + 60, record[60:76])
        else:
            assignment, net, nxt = self.assignment(obj.net)
            struct.pack_into("<II", record, 8, assignment, assignment)
            self.attach(assignment, net, nxt, shape_key)
            self.append(record)

    def matching_stack(self, via):
        start = self.layers.index(via.start_layer)
        count = self.layers.index(via.end_layer) - start + 1
        candidates = []
        for stack in self.blocks.values():
            if stack["type"] != 0x1c or not stack.get("plated") or stack.get("slot", [0, 0])[1]:
                continue
            if stack["start_layer"] != start or stack["layer_count"] != count or abs(stack["drill"] * self.scale - via.drill) > self.scale * .501:
                continue
            valid = True
            for i in range(count):
                comp = stack["components"][stack["fixed"] + i * stack["stride"] + 2]
                if comp["type"] != 2 or comp["x"] or comp["y"] or abs(comp["w"] * self.scale - via.diameter) > self.scale * .501 or abs((comp["h"] or comp["w"]) * self.scale - via.diameter) > self.scale * .501:
                    valid = False
                    break
            if valid:
                candidates.append(stack)
        if not candidates:
            raise BoardError("源板没有匹配孔径、圆焊盘尺寸及起止层的真实 padstack；本版不猜测生成新焊盘栈。请先保存工程。")
        if len({repr(stack["components"]) for stack in candidates}) > 1:
            raise BoardError("存在尺寸相同但反焊盘/热焊盘/阻焊定义不同的 padstack，不能任意选择，请先保存工程")
        # Prefer an already-used template. No partial type conversion of a
        # through stack into a blind stack and no shared padstack mutation.
        for stack in sorted(candidates, key=lambda b: b["key"]):
            templates = [b for b in self.blocks.values() if b["type"] == 0x33 and b["padstack"] == stack["key"]]
            for template in templates:
                offset = self.loc(template["key"], 0x33, 80)
                words = struct.unpack_from("<20I", self.original, offset)
                if all(words[i] == 0 for i in (4, 5, 6, 7, 12, 13, 14, 15)):
                    return stack, template, offset
        raise BoardError("已有焊盘栈未找到可安全克隆的简单过孔模板，不能保存此孔")

    def via(self, via):
        if self.integer(via.drill) <= 0 or self.integer(via.diameter) <= self.integer(via.drill):
            raise BoardError("孔径/焊盘按原板精度量化后无效，不能保存")
        stack, template, offset = self.matching_stack(via)
        assignment, net, nxt = self.assignment(via.net)
        key = self.key()
        record = bytearray(self.original[offset:offset+80])
        struct.pack_into("<III", record, 4, key, assignment, assignment)
        struct.pack_into("<ii", record, 32, self.integer(via.x), self.integer(via.y))
        # Standalone via: network assignment retained; no inherited template
        # connection graph pointer (which would connect an unrelated source via).
        struct.pack_into("<I", record, 40, 0)
        radius = via.diameter / 2
        struct.pack_into("<4i", record, 64, *(self.integer(v) for v in (via.x-radius, via.y-radius, via.x+radius, via.y+radius)))
        self.attach(assignment, net, nxt, key)
        self.append(record)
        self.via_templates.append((via, template["key"], key, stack["key"]))

    def finish(self):
        if not self.new_records:
            raise BoardError("没有可写入的原生修改")
        total = sum(len(b) for b in self.new_records) + len(self.data)
        if total > MAX_INPUT_BYTES:
            raise BoardError("写入后 BRD 超过 2 GB")
        self.u32(20, struct.unpack_from("<I", self.original, 20)[0] + len(self.new_records))
        self.u32(0x138, self.next_key - 1)
        # Verify preserved ranges as slices (not a Python loop over every byte
        # of an 80 MB input). Explicit patches are the only mutable positions.
        previous = 0
        for index in sorted(self.allowed):
            if self.original[previous:index] != self.data[previous:index]:
                raise BoardError("检测到未授权的原始字节修改")
            previous = index + 1
        if self.original[previous:] != self.data[previous:]:
            raise BoardError("检测到未授权的原始字节修改")
        return bytes(self.data) + b"".join(self.new_records)


def _same_entity(a, b, tol):
    """Geometry equality with a micron tolerance.

    The native C++ converter and the reference Python converter agree to within
    floating-point rounding; a tiny tolerance ignores last-ulp math-library
    differences while still catching real adapter/version drift.
    """
    if (a.kind, a.layer, a.net, a.refdes, a.pin, a.package, a.text, a.shape) != (
        b.kind, b.layer, b.net, b.refdes, b.pin, b.package, b.text, b.shape
    ):
        return False
    if a.properties != b.properties:
        return False
    for field in ("x", "y", "width", "height", "rotation", "drill"):
        if abs(getattr(a, field) - getattr(b, field)) > tol:
            return False
    if len(a.points) != len(b.points) or len(a.holes) != len(b.holes):
        return False
    for (ax, ay), (bx, by) in zip(a.points, b.points):
        if abs(ax - bx) > tol or abs(ay - by) > tol:
            return False
    for ra, rb in zip(a.holes, b.holes):
        if len(ra) != len(rb):
            return False
        for (ax, ay), (bx, by) in zip(ra, rb):
            if abs(ax - bx) > tol or abs(ay - by) > tol:
                return False
    return True


def build_native_bytes(source, raw, document):
    document.validate()
    if raw["magic"] not in SUPPORTED_MAGIC:
        raise BoardError("独立原生写入首版仅支持已明确记录布局的 Allegro 17.2/17.4/17.5，当前版本拒绝猜测")
    if any(b["type"] == 0x36 and b.get("definition_code") == 0x11 for b in raw["blocks"]):
        raise BoardError("该板含内容未解释的 0x36/0x11 定义表，不能确认新对象的数据库关联，拒绝原生写入")
    if document.moved() or document.routes:
        raise BoardError("此独立保存子集不支持元件移动或新增走线，不能忽略这些修改；请先保存工程")
    if any(pose.locked != document._original[key].locked for key, pose in document.placements.items()):
        raise BoardError("本版原生保存不支持锁定属性修改，不能忽略该编辑；请保存工程")
    imported = convert_raw(raw)
    baseline = document.base_board()
    # User visibility/colors may differ; identities and all actual geometry may not.
    if len(imported.objects) != len(baseline.objects) or not all(
        _same_entity(a, b, 1e-6) for a, b in zip(imported.objects, baseline.objects)
    ):
        raise BoardError("工程基准几何与原 BRD 不一致（可能适配版本变化），拒绝按错误来源写入")
    edits = BinaryEdits(source, raw)
    for key, shape in document.overrides.items():
        original = document._by_id[key]
        if shape.kind != "polygon" or original.kind != "polygon":
            raise BoardError("本版原生保存仅支持静态铜皮/物理孔，不支持阻焊或其他对象替换")
        source_key = original.properties.get("source_key")
        if type(source_key) is not int:
            raise BoardError("铜皮缺少原生来源 ID，不能映射保存")
        edits.copper_shape(shape, source_key)
    for shape in document.shapes.values():
        if shape.kind != "polygon":
            raise BoardError("本版原生保存不能忽略新增开窗；请保存工程或撤销该项")
        edits.copper_shape(shape)
    for via in document.vias.values():
        via.layers([l for l in baseline.layers if l.kind == "copper"])
        edits.via(via)
    return edits.finish(), edits.via_templates


def save_native_brd(document, filename, *, progress=None, cancelled=None):
    """Only publishes a new binary after byte-preservation + parser/model checks.

    Reopening in OUR parser is a limited structural check, not external editor
    or manufacturing acceptance. UI must require experimental-feature consent.
    """
    publish, check = progress or (lambda message: None), cancelled or (lambda: False)
    target = Path(filename).resolve()
    if target.suffix.lower() != ".brd":
        raise BoardError("原生保存目标必须是 .brd")
    source_path = Path(document.source_path).resolve() if document.source_path else None
    if source_path is None or source_path.suffix.lower() != ".brd" or not source_path.is_file():
        raise BoardError("必须有原始 BRD 文件及内容哈希，不能从显示 JSON/演示板重建完整 BRD")
    if target == source_path or (target.exists() and os.path.samefile(target, source_path)):
        raise BoardError("禁止覆盖原始 BRD，请选择新文件")
    if source_path.stat().st_size > MAX_INPUT_BYTES:
        raise BoardError("源 BRD 超过 2 GB")
    source = source_path.read_bytes()
    digest = hashlib.sha256(source).hexdigest()
    if not document.source_sha256 or digest != document.source_sha256:
        raise BoardError("源板已变化或缺少可信哈希，不能在其他板上套用修改")
    if check():
        raise ImportCancelled("已取消保存")
    # Isolate all scratch input/protocol files and automatically remove them.
    with tempfile.TemporaryDirectory(prefix="native-save-", dir=target.parent) as folder:
        work = Path(folder)
        publish("独立读取原始 BRD 和记录字节映射…")
        raw = parse_bytes(source, work, "source", check)
        publish("仅修改受支持铜皮记录并追加物理孔对象…")
        output, via_templates = build_native_bytes(source, raw, document)
        if check():
            raise ImportCancelled("已取消保存")
        publish("重新解析输出 BRD，核验模型与非编辑对象…")
        verified_raw = parse_bytes(output, work, "verify", check)
        verified = convert_raw(verified_raw, check)
        expected = document.to_board()
        # Model IDs/order legitimately change; compare semantic geometry multisets.
        from ..comparison.normalize import entity_signature

        def signature(board):
            return Counter(repr(entity_signature(obj, obj.layer)) for obj in board.objects)
        # Account for ALL actual source template padstack geometry, including
        # mask/paste slots, not just the preview's simple copper diameter.
        from dataclasses import replace
        from ..design.geometry import transform_entity

        expected.objects = [obj for obj in expected.objects if obj.properties.get("via_id") not in document.vias]
        raw_by_key = {b["key"]: b for b in verified_raw["blocks"]}
        source_board = convert_raw(raw, check)
        source_blocks = {b["key"]: b for b in raw["blocks"]}
        scale = {1: .0254, 2: 25.4, 3: 1., 4: 10., 5: .001}[raw["units"]] / raw["divisor"]
        for via, template_key, output_key, stack_key in via_templates:
            if check():
                raise ImportCancelled("已取消物理孔逐层核验")
            original_via = source_blocks[template_key]
            new_via = raw_by_key.get(output_key, {})
            if new_via.get("type") != 0x33 or new_via.get("padstack") != stack_key:
                raise BoardError("新增孔对象或焊盘栈引用核验失败")
            template_objects = [obj for obj in source_board.objects if obj.properties.get("source_key") == template_key]
            if not template_objects:
                raise BoardError("孔模板没有可验证的逐层几何")
            for obj in template_objects:
                moved = transform_entity(obj, (original_via["x"] * scale, original_via["y"] * scale), (via.x, via.y), 0)
                expected.objects.append(replace(moved, net=via.net))
        # Integer quantization is explicitly bounded by half a source unit.
        # Semantic equality is exact; shape coordinate equality uses source-unit
        # tolerance only after checking the same per-layer object multiplicity.
        if signature(verified) != signature(expected):
            from ..comparison import compare_boards, ComparisonOptions

            if Counter((o.kind, o.layer, o.net) for o in verified.objects) != Counter((o.kind, o.layer, o.net) for o in expected.objects):
                raise BoardError("写入后逐层对象数量或网络不符，拒绝发布 BRD")
            tolerance = scale * .8 + 1e-10
            check_result = compare_boards(expected, verified, ComparisonOptions(position_tolerance_mm=tolerance, dimension_tolerance_mm=tolerance,
                                                                                geometry_tolerance_mm=tolerance, region_diff=False,
                                                                                layer_mapping={l.id: l.id for l in expected.layers}), cancelled=check)
            if any(not (d.status == "unsupported" and d.id.startswith("negative-")) for d in check_result.differences):
                raise BoardError("写入后几何/网络与编辑结果不符，拒绝发布 BRD")
        if hashlib.sha256(source_path.read_bytes()).hexdigest() != digest:
            raise BoardError("保存期间源板改变，拒绝发布")
        if check():
            raise ImportCancelled("已取消保存")
        temporary = work / "validated.brd"
        temporary.write_bytes(output)
        os.replace(temporary, target)
    publish("已另存实验性 BRD（仅通过本软件结构/几何核验，未完成外部数据库认证）：" + str(target))
    return target
