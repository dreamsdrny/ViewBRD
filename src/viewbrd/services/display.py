"""Display categories reflect imported data, not inferred electrical intent."""

OBJECT_TYPES = (
    ("pad", "Pins", "焊盘"),
    ("via", "Vias", "过孔"),
    ("track", "Traces", "走线"),
    ("polygon", "Shapes", "铜区"),
    ("component", "Parts", "器件轮廓"),
    ("silk", "Silk", "丝印线"),
    ("text", "Text", "文字"),
    ("outline", "Edge", "板框"),
)
TYPE_BITS = {kind: 1 << index for index, (kind, _, _) in enumerate(OBJECT_TYPES)}
ALL_TYPES = sum(TYPE_BITS.values())


def layer_category(layer):
    if layer.kind == "copper":
        return "planes" if layer.role == "plane" else "signals"
    if layer.kind in ("mask", "paste") or layer.id.endswith((".Mask", ".Paste")):
        return "masks"
    if layer.kind == "dielectric":
        return "dielectrics"
    return "other"
