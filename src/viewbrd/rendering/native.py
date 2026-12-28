"""A small ctypes bridge: Python uploads geometry, C++ owns rendering/picking."""

from __future__ import annotations

import ctypes as ct
import math
import os
from pathlib import Path
import platform

from ..domain.model import Board
from ..runtime.resources import binary_file
from ..services.display import ALL_TYPES, TYPE_BITS


class NativeRenderer:
    def __init__(self):
        name = {
            "Windows": "viewbrd_renderer.dll",
            "Darwin": "libviewbrd_renderer.dylib",
        }.get(platform.system(), "libviewbrd_renderer.so")
        self.handle = None
        path = (
            Path(os.environ["VIEWBRD_RENDERER"])
            if "VIEWBRD_RENDERER" in os.environ
            else binary_file(name)
        )
        if not path.is_file():
            raise RuntimeError(
                "C++ 渲染库未构建，请先执行：uv run python scripts/build_native.py"
            )
        self.lib = ct.CDLL(str(path))
        self.lib.vb_version.restype = ct.c_int
        self.lib.vb_version.argtypes = []
        if self.lib.vb_version() != 6:
            raise RuntimeError("C++ 渲染库 ABI 版本不匹配，请重新构建")
        signatures = {
            "vb_version": (ct.c_int, []),
            "vb_create": (ct.c_void_p, []),
            "vb_destroy": (None, [ct.c_void_p]),
            "vb_clear": (None, [ct.c_void_p]),
            "vb_finalize": (ct.c_int, [ct.c_void_p]),
            "vb_style": (None, [ct.c_void_p, ct.c_int, ct.c_int, ct.c_double]),
            "vb_recolor": (None, [ct.c_void_p, ct.c_int, ct.c_uint32]),
            "vb_layer_opacity": (None, [ct.c_void_p, ct.c_int, ct.c_double]),
            "vb_layer_kinds": (None, [ct.c_void_p, ct.c_int, ct.c_int]),
            "vb_object_visibility": (None, [ct.c_void_p, ct.POINTER(ct.c_uint8), ct.c_int]),
            "vb_highlight_objects": (
                None,
                [ct.c_void_p, ct.POINTER(ct.c_int), ct.c_int],
            ),
            "vb_pick_filter": (None, [ct.c_void_p, ct.c_int]),
            "vb_add": (
                ct.c_int,
                [
                    ct.c_void_p,
                    ct.c_int,
                    ct.c_int,
                    ct.c_int,
                    ct.c_int,
                    ct.c_int,
                    ct.c_uint32,
                    ct.c_double,
                    ct.c_int,
                    ct.c_int,
                    ct.POINTER(ct.c_double),
                    ct.c_int,
                    ct.POINTER(ct.c_int),
                    ct.c_int,
                ],
            ),
            "vb_render": (
                ct.c_int,
                [
                    ct.c_void_p,
                    ct.POINTER(ct.c_uint32),
                    ct.c_int,
                    ct.c_int,
                    ct.c_double,
                    ct.c_double,
                    ct.c_double,
                    ct.POINTER(ct.c_uint8),
                    ct.c_int,
                    ct.c_int,
                    ct.c_int,
                    ct.c_int,
                ],
            ),
            "vb_pick": (
                ct.c_int,
                [
                    ct.c_void_p,
                    ct.c_double,
                    ct.c_double,
                    ct.c_double,
                    ct.POINTER(ct.c_uint8),
                    ct.c_int,
                ],
            ),
            "vb_pick_many": (
                ct.c_int,
                [
                    ct.c_void_p,
                    ct.c_double,
                    ct.c_double,
                    ct.c_double,
                    ct.POINTER(ct.c_uint8),
                    ct.c_int,
                    ct.POINTER(ct.c_int),
                    ct.c_int,
                ],
            ),
        }
        for name, (result, args) in signatures.items():
            fn = getattr(self.lib, name)
            fn.restype, fn.argtypes = result, args
        self.handle = self.lib.vb_create()
        if not self.handle:
            raise MemoryError("Cannot create renderer")
        self.board = None
        self.layer_ids = {}
        self.net_ids = {}
        self.visible = (ct.c_uint8 * 1)(1)
        self.layer_opacity = {}
        self.layer_masks = {}
        self.component_indices = {}
        self.highlighted_selection = None
        self.pixels = None
        self.size = (0, 0)
        self.active_layer = ""
        self.pour_mode = 0
        self.pour_opacity = 0.25
        self.hidden_kinds = set()
        self.object_mask = None
        self.object_lookup = {}

    def close(self):
        if getattr(self, "handle", None):
            self.lib.vb_destroy(self.handle)
            self.handle = None

    def __del__(self):
        self.close()

    def set_board(self, board: Board, cancelled=None):
        self.lib.vb_clear(self.handle)
        self.board = board
        self.object_mask = None
        self.object_lookup = {id(obj): index for index, obj in enumerate(board.objects)}
        self.layer_ids = {layer.id: i for i, layer in enumerate(board.layers)}
        self.layer_opacity = {layer.id: 1.0 for layer in board.layers}
        self.layer_masks = {layer.id: ALL_TYPES for layer in board.layers}
        self.component_indices = {}
        self.highlighted_selection = None
        for index, obj in enumerate(board.objects):
            if obj.refdes and obj.kind in ("component", "pad"):
                self.component_indices.setdefault(obj.refdes, []).append(index)
        self.net_ids = {net: i for i, net in enumerate(board.nets)}
        self.visible = (ct.c_uint8 * len(board.layers))(
            *(int(l.visible) for l in board.layers)
        )
        colors = {layer.id: int(layer.color[1:], 16) for layer in board.layers}
        # Copper pours behind routes, components and drills. Object indices remain stable.
        order = {
            "polygon": 0,
            "component": 1,
            "track": 2,
            "silk": 3,
            "outline": 4,
            "pad": 5,
            "via": 6,
            "text": 7,
        }
        priorities = {
            "polygon": 0,
            "component": 1,
            "outline": 2,
            "silk": 2,
            "track": 3,
            "pad": 4,
            "via": 4,
        }
        for idx, obj in sorted(
            enumerate(board.objects), key=lambda pair: order[pair[1].kind]
        ):
            if cancelled and cancelled():
                from ..domain.errors import ImportCancelled

                raise ImportCancelled("已取消 C++ 场景构建")
            if obj.kind == "text" or obj.kind in self.hidden_kinds:
                continue
            rings = [obj.contour(), *obj.holes]
            if obj.drill > 0 and obj.kind in ("pad", "via"):
                rings.append(
                    [
                        (
                            obj.x + obj.drill / 2 * math.cos(i * math.tau / 48),
                            obj.y + obj.drill / 2 * math.sin(i * math.tau / 48),
                        )
                        for i in range(48)
                    ]
                )
            flat = [v for ring in rings for point in ring for v in point]
            offsets = [0]
            for ring in rings:
                offsets.append(offsets[-1] + len(ring))
            xy = (ct.c_double * len(flat))(*flat)
            starts = (ct.c_int * len(offsets))(*offsets)
            filled = obj.kind in ("pad", "via", "polygon")
            alpha = 65 if obj.kind == "polygon" else 255
            color = (alpha << 24) | colors[obj.layer]
            width = obj.width if obj.kind in ("track", "silk", "outline") else 0.08
            if not self.lib.vb_add(
                self.handle,
                idx,
                self.layer_ids[obj.layer],
                self.net_ids.get(obj.net, -1),
                priorities.get(obj.kind, 0),
                TYPE_BITS[obj.kind].bit_length() - 1,
                color,
                width,
                int(filled),
                int(obj.kind not in ("track", "silk", "outline")),
                xy,
                offsets[-1],
                starts,
                len(rings),
            ):
                raise RuntimeError(f"C++ 无法上传对象：{obj.id}")
        if not self.lib.vb_finalize(self.handle):
            raise RuntimeError("C++ 空间索引构建失败")
        self.set_style(active_layer="", pour_mode=0, opacity=0.25)

    def set_layer(self, layer_id: str, visible: bool):
        self.visible[self.layer_ids[layer_id]] = int(visible)

    def set_layer_opacity(self, layer_id: str, opacity: float):
        if not math.isfinite(opacity) or not 0 <= opacity <= 1:
            raise ValueError("Layer opacity must be between 0 and 1")
        self.lib.vb_layer_opacity(self.handle, self.layer_ids[layer_id], opacity)
        self.layer_opacity[layer_id] = opacity

    def set_layer_kinds(self, layer_id: str, mask: int):
        self.layer_masks[layer_id] = mask & ALL_TYPES
        self.lib.vb_layer_kinds(self.handle, self.layer_ids[layer_id], mask)

    def object_visible(self, obj):
        return (
            (self.object_mask is None or self.object_mask[self.object_lookup[id(obj)]])
            and bool(self.visible[self.layer_ids[obj.layer]])
            and self.layer_opacity[obj.layer] > 0
            and bool(self.layer_masks[obj.layer] & TYPE_BITS[obj.kind])
            and not (obj.kind == "polygon" and self.pour_mode == 2)
        )

    def set_object_visibility(self, values=None):
        if values is not None and len(values) != len(self.board.objects):
            raise ValueError("Object visibility count does not match scene")
        self.object_mask = list(values) if values is not None else None
        data = (ct.c_uint8 * len(values))(*(int(v) for v in values)) if values is not None else (ct.c_uint8 * 0)()
        self.lib.vb_object_visibility(self.handle, data, len(data))

    def set_style(self, active_layer=None, pour_mode=None, opacity=None):
        if active_layer is not None:
            self.active_layer = active_layer
        if pour_mode is not None:
            self.pour_mode = pour_mode
        if opacity is not None:
            self.pour_opacity = opacity
        self.lib.vb_style(
            self.handle,
            self.layer_ids.get(self.active_layer, -1),
            self.pour_mode,
            self.pour_opacity,
        )

    def recolor(self, layer_id, color):
        self.lib.vb_recolor(self.handle, self.layer_ids[layer_id], int(color[1:], 16))

    def set_pick_filter(self, mask):
        self.lib.vb_pick_filter(self.handle, mask)

    def render(self, width, height, scale, cx, cy, selected=-1, net="", grid=True):
        if selected != self.highlighted_selection:
            indices = []
            if self.board and 0 <= selected < len(self.board.objects):
                obj = self.board.objects[selected]
                if obj.kind == "component" and obj.refdes:
                    indices = self.component_indices.get(obj.refdes, [])
            objects = (ct.c_int * len(indices))(*indices)
            self.lib.vb_highlight_objects(self.handle, objects, len(indices))
            self.highlighted_selection = selected
        if (width, height) != self.size:
            self.pixels = (ct.c_uint32 * (width * height))()
            self.size = width, height
        ok = self.lib.vb_render(
            self.handle,
            self.pixels,
            width,
            height,
            scale,
            cx,
            cy,
            self.visible,
            len(self.visible),
            selected,
            self.net_ids.get(net, -1),
            int(grid),
        )
        if not ok:
            raise RuntimeError("C++ 渲染失败")
        return self.pixels

    def pick(self, x, y, tolerance):
        return self.lib.vb_pick(
            self.handle, x, y, tolerance, self.visible, len(self.visible)
        )

    def pick_many(self, x, y, tolerance, limit=100):
        if limit < 1 or limit > 1000:
            raise ValueError("Candidate limit must be 1..1000")
        output = (ct.c_int * limit)()
        count = self.lib.vb_pick_many(
            self.handle, x, y, tolerance, self.visible, len(self.visible), output, limit
        )
        return list(output[:count])
