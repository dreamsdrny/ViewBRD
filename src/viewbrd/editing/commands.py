"""Commands produce validated candidate documents, never mutate the live document."""

from dataclasses import dataclass, replace
from uuid import uuid4

from ..domain.errors import BoardError
from ..domain.model import Entity
from ..design.geometry import coordinate, route_points


@dataclass(frozen=True)
class SetPlacement:
    component_id: str
    x: float
    y: float
    rotation: float
    label: str = "移动/旋转元件"

    def apply(self, document):
        pose = document.placements.get(self.component_id)
        if pose is None or pose.locked:
            raise BoardError("元件不存在或已锁定")
        updated = replace(
            pose,
            x=coordinate(self.x),
            y=coordinate(self.y),
            rotation=coordinate(self.rotation) % 360,
        )
        poses = {**document.placements, pose.id: updated}
        return document.with_changes(placements=poses)


@dataclass(frozen=True)
class SetLocked:
    component_id: str
    locked: bool
    label: str = "锁定/解锁元件"

    def apply(self, document):
        pose = document.placements.get(self.component_id)
        if pose is None or type(self.locked) is not bool:
            raise BoardError("元件或锁定状态无效")
        return document.with_changes(
            placements={
                **document.placements,
                pose.id: replace(pose, locked=self.locked),
            }
        )


@dataclass(frozen=True)
class AddTrack:
    layer: str
    net: str
    start: tuple
    end: tuple
    width: float = 0.25
    label: str = "添加 45° 走线"

    def apply(self, document):
        if self.net not in document._nets:
            raise BoardError("请选择已有网络；不猜测电气连接")
        entity = Entity(
            "edit-track-" + uuid4().hex,
            "track",
            self.layer,
            net=self.net,
            points=route_points(self.start, self.end),
            width=self.width,
            properties={"created_by": "evan-layout", "unverified_route": True},
        )
        return document.with_changes(routes={**document.routes, entity.id: entity})


@dataclass(frozen=True)
class DeleteTrack:
    entity_id: str
    label: str = "删除新增走线"

    def apply(self, document):
        if self.entity_id not in document.routes:
            raise BoardError("首版仅允许删除本程序新增走线，不删除导入的原板对象")
        routes = dict(document.routes)
        del routes[self.entity_id]
        return document.with_changes(routes=routes)
