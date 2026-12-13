"""添景（車・人・木・電柱と街灯）を置く。

添景は資料の値ではない見せ方の飾りなので、根拠は要らない。簡単な形で作る。
置いた形（bodies）は、check の 13（建物や柱へのめり込み）にも使う。
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from massing_render.config.model import Config
from massing_render.geometry.mesh import Mesh, cylinder, frustum, oriented_box
from massing_render.geometry.parking import stall_rectangles
from massing_render.geometry.parts import Part, edge_frame
from massing_render.geometry.polygon import Point

Vec3 = tuple[float, float, float]

#: 車の大きさ [m]
CAR_LENGTH = 4.4
CAR_WIDTH = 1.75
CAR_BODY = (0.15, 0.95)
CAR_CABIN = (0.95, 1.45)
CAR_CABIN_LENGTH = 2.3
CAR_CABIN_WIDTH = 1.55
#: 車の色の数（mr_car_0〜）
CAR_COLORS = 6
#: 人の大きさ [m]
PERSON_RADIUS = 0.22
PERSON_HEIGHT = 1.72
#: 木の大きさ [m]
TREE_TRUNK_RADIUS = 0.12
TREE_TRUNK_TOP = 2.2
TREE_CROWN = (2.0, 6.0)
TREE_CROWN_RADIUS = 2.0
#: 電柱と街灯 [m]
POLE_RADIUS = 0.17
POLE_HEIGHT = 10.0
POLE_OFFSET = 0.6  # 敷地の辺から外（歩道）へ
STREETLIGHT_ARM = 1.5
STREETLIGHT_HEIGHT = 8.45  # 灯りの高さ


@dataclass(frozen=True)
class Body:
    """めり込みの判定に使う形。平面の形と、高さの範囲。"""

    name: str
    kind: str  # car・person・tree_trunk・tree_crown・pole
    footprint: list[Point]
    z0: float
    z1: float


@dataclass
class Entourage:
    """置いた添景。"""

    parts: list[Part] = field(default_factory=list)
    bodies: list[Body] = field(default_factory=list)
    #: 街灯の灯りの位置（夜に光を置く）。
    streetlights: list[Vec3] = field(default_factory=list)


def circle(center: Point, radius: float, segments: int = 16) -> list[Point]:
    """円を正多角形で表す。"""
    cx, cy = center
    return [
        (
            cx + radius * math.cos(2 * math.pi * k / segments),
            cy + radius * math.sin(2 * math.pi * k / segments),
        )
        for k in range(segments)
    ]


def _rect(center: Point, along: Point, length: float, width: float) -> list[Point]:
    """center を中心に、along の向きに長さ length、横に width の四角。"""
    ax, ay = along
    cx, cy = -ay, ax
    hl, hw = length / 2, width / 2
    x, y = center
    return [
        (x - ax * hl - cx * hw, y - ay * hl - cy * hw),
        (x + ax * hl - cx * hw, y + ay * hl - cy * hw),
        (x + ax * hl + cx * hw, y + ay * hl + cy * hw),
        (x - ax * hl + cx * hw, y - ay * hl + cy * hw),
    ]


def _box_on(rect: list[Point], z0: float, z1: float) -> Mesh:
    p0, p1, _, p3 = rect
    return oriented_box(
        (p0[0], p0[1], z0),
        (p1[0] - p0[0], p1[1] - p0[1], 0.0),
        (p3[0] - p0[0], p3[1] - p0[1], 0.0),
        (0.0, 0.0, z1 - z0),
    )


def _cars(cfg: Config, ent: Entourage) -> None:
    if cfg.parking is None:
        return
    rng = random.Random(cfg.entourage.seed)
    k = 0
    for row in cfg.parking.rows:
        rects = stall_rectangles(
            row.origin.value, row.angle, row.width.value, row.depth.value, row.count.value
        )
        a = math.radians(row.angle)
        along = (-math.sin(a), math.cos(a))  # 奥行きの向き（列の左）
        for r in rects:
            pick = rng.random()
            color = rng.randrange(CAR_COLORS)
            if pick >= cfg.entourage.cars:
                continue
            k += 1
            center = (sum(p[0] for p in r) / 4, sum(p[1] for p in r) / 4)
            body = _rect(center, along, CAR_LENGTH, CAR_WIDTH)
            cabin = _rect(center, along, CAR_CABIN_LENGTH, CAR_CABIN_WIDTH)
            mesh = Mesh.join([_box_on(body, *CAR_BODY), _box_on(cabin, *CAR_CABIN)])
            name = f"car_{k:03d}"
            ent.parts.append(Part(name, name, "entourage", "car", f"mr_car_{color}", mesh))
            ent.bodies.append(Body(name, "car", body, 0.0, CAR_CABIN[1]))


def _people(cfg: Config, ent: Entourage) -> None:
    for k, (x, y) in enumerate(cfg.entourage.people, start=1):
        name = f"person_{k:02d}"
        mesh = Mesh.join(
            [
                cylinder((x, y), PERSON_RADIUS, 0.0, 1.45, segments=10),
                cylinder((x, y), 0.12, 1.5, PERSON_HEIGHT, segments=10),
            ]
        )
        ent.parts.append(Part(name, name, "entourage", "person", "mr_person", mesh))
        ent.bodies.append(Body(name, "person", circle((x, y), PERSON_RADIUS), 0.0, PERSON_HEIGHT))


def _trees(cfg: Config, ent: Entourage) -> None:
    for k, (x, y) in enumerate(cfg.entourage.trees, start=1):
        name = f"tree_{k:02d}"
        z0, z1 = TREE_CROWN
        zm = z0 + (z1 - z0) * 0.4
        crown = Mesh.join(
            [
                frustum((x, y), TREE_CROWN_RADIUS * 0.5, TREE_CROWN_RADIUS, z0, zm),
                frustum((x, y), TREE_CROWN_RADIUS, TREE_CROWN_RADIUS * 0.15, zm, z1),
            ]
        )
        ent.parts.append(Part(name, name, "entourage", "tree_crown", "mr_leaves", crown))
        ent.parts.append(
            Part(
                f"{name}_trunk",
                name,
                "entourage",
                "tree_trunk",
                "mr_trunk",
                cylinder((x, y), TREE_TRUNK_RADIUS, 0.0, TREE_TRUNK_TOP, segments=8),
            )
        )
        ent.bodies.append(
            Body(
                f"{name}_trunk",
                "tree_trunk",
                circle((x, y), TREE_TRUNK_RADIUS),
                0.0,
                TREE_TRUNK_TOP,
            )
        )
        ent.bodies.append(Body(name, "tree_crown", circle((x, y), TREE_CROWN_RADIUS), z0, z1))


def _poles(cfg: Config, ent: Entourage) -> None:
    if not cfg.entourage.utility_poles:
        return
    spacing = cfg.entourage.pole_spacing
    k = 0
    for e in cfg.site.road_edges:
        fr = edge_frame(cfg.site.outline.value, e)
        s = spacing / 2
        while s < fr.length:
            k += 1
            x, y, _ = fr.at(s, POLE_OFFSET, 0.0)
            pole = f"utility_pole_{k:02d}"
            ent.parts.append(
                Part(
                    pole,
                    pole,
                    "entourage",
                    "pole",
                    "mr_pole",
                    cylinder((x, y), POLE_RADIUS, 0.0, POLE_HEIGHT),
                )
            )
            ent.bodies.append(Body(pole, "pole", circle((x, y), POLE_RADIUS), 0.0, POLE_HEIGHT))
            # 街灯: 道路の側（外向き）へ腕を伸ばし、先に灯りの箱
            arm = fr.box(
                s - 0.04,
                s + 0.04,
                POLE_OFFSET,
                POLE_OFFSET + STREETLIGHT_ARM,
                STREETLIGHT_HEIGHT + 0.1,
                STREETLIGHT_HEIGHT + 0.18,
            )
            lamp = fr.box(
                s - 0.15,
                s + 0.15,
                POLE_OFFSET + STREETLIGHT_ARM - 0.25,
                POLE_OFFSET + STREETLIGHT_ARM + 0.25,
                STREETLIGHT_HEIGHT,
                STREETLIGHT_HEIGHT + 0.1,
            )
            light = f"streetlight_{k:02d}"
            ent.parts.append(
                Part(light, light, "entourage", "streetlight", "mr_lamp", Mesh.join([arm, lamp]))
            )
            ent.streetlights.append(fr.at(s, POLE_OFFSET + STREETLIGHT_ARM, STREETLIGHT_HEIGHT))
            s += spacing


def place_entourage(cfg: Config) -> Entourage:
    """添景を全部置く。"""
    ent = Entourage()
    _cars(cfg, ent)
    _people(cfg, ent)
    _trees(cfg, ent)
    _poles(cfg, ent)
    return ent
