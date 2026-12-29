"""Gerber RS-274X import with strict FS/MO decoding so artwork keeps true size.

A Gerber file is a single manufacturing image (one copper/mask/drill layer).
Coordinates are decoded exactly per the %FS% format statement and %MO% unit,
then converted to the millimetre model. Standard apertures, G01/G02/G03
interpolation, G36/G37 regions and LP polarity are supported; clear (LPC)
features are boolean-subtracted from the dark image. Exotic constructs
(aperture macros, step-repeat, negative image polarity) are reported, never
silently guessed. This is artwork inspection, not a DRC/manufacturing sign-off.
"""

from __future__ import annotations

import math
from pathlib import Path
import re

from shapely import STRtree, BufferCapStyle, BufferJoinStyle
from shapely.geometry import LineString, Point as SPoint, Polygon, box as _box
from shapely.ops import unary_union

from ..domain.errors import BoardError, ImportCancelled
from ..domain.limits import MAX_INPUT_BYTES
from ..domain.model import Board, Entity, Layer

GERBER_EXTENSIONS = {
    ".gbr", ".ger", ".pho", ".art", ".gtl", ".gbl", ".gts", ".gbs",
    ".gto", ".gbo", ".gtp", ".gbp", ".gml", ".gko", ".gm1", ".drl",
}
MAX_FILE_BYTES = MAX_INPUT_BYTES
MAX_OBJECTS = 1_000_000
MAX_POINTS = 5_000_000
ARC_STEP_DEG = 6.0

# Distinct copper colours so a merged Gerber set reads like a layered BRD.
COPPER_PALETTE = (
    "#58a6ff", "#f47778", "#c6a961", "#a38fe8", "#60a5ed",
    "#7ee2ce", "#e5c07b", "#ff9c6b", "#98c379", "#d19a66",
)


def classify_gerber_layer(name):
    """Infer (kind, colour, tag) from a Gerber file name.

    Copper colour is None so the caller assigns a distinct palette entry;
    mask/paste/silk/outline get fixed, easily distinguished colours.
    """
    stem = Path(name).stem.lower()
    ext = Path(name).suffix.lower()
    if "pmask" in stem or "paste" in stem or stem in ("tp", "bp") or ext in (".gtp", ".gbp"):
        return "paste", "#8b949e", "钢网"
    if "smask" in stem or "solder" in stem or stem in ("m1p", "m8p", "m1", "m8") or ext in (".gts", ".gbs"):
        return "mask", "#c678dd", "阻焊"
    if "silk" in stem or "legend" in stem or stem in ("r1n", "r8n", "r1", "r8") or ext in (".gto", ".gbo"):
        return "technical", "#e5c07b", "丝印"
    if "outline" in stem or "panel" in stem or "profile" in stem or ext in (".gko", ".gml", ".gm1"):
        return "outline", "#abb2bf", "外形"
    return "copper", None, "铜"


def collect_gerber_files(folder):
    """Gerber RS-274X files in a folder (content-sniffed; Excellon drill excluded)."""
    files = []
    for path in sorted(Path(folder).iterdir()):
        if not path.is_file():
            continue
        try:
            with path.open("rb") as stream:
                header = stream.read(1024)
        except OSError:
            continue
        if looks_like_gerber(header):
            files.append(path)
    return files


