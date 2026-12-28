"""One-to-one layer pairs and explicit difference attribution, including renames."""

from dataclasses import dataclass


@dataclass(frozen=True)
class LayerPair:
    baseline: str | None
    target: str | None
    baseline_name: str = ""
    target_name: str = ""
    kind: str = ""

    @property
    def key(self):
        return self.baseline if self.baseline is not None else "target:" + self.target

    @property
    def label(self):
        if self.baseline is None:
            return "目标独有 / " + self.target
        if self.target is None:
            return "基准未映射 / " + self.baseline
        return self.baseline if self.baseline == self.target else self.baseline + " → " + self.target


def layer_pairs(result):
    targets = {l.id: l for l in result.target.layers}
    pairs = []
    for layer in result.baseline.layers:
        target = result.layer_mapping.get(layer.id)
        pairs.append(LayerPair(layer.id, target, layer.name, targets[target].name if target else "", layer.kind))
    for layer in result.target.layers:
        if layer.id not in result.layer_mapping.values():
            pairs.append(LayerPair(None, layer.id, "", layer.name, layer.kind))
    return pairs


def difference_on_layer(d, pair):
    if pair.baseline and pair.baseline in d.before.get("layers", []):
        return True
    if pair.target and pair.target in d.after.get("layers", []):
        return True
    # Region jobs use mapped target layer names, or explicit unmapped prefixes.
    if d.status == "region" or d.kind == "copper" or d.id.startswith(("region-error-", "region-limit-")):
        layer = d.after.get("layer") or d.before.get("layer")
        return layer in {v for v in (pair.target, "baseline-unmapped:" + pair.baseline if pair.baseline else None) if v}
    if d.kind == "layer":
        if d.id == "layer-order":
            return pair.kind == "copper"
        return d.label in {pair.baseline, pair.target}
    return ((pair.baseline is not None and d.before.get("layer") == pair.baseline)
            or (pair.target is not None and d.after.get("layer") == pair.target))


def difference_numbers(result):
    """Same review IDs in Excel, SVG and GUI, independent of current sort/filter."""
    return {d.id: f"D{index + 1:05d}" for index, d in enumerate(result.differences)}
