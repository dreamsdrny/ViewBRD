"""Frozen acceptance for mask apertures, copper resizing and physical via spans."""

from ..editing.features import SetOpening, ResizeCopper, SetVia
from ..domain.errors import BoardError
from ..design.features import Via


def run_feature_check(window):
    control = window.layout_editor
    control.show_features()
    before = control.editor.document.to_board()
    form = control.features.opening
    form.x.setValue(3)
    form.y.setValue(5)
    form.radius.setValue(0.5)
    form.shape.setCurrentIndex(form.shape.findData("circle"))
    control.features.shape_command(True, False)
    document = control.editor.document
    opening = next(
        (
            o
            for o in document.shapes.values()
            if o.properties.get("feature") == "opening"
        ),
        None,
    )
    if opening is None or opening.width != 1 or opening.drill != 0:
        raise RuntimeError("Radius 0.5 mask aperture failed")
    control.travel(False)
    if control.editor.document.to_board() != before:
        raise RuntimeError("Opening undo did not restore scene/layer set")
    control.travel(True)
    if not control.execute(
        SetOpening("bottom", 0, 0, shape="polygon", points=((0, 0), (2, 0), (1, 1)))
    ):
        raise RuntimeError("Custom aperture failed")
    document = control.editor.document
    copper = [l for l in document._base.layers if l.kind == "copper"]
    negatives = document._base.import_report.get("negative_layers", [])
    region = next(
        (
            o
            for o in window.board.objects
            if o.kind == "polygon"
            and o.layer not in negatives
            and any(l.id == o.layer for l in copper)
        ),
        None,
    )
    if region is None:
        raise RuntimeError("No positive copper region for acceptance")
    a, b, c, d = region.bounds()
    if not control.execute(ResizeCopper(region.id, (c - a) * 0.95, (d - b) * 0.95)):
        raise RuntimeError("Copper resize failed")
    edited = next(o for o in window.board.objects if o.id == region.id)
    if (
        len(edited.holes) != len(region.holes)
        or abs((edited.bounds()[2] - edited.bounds()[0]) - (c - a) * 0.95) > 1e-7
    ):
        raise RuntimeError("Copper holes or dimensions lost")
    if len(copper) < 4:
        raise RuntimeError("Via acceptance requires at least four actual copper layers")
    net = next(iter(document._nets))
    if not control.execute(
        SetVia(7, 7, 0.6, 0.3, copper[0].id, copper[1].id, net, "blind")
    ):
        raise RuntimeError("Blind via failed")
    if not control.execute(
        SetVia(9, 7, 0.6, 0.3, copper[1].id, copper[2].id, net, "buried")
    ):
        raise RuntimeError("Buried via failed")
    for via in control.editor.document.vias.values():
        actual = [
            o.layer
            for o in window.board.objects
            if o.properties.get("via_id") == via.id
        ]
        if actual != via.layers(copper):
            raise RuntimeError("Via appears outside its layer span")
    try:
        control.editor.document.with_changes(
            vias={
                "bad": Via(
                    "bad", 0, 0, 0.6, 0.3, copper[0].id, copper[-1].id, net, "buried"
                )
            }
        )
    except BoardError:
        pass
    else:
        raise RuntimeError("Invalid buried-to-surface span accepted")
    return {
        "round_opening_radius_mm": 0.5,
        "custom_opening": True,
        "copper_resize_holes_preserved": True,
        "blind_via": True,
        "buried_via": True,
        "via_layer_span_checked": True,
        "invalid_span_rejected": True,
    }
