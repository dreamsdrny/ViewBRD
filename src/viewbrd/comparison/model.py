"""Comparison contracts. Input Board objects are borrowed, never modified."""

from dataclasses import asdict, dataclass, field, fields
import math

from ..domain.errors import BoardError
from ..domain.model import Board, Entity

ALGORITHM_VERSION = 3


def valid_number(value, maximum):
    return type(value) in (float, int) and math.isfinite(value) and abs(value) <= maximum


@dataclass(frozen=True)
class RigidAlignment:
    """Explicit target -> baseline transform, rotation around world origin."""

    dx: float = 0.0
    dy: float = 0.0
    angle: float = 0.0
    anchors: tuple[tuple[str, str], ...] = ()
    residual_mm: float | None = None

    def point(self, x, y):
        a = math.radians(self.angle)
        c, s = math.cos(a), math.sin(a)
        return x * c - y * s + self.dx, x * s + y * c + self.dy

    def validate(self):
        if any(not valid_number(v, 1_000_000) for v in (self.dx, self.dy, self.angle)):
            raise BoardError("对齐参数必须是有限数字，范围 ±1,000,000")
        if self.residual_mm is not None and (not valid_number(self.residual_mm, 1_000_000) or self.residual_mm < 0):
            raise BoardError("对齐残差无效")


@dataclass(frozen=True)
class ComparisonOptions:
    position_tolerance_mm: float = 0.001
    dimension_tolerance_mm: float = 0.0001
    angle_tolerance_deg: float = 0.001
    geometry_tolerance_mm: float = 0.001
    match_radius_mm: float = 1.0
    alignment: RigidAlignment = field(default_factory=RigidAlignment)
    layer_mapping: dict[str, str] | None = None
    region_diff: bool = True

    def validate(self):
        if not isinstance(self.alignment, RigidAlignment):
            raise BoardError("坐标对齐参数类型无效")
        self.alignment.validate()
        for key in ("position_tolerance_mm", "dimension_tolerance_mm", "angle_tolerance_deg", "geometry_tolerance_mm", "match_radius_mm"):
            value = getattr(self, key)
            if not valid_number(value, 1000) or value < 0:
                raise BoardError(f"对比选项 {key} 必须在 0–1000 范围内")
        if self.match_radius_mm <= 0:
            raise BoardError("候选匹配半径必须大于 0")
        if type(self.region_diff) is not bool:
            raise BoardError("区域差分开关必须是布尔值")
        if self.layer_mapping is not None and (not isinstance(self.layer_mapping, dict) or
                any(not isinstance(k, str) or not isinstance(v, str) for k, v in self.layer_mapping.items())):
            raise BoardError("图层映射必须是图层名称的一对一字典")


@dataclass(frozen=True)
class Record:
    key: str
    kind: str
    indices: tuple[int, ...]
    entities: tuple[Entity, ...]
    refdes: str = ""
    pin: str = ""

    @property
    def label(self):
        return f"{self.refdes}.{self.pin}" if self.pin else self.refdes or self.key


@dataclass
class Difference:
    id: str
    status: str
    kind: str
    label: str
    before: dict = field(default_factory=dict)
    after: dict = field(default_factory=dict)
    fields: list[str] = field(default_factory=list)
    before_indices: tuple[int, ...] = ()
    after_indices: tuple[int, ...] = ()
    bounds: tuple[float, float, float, float] | None = None
    parent_id: str = ""
    note: str = ""
    # Localized symmetric differences, not manufactured copper certification.
    regions: list[dict] = field(default_factory=list)


@dataclass
class ComparisonResult:
    baseline: Board
    target: Board
    options: ComparisonOptions
    layer_mapping: dict[str, str]
    differences: list[Difference]
    before_status: dict[int, str]
    after_status: dict[int, str]
    limitations: list[str]
    sources: dict = field(default_factory=dict)
    ignored: dict = field(default_factory=dict)

    def report(self):
        from collections import Counter
        from .insights import enrich_report, inventory
        from .. import __version__

        report = {
            "schema": "viewbrd-comparison-1",
            "algorithm_version": ALGORITHM_VERSION,
            "software_version": __version__,
            "scope": "imported-design-subset; not DRC or manufacturing signoff",
            "baseline": self.baseline.name,
            "target": self.target.name,
            "sources": self.sources,
            "options": asdict(self.options),
            "layer_mapping": self.layer_mapping,
            "summary": dict(Counter(d.status for d in self.differences if not d.parent_id)),
            "ignored_within_tolerance": self.ignored,
            "limitations": self.limitations,
            "import_quality": {"baseline": self.baseline.import_report, "target": self.target.import_report},
            # Immutable geometry lists can be serialized directly. asdict would
            # deep-copy millions of coordinates before JSON even starts writing.
            "differences": [{f.name: getattr(d, f.name) for f in fields(d)} for d in self.differences],
        }
        report["inventory"] = {"baseline": inventory(self.baseline), "target": inventory(self.target)}
        return enrich_report(report)