def load_gerber_set(paths, progress=None, cancelled=None) -> Board:
    """Merge several Gerber files into one multi-layer board.

    Each file becomes a classified, distinctly coloured layer; object IDs are
    prefixed per layer so the merged model keeps globally unique IDs.
    """
    paths = [Path(p) for p in paths]
    if not paths:
        raise BoardError("没有可导入的 Gerber 文件")
    report = progress or (lambda message: None)
    check = cancelled or (lambda: False)
    layers, objects = [], []
    warnings, issues = [], []
    copper_index = 0
    total = len(paths)
    for index, path in enumerate(paths):
        if check():
            raise ImportCancelled("已取消 Gerber 合并")
        report(f"Gerber {index + 1}/{total} · {path.name}…")
        sub = load_gerber(path, lambda m: report(f"{path.name}: {m}"), check)
        kind, color, _tag = classify_gerber_layer(path.name)
        if color is None:
            color = COPPER_PALETTE[copper_index % len(COPPER_PALETTE)]
            copper_index += 1
        lid = f"gb{index}"
        for obj in sub.objects:
            obj.layer = lid
            obj.id = f"{lid}-{obj.id}"
            objects.append(obj)
        layers.append(Layer(lid, path.stem, color, kind, True, ""))
        warnings.extend(sub.warnings)
        issues.extend(sub.import_report.get("issues", []))
    limitations = [
        "Gerber 为制造光绘图像，按导入几何显示；非设计规则、非 DRC/制造签核。",
        "多层合并仅按文件名分类配色，不推断电气网络或层叠顺序。",
    ]
    return Board(
        paths[0].parent.name + " · Gerber 多层",
        layers,
        objects,
        "",
        sorted(set(warnings)),
        {
            "origin": "gerber-rs274x-set",
            "status": "independent",
            "issues": issues,
            "limitations": limitations,
        },
    )

_FS_RE = re.compile(r"FS([LT])([AI])X(\d)(\d)Y(\d)(\d)")
_WORD_RE = re.compile(r"([GDMXYIJ])([+-]?\d*\.?\d+)")
_AD_RE = re.compile(r"ADD(\d+)([A-Za-z_$][\w$]*),?(.*)")


def looks_like_gerber(header: bytes) -> bool:
    """Content sniff so extension-less artwork (m1p, nth, ...) is recognised."""
    if b"%FS" in header and b"%MO" in header:
        return True
    # Some files lead with a G04 comment before the format statement.
    return header.lstrip().startswith(b"G04") and b"%MO" in header


def load_gerber(path: Path, progress=None, cancelled=None) -> Board:
    path = Path(path)
    if path.stat().st_size > MAX_FILE_BYTES:
        raise BoardError("Gerber 文件超过 2 GB 限制")
    report = progress or (lambda message: None)
    check = cancelled or (lambda: False)
    report("读取 Gerber RS-274X…")
    text = path.read_text(encoding="ascii", errors="replace")
    if check():
        raise ImportCancelled("已取消读取")
    parser = _GerberParser(text, path.stem, report, check)
    board = parser.parse()
    board.source = f"{path}\nGerber RS-274X 独立解析（按 FS/MO 精确解码，非 Cadence 导出）"
    return board


class _Aperture:
    __slots__ = ("shape", "params")

    def __init__(self, shape, params):
        self.shape = shape
        self.params = params

    def stroke_width(self):
        p = self.params
        if self.shape == "C":
            return p[0]
        if self.shape in ("R", "O"):
            return min(p[0], p[1]) if len(p) >= 2 else p[0]
        if self.shape == "P":
            return p[0]
        return p[0] if p else 0.0


