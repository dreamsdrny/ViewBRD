"""Read-only virtual-layer scenes reusing the existing C++ renderer."""

from dataclasses import replace

from ..domain.model import Board, Entity, Layer

COLORS = {"unchanged": "#6c7b87", "added": "#54e795", "deleted": "#ff6978", "modified": "#ffd16b",
          "unresolved": "#c29aff", "unsupported": "#f1a45d", "region": "#72d9ff"}


def make_display_board(result, mode):
    layers, objects, metadata, lookup = [], [], {}, {}

    def layer_id(side, source_layer, status, color, source_kind):
        key = (side, source_layer, status)
        if key not in lookup:
            lid = f"compare/{len(lookup)}"
            lookup[key] = lid
            metadata[lid] = {"side": side, "source_layer": source_layer, "status": status, "source_kind": source_kind}
            layers.append(Layer(lid, f"{side} / {source_layer} / {status}", color, visible=True))
        return lookup[key]

    for side, board, states in (("baseline", result.baseline, result.before_status), ("target", result.target, result.after_status)):
        if mode == "baseline" and side != "baseline" or mode == "target" and side != "target":
            continue
        kinds = {l.id: l.kind for l in board.layers}
        for index, obj in enumerate(board.objects):
            negative = obj.layer in board.import_report.get("negative_layers", [])
            status = states.get(index, "unsupported" if negative else "unchanged")
            if mode == "overlay" and side == "target" and status == "unchanged":
                continue
            color = COLORS[status]
            if mode == "overlay" and status == "modified":
                color = COLORS["deleted" if side == "baseline" else "added"]
            lid = layer_id(side, obj.layer, status, color, kinds[obj.layer])
            objects.append(replace(obj, id=f"{side}:{index}", layer=lid))
    if not layers:
        layers.append(Layer("empty", "无可显示对象", COLORS["unchanged"]))
        metadata["empty"] = {"side": "baseline", "source_layer": "", "status": "unchanged", "source_kind": ""}
    board = Board(f"{result.baseline.name} → {result.target.name}", layers, objects,
                  warnings=["版本核对只读显示；所有坐标为基准坐标系（目标可能显式对齐）。"])
    return board, metadata


def region_board(difference):
    layers = [Layer(status, status, COLORS[status]) for status in ("added", "deleted")]
    objects = [Entity(f"region-{i}", "polygon" if region["type"] == "polygon" else "outline", region["status"],
                      points=region["points"], holes=region.get("holes", []), width=0.04 if region["type"] == "line" else 0)
               for i, region in enumerate(difference.regions)]
    return Board("局部几何增删", layers, objects)
