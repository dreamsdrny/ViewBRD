"""Deterministic synthetic board for development — never presented as a real BRD."""

from .domain.model import Board, Entity, Layer


def demo_board() -> Board:
    layers = [
        Layer("TOP", "Top · 顶层铜", "#f47778"),
        Layer("INNER1", "Inner 1 · GND", "#c6a961", visible=False),
        Layer("INNER2", "Inner 2 · Power", "#a38fe8", visible=False),
        Layer("BOTTOM", "Bottom · 底层铜", "#60a5ed"),
        Layer("SILK_TOP", "Silkscreen · 顶层丝印", "#c6d5dd", "technical"),
        Layer("OUTLINE", "Board outline · 板框", "#e9d7a3", "outline"),
    ]
    objects = []

    def add(kind, layer, **kwargs):
        obj = Entity(f"demo-{len(objects) + 1}", kind, layer, **kwargs)
        objects.append(obj)
        return obj

    add(
        "outline",
        "OUTLINE",
        points=[(0, 0), (100, 0), (100, 65), (0, 65), (0, 0)],
        width=0.15,
    )
    add(
        "polygon",
        "TOP",
        net="GND",
        points=[(2, 2), (98, 2), (98, 63), (2, 63)],
        holes=[[(25, 18), (77, 18), (77, 49), (25, 49)]],
    )
    add("polygon", "INNER1", net="GND", points=[(1, 1), (99, 1), (99, 64), (1, 64)])
    add("polygon", "INNER2", net="+3V3", points=[(8, 8), (92, 8), (92, 58), (8, 58)])
    add("text", "SILK_TOP", x=7, y=58, text="Evan_View / SENSOR HUB")
    add("text", "SILK_TOP", x=7, y=54, text="4-LAYER   REV A   •   SYNTHETIC DEMO")

    def component(ref, package, x, y, w, h, rotation=0):
        add(
            "component",
            "SILK_TOP",
            x=x,
            y=y,
            width=w,
            height=h,
            refdes=ref,
            package=package,
            rotation=rotation,
        )
        add("text", "SILK_TOP", x=x - w / 2, y=y + h / 2 + 1.7, text=ref)

    component("U1", "LQFP-48", 51, 33, 13, 13)
    for side in range(4):
        for pin in range(12):
            offset = (pin - 5.5) * 0.8
            x, y = [
                (51 + offset, 40.2),
                (58.2, 33 - offset),
                (51 - offset, 25.8),
                (43.8, 33 + offset),
            ][side]
            net = [
                "GND",
                "+3V3",
                "SPI_CLK",
                "SPI_MOSI",
                "SPI_MISO",
                "I2C_SDA",
                "I2C_SCL",
                "RESET",
            ][pin % 8]
            add(
                "pad",
                "TOP",
                x=x,
                y=y,
                width=0.42,
                height=1.8,
                rotation=90 if side % 2 else 0,
                net=net,
                refdes="U1",
                pin=str(side * 12 + pin + 1),
            )
            target = [
                (x, 47 + pin * 0.22),
                (68 + pin * 0.25, y),
                (x, 16 - pin * 0.22),
                (33 - pin * 0.25, y),
            ][side]
            mid = ((x + target[0]) / 2, (y + target[1]) / 2)
            add("track", "TOP", points=[(x, y), mid, target], width=0.18, net=net)
            add(
                "via",
                "TOP",
                x=target[0],
                y=target[1],
                width=0.65,
                drill=0.3,
                shape="circle",
                net=net,
            )
            add(
                "via",
                "BOTTOM",
                x=target[0],
                y=target[1],
                width=0.65,
                drill=0.3,
                shape="circle",
                net=net,
            )
    for ref, x, y in [("U2", 79, 34), ("U3", 22, 32)]:
        component(ref, "SOIC-8", x, y, 6, 7)
        for i in range(8):
            px, py = x + (-3.8 if i < 4 else 3.8), y + (i % 4 - 1.5) * 1.27
            add(
                "pad",
                "TOP",
                x=px,
                y=py,
                width=1.9,
                height=0.65,
                refdes=ref,
                pin=str(i + 1),
                net=["GND", "+3V3", "I2C_SDA", "I2C_SCL"][i % 4],
            )
    component("J1", "HEADER-2x6", 13, 12, 16, 7)
    for i in range(12):
        x, y = 6.65 + (i % 6) * 2.54, 10.73 + (i // 6) * 2.54
        net = ["GND", "+3V3", "SPI_CLK", "SPI_MOSI", "SPI_MISO", "RESET"][i % 6]
        for layer in ("TOP", "BOTTOM"):
            add(
                "pad",
                layer,
                x=x,
                y=y,
                width=1.7,
                height=1.7,
                drill=0.9,
                shape="rect" if i == 0 else "circle",
                refdes="J1",
                pin=str(i + 1),
                net=net,
            )
        add(
            "track",
            "BOTTOM",
            points=[(x, y), (x + 7, y + 7), (40 + i * 1.2, 20 + i * 0.6)],
            width=0.32,
            net=net,
        )
    component("J2", "USB-C", 89, 12, 12, 7)
    for i in range(12):
        add(
            "pad",
            "TOP",
            x=85.7 + i * 0.6,
            y=15.5,
            width=0.32,
            height=1.6,
            refdes="J2",
            pin=str(i + 1),
            net=["GND", "VBUS", "USB_D+", "USB_D-"][i % 4],
        )
    for i in range(14):
        x, y = 31 + i % 7 * 6, 7 if i < 7 else 57
        ref = f"C{i + 1}"
        component(ref, "C_0603", x, y, 2.2, 1.5)
        for sign, net in [(-1, "+3V3"), (1, "GND")]:
            add(
                "pad",
                "TOP",
                x=x + sign * 0.9,
                y=y,
                width=0.8,
                height=1.1,
                refdes=ref,
                pin="1" if sign < 0 else "2",
                net=net,
            )
    for x, y in [(5, 5), (95, 5), (5, 60), (95, 60)]:
        add(
            "pad",
            "OUTLINE",
            x=x,
            y=y,
            width=4.4,
            drill=3.2,
            shape="circle",
            properties={"type": "NPTH mounting hole"},
        )
    return Board(
        "SENSOR HUB · 4-layer demo",
        layers,
        objects,
        "内置合成演示板（非真实 BRD）",
        ["这是合成演示数据，仅用于展示交互，不代表真实 PCB 设计。"],
    )
