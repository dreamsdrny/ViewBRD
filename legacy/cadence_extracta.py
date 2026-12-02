"""ARCHIVED v0.2 importer. Not imported or used by the standalone application.

No vendor binaries or vendor designs are bundled. Outputs live in an app cache,
never next to the source board. Full geometry records contain world coordinates.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict
import hashlib
import json
import locale
import math
import os
from pathlib import Path
import shutil
import subprocess
import time

from viewbrd.io import BoardError, board_from_dict
from viewbrd.model import Board, Entity, Layer

IMPORT_VERSION = 4
ROOT = Path(__file__).resolve().parents[1]
VIEWS = ROOT/"cadence"/"viewbrd-views.txt"


class ImportCancelled(BoardError):
    pass


def find_extracta(configured="") -> Path | None:
    if configured:
        path = Path(configured)
        return path if path.is_file() else None
    candidates = [os.environ.get("VIEWBRD_EXTRACTA", ""), shutil.which("extracta") or ""]
    roots = [os.environ.get("CDSROOT", "")]
    for base in (Path("C:/Cadence"), Path("D:/Cadence")):
        if base.is_dir(): roots.extend(str(p) for p in sorted(base.glob("SPB*"), reverse=True))
    for root in roots:
        if root:
            candidates.extend(str(Path(root)/sub/"extracta.exe") for sub in ("tools/bin", "tools/pcb/bin"))
    return next((Path(p) for p in candidates if p and Path(p).is_file()), None)


def cache_root() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", Path.home()/".cache"))
    return base/"ViewBRD"/"imports"


def decode_output(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in dict.fromkeys(("utf-8-sig", locale.getpreferredencoding(False), "gb18030", "cp1252")):
        try: return raw.decode(encoding)
        except UnicodeError: pass
    raise BoardError(f"无法解码 Cadence 输出：{path}")


def read_records(path: Path) -> list[dict[str, str]]:
    fields, result = None, []
    for line in decode_output(path).splitlines():
        parts = line.split("!")
        if parts[0] not in ("A", "J", "S"): continue
        if parts[-1] == "": parts.pop()
        if parts[0] == "A": fields = parts[1:]
        elif parts[0] == "S":
            if fields is None or len(parts)-1 != len(fields):
                raise BoardError(f"Cadence 输出字段数不匹配：{path.name}（可能含不受支持的 ! 分隔符）")
            result.append(dict(zip(fields, parts[1:])))
    if fields is None: raise BoardError(f"Cadence 未输出有效记录：{path.name}")
    return result


def import_brd(path: Path, executable="", progress=None, cancelled=None, refresh=False) -> Board:
    report = progress or (lambda text: None)
    check = cancelled or (lambda: False)
    tool = find_extracta(executable)
    if tool is None:
        raise BoardError("未找到 Cadence extracta.exe。请在“设置 → Cadence 导入工具”指定路径，"
                         "或使用 SKILL 导出的 .pcb.json。原生 BRD 导入需要本机 Cadence 及有效许可。")
    path = path.resolve()
    if not VIEWS.is_file(): raise BoardError(f"缺少提取命令文件：{VIEWS}")
    report("校验 BRD 和导入缓存…")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(1024*1024):
            if check(): raise ImportCancelled("已取消导入")
            digest.update(block)
    tool_stat = tool.stat()
    identity = f"{digest.hexdigest()}:{tool.resolve()}:{tool_stat.st_mtime_ns}:{IMPORT_VERSION}:{hashlib.sha256(VIEWS.read_bytes()).hexdigest()}"
    key = hashlib.sha256(identity.encode()).hexdigest()
    folder = cache_root()/key
    folder.mkdir(parents=True, exist_ok=True)
    cached = folder/"board.pcb.json"
    if cached.is_file() and not refresh:
        try:
            board = board_from_dict(json.loads(cached.read_text(encoding="utf-8")))
            board.name=path.stem
            if check():raise ImportCancelled("已取消缓存读取")
            board.source = f"{path}\nCadence Extracta · 已校验内容哈希的缓存"
            report("使用已验证的导入缓存")
            return board
        except ImportCancelled:raise
        except (ValueError, OSError, TypeError):pass
    # Copy preserves the original if a vendor uprev path ever writes a database.
    # ASCII sandbox names avoid vendor command-line Unicode path limitations.
    source = folder/"source.brd"
    shutil.copyfile(path, source)
    if hashlib.sha256(source.read_bytes()).hexdigest()!=digest.hexdigest():
        raise BoardError("BRD 在导入时发生变化，请保存完成后重新打开。未使用不一致的缓存。")
    command_file = folder/"views.txt"
    shutil.copyfile(VIEWS, command_file)
    names = ("board", "layers", "symbols", "geometry", "pins", "paddefs")
    outputs = [folder/f"{name}.txt" for name in names]
    for output in outputs:
        if output.exists(): output.unlink()  # Only our cache outputs, never user files.
    log = folder/"extract.log"
    report("Cadence 正在提取原生 BRD（可取消）…")
    command = [str(tool), "-l", str(log), str(source), str(command_file), *(str(p) for p in outputs)]
    env = os.environ.copy()
    env["PATH"] = str(tool.parent)+os.pathsep+env.get("PATH", "")
    stdout = folder/"process.log"
    start = time.monotonic()
    with stdout.open("wb") as stream:
        process = subprocess.Popen(command, cwd=folder, env=env, stdin=subprocess.DEVNULL,
                                   stdout=stream, stderr=subprocess.STDOUT,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            while process.poll() is None:
                if check(): raise ImportCancelled("已取消 Cadence 导入")
                if time.monotonic()-start > 300:
                    raise BoardError(f"Cadence 提取超过 5 分钟，可能是许可或版本问题。日志：{folder}")
                time.sleep(.1)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
    if check(): raise ImportCancelled("已取消导入")
    if process.returncode != 0 or any(not p.is_file() for p in outputs):
        detail = decode_output(stdout)[-3000:]
        if log.is_file(): detail += "\n"+decode_output(log)[-3000:]
        raise BoardError(f"Cadence BRD 提取失败（退出码 {process.returncode}）。\n"
                         f"请检查许可和 BRD/Extracta 版本；旧工具不能读取更新版本板。\n日志：{folder}\n\n{detail}")
    report("解析铜层、路径、焊盘和铜皮孔洞…")
    board = convert_outputs(folder, cancelled=check)
    board.name = path.stem
    board.source = f"{path}\nCadence Extracta · {tool}"
    if source.is_file(): source.unlink()  # Private staging copy is no longer needed.
    data = {"schema": "viewbrd-1", "units": "mm", "name": board.name, "source": board.source,
            "warnings": board.warnings, "layers": [asdict(l) for l in board.layers],
            "objects": [asdict(o) for o in board.objects]}
    # Atomically publish only fully parsed/validated results.
    temporary = folder/"complete.tmp"
    temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    temporary.replace(cached)
    report(f"提取完成：{len(board.objects):,} 个对象")
    return board


def _num(record, key, default=0):
    text = record.get(key, "")
    if not text: return float(default)
    number = float(text)
    if not math.isfinite(number): raise BoardError(f"Cadence 非有限数字：{key}")
    return number


def segment_points(record, scale):
    vals = [_num(record, f"GRAPHIC_DATA_{i}") for i in range(1, 9)]
    a, b = (vals[0]*scale, vals[1]*scale), (vals[2]*scale, vals[3]*scale)
    if record["GRAPHIC_DATA_NAME"] == "LINE": return [a, b], vals[4]*scale
    c, radius = (vals[4]*scale, vals[5]*scale), vals[6]*scale
    if radius <= 0: raise BoardError("Cadence 圆弧半径无效")
    start, end = math.atan2(a[1]-c[1],a[0]-c[0]), math.atan2(b[1]-c[1],b[0]-c[0])
    sweep = (end-start) % math.tau
    clockwise = record.get("GRAPHIC_DATA_9") == "CLOCKWISE"
    if clockwise: sweep = sweep-math.tau if sweep > 1e-12 else -math.tau
    elif sweep < 1e-12: sweep = math.tau
    count = max(8, min(8192, math.ceil(abs(sweep)*radius/.03)))
    points = [(c[0]+radius*math.cos(start+sweep*i/count),
               c[1]+radius*math.sin(start+sweep*i/count)) for i in range(count+1)]
    points[0], points[-1] = a, b  # Preserve shared rounded endpoints exactly.
    return points, vals[7]*scale


def stitch(parts, tolerance=.003):
    """Return closed rings without fabricating missing edges."""
    remaining = [list(p) for p in parts]
    rings = []
    while remaining:
        points = remaining.pop(0)
        while math.dist(points[0], points[-1]) > tolerance:
            match = next(((i, False) for i, p in enumerate(remaining)
                          if math.dist(points[-1], p[0]) <= tolerance), None)
            if match is None:
                match = next(((i, True) for i, p in enumerate(remaining)
                              if math.dist(points[-1], p[-1]) <= tolerance), None)
            if match is None: raise BoardError("不闭合的 Cadence 形状轮廓")
            index, reverse = match
            part = remaining.pop(index)
            if reverse: part.reverse()
            points.extend(part[1:])
        if len(points) < 4: raise BoardError("Cadence 形状轮廓顶点不足")
        points[-1] = points[0]
        rings.append(points[:-1])
    return rings


def convert_outputs(folder: Path, prefix="", cancelled=None) -> Board:
    check = cancelled or (lambda: False)
    records = {name: read_records(folder/f"{prefix}{name}.txt")
               for name in ("board", "layers", "symbols", "geometry", "pins", "paddefs")}
    info = records["board"][0]
    units = info.get("BOARD_UNITS", "").lower()
    scale = {"mils": .0254, "inches": 25.4, "millimeters": 1, "microns": .001, "centimeters": 10}.get(units)
    if scale is None: raise BoardError(f"未知 Cadence 单位：{units}")
    layers, objects, warnings = [], [], []
    layer_map = {}
    copper = [r for r in sorted(records["layers"], key=lambda r: _num(r,"LAYER_SORT"))
              if r.get("LAYER_CONDUCTOR") == "YES" and r.get("LAYER_SUBCLASS")]
    copper_names = [r["LAYER_SUBCLASS"] for r in copper]
    palette = ["#f47778", "#c6a961", "#a38fe8", "#64cdb0", "#60a5ed"]

    def layer(lid, kind="technical", visible=False, color="#9fb8cb"):
        if lid not in layer_map:
            value = Layer(lid, lid, color, kind, visible)
            layers.append(value)
            layer_map[lid] = value
        return lid

    for i, r in enumerate(copper):
        name = r["LAYER_SUBCLASS"]
        layer("ETCH/"+name, "copper", i in (0,len(copper)-1),
              palette[-1] if i == len(copper)-1 and i else palette[i % len(palette)])
        if r.get("LAYER_ARTWORK") == "NEGATIVE":
            warnings.append(f"负片铜层 {name}：当前显示提取出的几何，不反相重建整层铜；不得据此判定电气间距。")

    def add(kind, lid, **kwargs):
        entity = Entity(f"cad-{len(objects)+1}", kind, lid, **kwargs)
        objects.append(entity)
        return entity

    for record in records["symbols"]:
        if record.get("SYM_TYPE") != "PACKAGE" or not record.get("REFDES"): continue
        side = "BOTTOM" if record.get("SYM_MIRROR") == "YES" else "TOP"
        lid = layer(f"COMPONENT/{side}", "component", side == "TOP", "#c8d8e4")
        a,b,c,d = (_num(record,k)*scale for k in ("SYM_BOX_X1","SYM_BOX_Y1","SYM_BOX_X2","SYM_BOX_Y2"))
        if c<=a or d<=b: continue
        add("component", lid, x=_num(record,"SYM_X")*scale, y=_num(record,"SYM_Y")*scale,
            width=c-a,height=d-b,rotation=_num(record,"SYM_ROTATE"),refdes=record["REFDES"],
            package=record["SYM_NAME"],points=[(a,b),(c,b),(c,d),(a,d)],
            properties={"body":"Cadence symbol bounding box", "side":side})
    pins = {}
    drills = {p.get("PAD_NAME"):p for p in records["paddefs"] if p.get("LAYER") == "~DRILL"}
    for r in records["pins"]:
        x,y = (r.get("PIN_X"),r.get("PIN_Y")) if r.get("CLASS") == "PIN" else (r.get("VIA_X"),r.get("VIA_Y"))
        if x and y: pins[(r.get("REFDES",""),r.get("PIN_NUMBER",""),round(float(x)*scale,4),round(float(y)*scale,4))] = r

    shape_groups = defaultdict(list)
    skipped = Counter()

    def common(r):
        return dict(net=r.get("NET_NAME",""),refdes=r.get("REFDES",""),pin=r.get("PIN_NUMBER",""),
                    package=r.get("SYM_NAME",""),properties={"padstack":r.get("PAD_STACK_NAME","")})

    def pad_origin(r):
        xk, yk = ("PIN_X","PIN_Y") if r.get("CLASS") == "PIN" else ("VIA_X","VIA_Y")
        return _num(r,xk,_num(r,"GRAPHIC_DATA_1"))*scale, _num(r,yk,_num(r,"GRAPHIC_DATA_2"))*scale

    def decorate_pad(entity, r):
        x,y = pad_origin(r)
        entry = pins.get((r.get("REFDES",""),r.get("PIN_NUMBER",""),round(x,4),round(y,4)))
        if entry:
            entity.properties["pin_rotation_deg"]=_num(entry,"PIN_ROTATION")
            # DRILL_HOLE_NAME is the physical hole size, unlike drill display figure.
            try: diameter = float(entry.get("DRILL_HOLE_NAME") or 0)*scale
            except ValueError:
                skipped["非数值钻孔名称（未显示孔）"] += 1
                diameter = 0
            hx,hy = _num(entry,"DRILL_HOLE_X",x/scale)*scale, _num(entry,"DRILL_HOLE_Y",y/scale)*scale
            entity.properties.update({"drill_center_x":hx,"drill_center_y":hy,
                                      "start_layer":entry.get("START_LAYER_NAME",""),"end_layer":entry.get("END_LAYER_NAME","")})
            if diameter > 0 and entity.layer.startswith("ETCH/"):
                drill_definition = drills.get(r.get("PAD_STACK_NAME"), {})
                if drill_definition.get("APADSHAPE1") == "CIRCLE_DRILL" and math.dist((hx,hy),(entity.x,entity.y)) < .001:
                    entity.drill = diameter
                elif drill_definition.get("APADSHAPE1") == "CIRCLE_DRILL":
                    entity.holes.append([(hx+diameter/2*math.cos(i*math.tau/64),hy+diameter/2*math.sin(i*math.tau/64)) for i in range(64)])
                    entity.properties["hole_diameter_mm"] = diameter
                else: skipped["槽孔或未知孔形（未显示孔）"] += 1

    for index, r in enumerate(records["geometry"]):
        if index % 500 == 0 and check(): raise ImportCancelled("已取消几何解析")
        cls,sub = r.get("CLASS",""),r.get("SUBCLASS","")
        name = r.get("GRAPHIC_DATA_NAME", "").removeprefix("FIGURE_").removeprefix("FIG_")
        raw_lid = f"{cls}/{sub}"
        is_pad = cls in ("PIN","VIA CLASS") and bool(r.get("PAD_STACK_NAME"))
        lid = "ETCH/"+sub if is_pad and sub in copper_names else raw_lid
        is_outline = cls == "BOARD GEOMETRY" and sub in ("DESIGN_OUTLINE","OUTLINE")
        # Merge pin/via/package apertures belonging to the same physical film.
        if "SOLDERMASK" in sub:lid="MASK/"+("BOTTOM" if "BOTTOM" in sub else "TOP")
        elif "PASTEMASK" in sub or "SOLDERPASTE" in sub:lid="PASTE/"+("BOTTOM" if "BOTTOM" in sub else "TOP")
        if lid not in layer_map:
            kind = "outline" if is_outline else "paste" if lid.startswith("PASTE/") else "mask" if lid.startswith("MASK/") else "silk" if "SILKSCREEN" in sub else "technical"
            visible = is_outline or (sub == "SILKSCREEN_TOP" and cls in ("REF DES","PACKAGE GEOMETRY"))
            layer(lid,kind,visible,"#e9d7a3" if is_outline else "#c1d2de" if "SILKSCREEN" in sub else "#778d9d")
        kw = common(r)
        pad_kind = "pad" if cls == "PIN" else "via"
        if name in ("LINE","ARC"):
            pts,width = segment_points(r,scale)
            typ = r.get("GRAPHIC_DATA_10", "")
            if typ in ("SHAPE","VOID","POLYGON"):
                major = r["RECORD_TAG"].split()[0]
                shape_groups[(lid,major)].append((r,pts))
            else:
                add("outline" if is_outline else "track" if cls == "ETCH" else "silk",lid,points=pts,width=width,**kw)
        elif name == "TEXT":
            font = r.get("GRAPHIC_DATA_6","").split()
            height = float(font[2])*scale if len(font)>2 else .8
            kw["properties"].update({"justify":r.get("GRAPHIC_DATA_5","LEFT"),"mirrored":r.get("GRAPHIC_DATA_4") == "YES"})
            add("text",lid,x=_num(r,"GRAPHIC_DATA_1")*scale,y=_num(r,"GRAPHIC_DATA_2")*scale,
                height=height,rotation=_num(r,"GRAPHIC_DATA_3"),text=r.get("GRAPHIC_DATA_7",""),**kw)
        elif name == "RECTANGLE" and r.get("GRAPHIC_DATA_NUMBER") == "259":
            a,b,c,d = (_num(r,f"GRAPHIC_DATA_{i}")*scale for i in range(1,5))
            pts = [(a,b),(c,b),(c,d),(a,d)]
            if is_outline or _num(r,"GRAPHIC_DATA_5") == 0:
                add("outline" if is_outline else "silk",lid,points=pts+[pts[0]],width=.08,**kw)
            else: add("polygon",lid,points=pts,**kw)
        elif name in ("CIRCLE","SQUARE","RECTANGLE","OBLONG_X","OBLONG_Y","OCTAGON","DIAMOND"):
            x,y,w,h = (_num(r,f"GRAPHIC_DATA_{i}")*scale for i in range(1,5))
            if w<=0 or h<=0: continue
            shape = "circle" if name == "CIRCLE" else "oval" if name.startswith("OBLONG") else "rect"
            # FULL_GEOMETRY has already rotated world-axis figures; do not rotate them twice.
            entity = add(pad_kind if is_pad else "polygon",lid,x=x,y=y,width=w,height=h,shape=shape,**kw)
            if not is_pad: entity.points = entity.contour()
            if name in ("OCTAGON","DIAMOND"):
                count = 8 if name == "OCTAGON" else 4
                phase = math.pi/8 if count==8 else 0
                base = [(math.cos(phase+i*math.tau/count),math.sin(phase+i*math.tau/count)) for i in range(count)]
                entity.points = [(x+px*w/(2*max(abs(p[0]) for p in base)),y+py*h/(2*max(abs(p[1]) for p in base))) for px,py in base]
            if is_pad: decorate_pad(entity,r)
        else: skipped[f"图形 {name or '<empty>'}"] += 1

    for (lid,major), items in shape_groups.items():
        if check(): raise ImportCancelled("已取消铜皮解析")
        by_ring = defaultdict(list)
        for r,pts in items:
            tag = r["RECORD_TAG"].split()
            ring = tag[2] if len(tag)>2 else "0"
            by_ring[ring].append(pts)
        try:
            outside = stitch(by_ring.pop("0", []))
            holes = [ring for parts in by_ring.values() for ring in stitch(parts)]
            if len(outside) != 1: raise BoardError("多外轮廓形状暂未支持")
        except BoardError:
            skipped["非闭合/多外轮廓铜皮（已省略，未伪造实铜）"] += 1
            continue
        r = items[0][0]
        cls,sub = r.get("CLASS"),r.get("SUBCLASS")
        is_pad = cls in ("PIN","VIA CLASS") and bool(r.get("PAD_STACK_NAME"))
        is_outline = cls == "BOARD GEOMETRY" and sub in ("DESIGN_OUTLINE","OUTLINE")
        if is_outline or r.get("GRAPHIC_DATA_10") == "POLYGON":
            add("outline" if is_outline else "silk",lid,points=outside[0]+[outside[0][0]],width=.08,**common(r))
        else:
            entity = add("pad" if cls == "PIN" and is_pad else "via" if is_pad else "polygon",lid,
                         points=outside[0],holes=holes,**common(r))
            if is_pad:
                entity.x,entity.y = pad_origin(r)
                a,b,c,d = entity.bounds()
                entity.width,entity.height = c-a,d-b
                decorate_pad(entity,r)
    warnings.extend(f"{key}：{count} 个记录/形状" for key,count in sorted(skipped.items()))
    warnings.append("导入由本机 Cadence Extracta 完成；圆弧离散步长约 0.03 mm，文字使用替代字体，器件选框为包围盒。不是 DRC/DFM 签核数据。")
    board = board_from_dict({"schema":"viewbrd-1","units":"mm","name":Path(info.get("BOARD_NAME","Allegro")).stem,
                             "layers":[asdict(l) for l in layers],"objects":[asdict(o) for o in objects],"warnings":warnings})
    return board