class _GerberParser:
    def __init__(self, text, name, report, check):
        self.text = text
        self.name = name
        self.report = report
        self.check = check
        self.unit_scale = 25.4  # default inches until %MO%
        self.x_dec = 6
        self.y_dec = 6
        self.x_total = 8
        self.y_total = 8
        self.leading = True
        self.absolute = True
        self.have_fs = False
        self.apertures = {}
        self.aperture = None
        self.interp = "G01"
        self.quadrant = "G75"
        self.polarity = "D"
        self.region = False
        self.region_contours = []
        self.current_contour = []
        self.cx = 0.0
        self.cy = 0.0
        self.mi = 0.0
        self.mj = 0.0
        self.layer_name = name
        self.dark_tracks = []
        self.dark_pads = []
        self.dark_regions = []
        self.clear_geoms = []
        self.warnings = set()
        self.issues = {}
        self._id = 0
        self._points = 0
        self._blocks = 0

    # ---------- decoding ----------

    def _decode(self, value, decimals, total):
        if value is None:
            return None
        digits = value.lstrip("+-")
        sign = -1 if value.startswith("-") else 1
        if "." in digits:
            return sign * float(digits) * self.unit_scale
        if self.leading:
            # Leading zeros omitted: right-aligned fixed point.
            return sign * int(digits) / (10 ** decimals) * self.unit_scale
        # Trailing zeros omitted: left-aligned, pad to full width.
        padded = digits.ljust(total, "0")
        return sign * int(padded) / (10 ** decimals) * self.unit_scale

    def _note(self, key, message):
        self.issues[key] = self.issues.get(key, 0) + 1
        self.warnings.add(message)

    def _next_id(self):
        self._id += 1
        return f"gb-{self._id}"

    def _budget(self, n):
        self._points += n
        if self._points > MAX_POINTS:
            raise BoardError("Gerber 顶点总数超过安全限制")
        if self._id > MAX_OBJECTS:
            raise BoardError("Gerber 对象数量超过安全限制")

    # ---------- main loop ----------

    def parse(self):
        text = self.text
        i, n = 0, len(text)
        while i < n:
            ch = text[i]
            if ch == "%":
                j = text.find("%", i + 1)
                if j < 0:
                    break
                self._extended(text[i + 1 : j].rstrip("*"))
                i = j + 1
            elif ch in " \t\r\n":
                i += 1
            else:
                j = text.find("*", i)
                if j < 0:
                    j = n
                self._block(text[i:j])
                i = j + 1
            self._blocks += 1
            if self._blocks % 2000 == 0:
                if self.check():
                    raise ImportCancelled("已取消 Gerber 解析")
                if self._blocks % 20000 == 0:
                    self.report(f"解析 Gerber · {self._blocks:,} 块…")
        if not self.have_fs:
            raise BoardError("Gerber 缺少 %FS% 格式声明，无法确定坐标比例")
        if self.region:
            self._close_region()
        self.report("Gerber 适配 · 合并极性并建立图层…")
        return self._build_board()

    def _extended(self, body):
        if not body:
            return
        if body.startswith("FS"):
            m = _FS_RE.search(body)
            if not m:
                raise BoardError(f"无法解析 Gerber 格式声明：{body}")
            self.leading = m.group(1) == "L"
            self.absolute = m.group(2) == "A"
            self.x_total = int(m.group(3)) + int(m.group(4))
            self.x_dec = int(m.group(4))
            self.y_total = int(m.group(5)) + int(m.group(6))
            self.y_dec = int(m.group(6))
            self.have_fs = True
        elif body.startswith("MO"):
            unit = body[2:]
            if unit == "IN":
                self.unit_scale = 25.4
            elif unit == "MM":
                self.unit_scale = 1.0
            else:
                raise BoardError(f"未知 Gerber 单位：{unit}")
        elif body.startswith("AD"):
            m = _AD_RE.search(body)
            if not m:
                self._note("ad", "无法解析的孔径定义已忽略")
                return
            code = int(m.group(1))
            shape = m.group(2)
            params = [float(v) * self.unit_scale for v in m.group(3).split("X") if v]
            if shape in ("C", "R", "O", "P"):
                self.apertures[code] = _Aperture(shape, params)
            else:
                self.apertures[code] = _Aperture("macro", params)
                self._note("macro", "孔径宏（AM）暂按等效圆显示，细节可能失真")
        elif body.startswith("AM"):
            self._note("am", "孔径宏定义（AM）未完整解释，相关孔径按近似显示")
        elif body.startswith("LP"):
            self.polarity = body[2:] or "D"
            if self.polarity not in ("D", "C"):
                self.polarity = "D"
        elif body.startswith("LN"):
            self.layer_name = body[2:] or self.name
        elif body.startswith("SR"):
            self._note("sr", "步进重复（SR）未展开，仅显示首个单元")
        elif body.startswith("IP"):
            if body[2:] == "NEG":
                self._note("ipneg", "负极性图像（IPNEG）未反相，显示可能相反")
        elif body.startswith(("OF", "SF")):
            self._note("ofsf", "偏移/缩放（OF/SF）未应用")
        # TF/TA/TO/TD attributes, MI, etc. are ignored for geometry.

    def _block(self, block):
        block = block.strip()
        if not block:
            return
        if block.startswith("G04"):
            return
        words = _WORD_RE.findall(block)
        if not words:
            return
        nx = ny = ni = nj = None
        op = None
        select = None
        for letter, value in words:
            if letter == "X":
                nx = self._decode(value, self.x_dec, self.x_total)
            elif letter == "Y":
                ny = self._decode(value, self.y_dec, self.y_total)
            elif letter == "I":
                ni = self._decode(value, self.x_dec, self.x_total)
            elif letter == "J":
                nj = self._decode(value, self.y_dec, self.y_total)
            elif letter == "G":
                self._gcode(int(value))
            elif letter == "D":
                code = int(value)
                if code in (1, 2, 3):
                    op = code
                elif code >= 10:
                    select = code
            elif letter == "M":
                if int(value) in (0, 1, 2):
                    return
        if select is not None:
            self.aperture = self.apertures.get(select)
            if self.aperture is None:
                self._note("ap", f"引用了未定义的孔径 D{select}")
        prev = (self.cx, self.cy)
        if nx is not None:
            self.cx = nx if self.absolute else self.cx + nx
        if ny is not None:
            self.cy = ny if self.absolute else self.cy + ny
        if ni is not None:
            self.mi = ni
        if nj is not None:
            self.mj = nj
        if op is not None:
            self._operation(op, prev)

    def _gcode(self, code):
        if code in (1, 2, 3):
            self.interp = f"G0{code}"
        elif code == 36:
            self.region = True
            self.region_contours = []
            self.current_contour = []
        elif code == 37:
            self._close_region()
        elif code in (74, 75):
            self.quadrant = f"G{code}"
        elif code in (90, 91):
            self.absolute = code == 90
        elif code in (70, 71):
            self.unit_scale = 25.4 if code == 70 else 1.0
        elif code == 54:
            pass  # deprecated aperture select; D code in same block handles it
        # G04 comment handled earlier; other G codes ignored.

    # ---------- operations ----------

    def _operation(self, op, start):
        if self.region:
            if op == 2:
                if self.current_contour:
                    self.region_contours.append(self.current_contour)
                self.current_contour = [(self.cx, self.cy)]
            elif op == 1:
                if not self.current_contour:
                    self.current_contour = [start]
                self._append_interpolated(self.current_contour)
            return
        if op == 2:
            return
        if op == 3:
            self._flash()
            return
        if op == 1:
            self._draw(start)

    def _append_interpolated(self, points):
        start = points[-1]
        end = (self.cx, self.cy)
        if self.interp in ("G02", "G03"):
            arc = self._arc_points(start, end, self.interp == "G03")
            points.extend(arc[1:])
            self._budget(len(arc))
        else:
            points.append(end)
            self._budget(1)

    def _arc_points(self, start, end, ccw):
        center = (start[0] + self.mi, start[1] + self.mj)
        radius = math.hypot(start[0] - center[0], start[1] - center[1])
        if radius <= 1e-9:
            return [start, end]
        a0 = math.atan2(start[1] - center[1], start[0] - center[0])
        a1 = math.atan2(end[1] - center[1], end[0] - center[0])
        if self.quadrant == "G74":
            # Single quadrant: I/J signs pick the centre; sweep <= 90 deg.
            sweep = abs(a1 - a0) % (math.tau / 4)
            if ccw:
                angles = self._sweep(a0, sweep, radius, center, ccw=True)
            else:
                angles = self._sweep(a0, -sweep, radius, center, ccw=False)
            return angles
        if ccw:
            while a1 <= a0:
                a1 += math.tau
        else:
            while a1 >= a0:
                a1 -= math.tau
        sweep = a1 - a0
        steps = max(2, int(abs(math.degrees(sweep)) / ARC_STEP_DEG) + 1)
        pts = []
        for k in range(steps + 1):
            a = a0 + sweep * k / steps
            pts.append((center[0] + radius * math.cos(a), center[1] + radius * math.sin(a)))
        pts[-1] = end
        return pts

    def _sweep(self, a0, sweep, radius, center, ccw):
        steps = max(2, int(abs(math.degrees(sweep)) / ARC_STEP_DEG) + 1)
        return [
            (center[0] + radius * math.cos(a0 + sweep * k / steps),
             center[1] + radius * math.sin(a0 + sweep * k / steps))
            for k in range(steps + 1)
        ]

    def _flash(self):
        ap = self.aperture
        if ap is None:
            self._note("noap", "闪光（D03）缺少孔径，已忽略")
            return
        x, y = self.cx, self.cy
        if ap.shape == "C":
            d = ap.params[0]
            drill = ap.params[1] if len(ap.params) > 1 else 0.0
            self._emit_pad(x, y, d, d, "circle", drill)
        elif ap.shape in ("R", "O"):
            w, h = ap.params[0], ap.params[1]
            drill = ap.params[2] if len(ap.params) > 2 else 0.0
            self._emit_pad(x, y, w, h, "rect" if ap.shape == "R" else "oval", drill)
        elif ap.shape == "P":
            d = ap.params[0]
            verts = int(ap.params[1]) if len(ap.params) > 1 else 6
            rot = ap.params[2] if len(ap.params) > 2 else 0.0
            pts = [
                (x + d / 2 * math.cos(math.radians(rot) + k * math.tau / verts),
                 y + d / 2 * math.sin(math.radians(rot) + k * math.tau / verts))
                for k in range(verts)
            ]
            self._emit_polygon(pts, [])
        else:
            d = ap.params[0] if ap.params else 0.1
            self._emit_pad(x, y, d, d, "circle", 0.0)

    def _emit_pad(self, x, y, w, h, shape, drill):
        if self.polarity == "C":
            self.clear_geoms.append(self._pad_geom(x, y, w, h, shape, drill))
            return
        self._budget(4)
        self.dark_pads.append(
            Entity(self._next_id(), "pad", "layer", x=x, y=y, width=w, height=h,
                   shape=shape, drill=drill)
        )

    def _pad_geom(self, x, y, w, h, shape, drill):
        if shape == "circle":
            geom = SPoint(x, y).buffer(w / 2, quad_segs=24)
        elif shape == "oval":
            r = min(w, h) / 2
            if w >= h:
                spine = LineString([(x - (w - h) / 2, y), (x + (w - h) / 2, y)])
            else:
                spine = LineString([(x, y - (h - w) / 2), (x, y + (h - w) / 2)])
            geom = spine.buffer(r, quad_segs=16, cap_style=BufferCapStyle.round)
        else:
            geom = Polygon([(x - w / 2, y - h / 2), (x + w / 2, y - h / 2),
                            (x + w / 2, y + h / 2), (x - w / 2, y + h / 2)])
        if drill > 0:
            geom = geom.difference(SPoint(x, y).buffer(drill / 2, quad_segs=24))
        return geom

    def _draw(self, start):
        ap = self.aperture
        width = ap.stroke_width() if ap else 0.0
        end = (self.cx, self.cy)
        if self.interp in ("G02", "G03"):
            pts = self._arc_points(start, end, self.interp == "G03")
        else:
            if start == end:
                return
            pts = [start, end]
        self._budget(len(pts))
        if self.polarity == "C":
            self.clear_geoms.append(self._stroke_geom(pts, width))
        else:
            self.dark_tracks.append(
                Entity(self._next_id(), "track", "layer", points=pts, width=width)
            )

    def _stroke_geom(self, pts, width):
        line = LineString(pts)
        if width > 0:
            return line.buffer(width / 2, quad_segs=12,
                               cap_style=BufferCapStyle.round, join_style=BufferJoinStyle.round)
        return line

    def _close_region(self):
        self.region = False
        if self.current_contour:
            self.region_contours.append(self.current_contour)
        self.current_contour = []
        contours = [c for c in self.region_contours if len(c) >= 3]
        self.region_contours = []
        if not contours:
            return
        geom = self._region_geom(contours)
        if geom is None or geom.is_empty:
            return
        if self.polarity == "C":
            self.clear_geoms.append(geom)
        else:
            self.dark_regions.append(geom)

    def _region_geom(self, contours):
        # Even-odd fill across contours handles islands and holes robustly.
        result = None
        for contour in contours:
            try:
                poly = Polygon(contour)
            except (ValueError, TypeError):
                continue
            if not poly.is_valid:
                poly = poly.buffer(0)
            if poly.is_empty:
                continue
            result = poly if result is None else result.symmetric_difference(poly)
        return result

    # ---------- assembly ----------

    def _build_board(self):
        # Clear (LPC) features are subtracted only from dark geometry they
        # actually touch. An STRtree over the individual clear primitives keeps
        # this cheap even when a file has tens of thousands of clear openings.
        tree = STRtree(self.clear_geoms) if self.clear_geoms else None
        if tree is not None:
            self.report("Gerber · 建立清除极性空间索引…")
        objects = []
        for entity in self.dark_tracks:
            objects.extend(
                self._apply_clear(tree, entity.bounds(), entity,
                                  lambda: self._stroke_geom(entity.points, entity.width))
            )
        for entity in self.dark_pads:
            objects.extend(
                self._apply_clear(tree, entity.bounds(), entity,
                                  lambda: self._pad_geom(entity.x, entity.y, entity.width,
                                                         entity.height, entity.shape, entity.drill))
            )
        for geom in self.dark_regions:
            objects.extend(self._apply_clear(tree, geom.bounds, None, lambda: geom))
        if not objects:
            raise BoardError("Gerber 没有可显示的几何（可能全是注释或未支持指令）")
        for obj in objects:
            obj.layer = "gerber"
        color = "#58a6ff"
        layer = Layer("gerber", self.layer_name, color, "copper", True, "")
        issues = [
            {"message": msg, "count": self.issues.get(key, 0)}
            for key, msg in sorted(self._issue_messages().items())
        ]
        limitations = sorted(self.warnings)
        limitations.append("Gerber 为制造光绘图像，按导入几何显示；非设计规则、非 DRC/制造签核。")
        if self.clear_geoms:
            limitations.append("清除极性（LPC）已按布尔减从相交的暗区扣除；圆弧/缓冲为离散近似。")
        return Board(
            self.name,
            [layer],
            objects,
            "",
            sorted(self.warnings),
            {
                "origin": "gerber-rs274x",
                "status": "independent",
                "issues": issues,
                "limitations": limitations,
            },
        )

    def _apply_clear(self, tree, bounds, keep_entity, build_geom):
        if tree is None:
            if keep_entity is not None:
                return [keep_entity]
            return self._shapely_entities(build_geom())
        candidates = tree.query(_box(*bounds))
        if len(candidates) == 0:
            if keep_entity is not None:
                return [keep_entity]
            return self._shapely_entities(build_geom())
        geom = build_geom()
        relevant = [
            self.clear_geoms[int(i)]
            for i in candidates
            if self.clear_geoms[int(i)].intersects(geom)
        ]
        if not relevant:
            if keep_entity is not None:
                return [keep_entity]
            return self._shapely_entities(geom)
        try:
            result = geom.difference(unary_union(relevant))
        except (ValueError, TypeError):
            return self._shapely_entities(geom)
        return self._shapely_entities(result)

    def _issue_messages(self):
        return {
            "macro": "孔径宏按等效圆近似",
            "am": "孔径宏定义未完整解释",
            "sr": "步进重复未展开",
            "ipneg": "负极性图像未反相",
            "ofsf": "偏移/缩放未应用",
            "ad": "无效孔径定义已忽略",
            "ap": "引用未定义孔径",
            "noap": "缺少孔径的闪光已忽略",
        }

    def _shapely_entities(self, geom):
        if geom is None or geom.is_empty:
            return []
        polys = []
        if geom.geom_type == "Polygon":
            polys = [geom]
        elif geom.geom_type == "MultiPolygon":
            polys = list(geom.geoms)
        elif geom.geom_type == "GeometryCollection":
            polys = [g for g in geom.geoms if g.geom_type in ("Polygon", "MultiPolygon")]
            flat = []
            for g in polys:
                flat.extend([g] if g.geom_type == "Polygon" else list(g.geoms))
            polys = flat
        else:
            return []
        out = []
        for poly in polys:
            if poly.is_empty or poly.area <= 1e-12:
                continue
            exterior = list(poly.exterior.coords)
            holes = [list(ring.coords) for ring in poly.interiors]
            self._budget(len(exterior) + sum(len(h) for h in holes))
            out.append(
                Entity(self._next_id(), "polygon", "layer", points=exterior, holes=holes)
            )
        return out
