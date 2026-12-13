"""建物と敷地の部品の形を作る（本体・外装・立体・屋根・看板・敷地・道路・駐車の白線・周りの建物・地面）。

Blender にはここで作った形をそのまま置く。名前は Blender のオブジェクトの名前と完全に一致させる。

- ``name``: オブジェクトの名前（ほかと重ならない）
- ``part``: 名前つきパース・指摘の表で見せる部品の名前。窓枠は ``body_glass0``、パラペットは屋根の名前
- ``category``: 白模型の色分けや、添景のめり込みの判定に使う大まかな分け
- ``role``: 夜の光や材料の既定を決めるための役目（glass・frame・sign など）
- ``material``: 材料の名前。条件ファイルの materials か、道具の既定（``mr_`` で始まる）

寸法の既定（窓枠の幅、パラペットの厚みなど）は資料の値ではなく見せ方のための値で、この先頭にまとめる。
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from massing_render.config.model import Config, Facade, Roof
from massing_render.geometry.mesh import (
    Mesh,
    cylinder,
    oriented_box,
    plane,
    prism,
    shell,
)
from massing_render.geometry.polygon import Point, edge_length, is_ccw, offset_ring

#: 窓枠の幅 [m]
FRAME_WIDTH = 0.06
#: 方立の幅 [m]
MULLION_WIDTH = 0.05
#: ガラスの厚みと、壁からの離れ [m]
GLASS_THICKNESS = 0.02
GLASS_GAP = 0.005
#: ルーバーの羽の厚みと、既定の間隔 [m]
LOUVER_THICKNESS = 0.04
LOUVER_PITCH = 0.3
#: パラペットの厚み、笠木の高さ・外への出 [m]
PARAPET_THICKNESS = 0.2
COPING_HEIGHT = 0.05
COPING_OVERHANG = 0.03
#: 平らな屋根の仕上げの厚み、勾配屋根の厚み [m]
FLAT_ROOF_THICKNESS = 0.02
SLOPED_ROOF_THICKNESS = 0.15
#: ポール看板の柱の半径、板の厚み [m]
POLE_SIGN_RADIUS = 0.15
SIGN_BOARD_THICKNESS = 0.3
#: 駐車の白線の幅と、敷地の面からの厚み [m]
PARKING_LINE_WIDTH = 0.12
#: 敷地の面の高さ、道路の面の下端 [m]
SITE_TOP = 0.01
PAVEMENT_BOTTOM = -0.05
#: 地面の大きさ（一辺）と高さ [m]
GROUND_SIZE = 2000.0
GROUND_Z = -0.06

#: 道具の既定の材料の名前。条件ファイルの材料は mr_ で始められない（config/names.py）。
DEFAULT_MATERIAL = {
    "wall": "mr_wall",
    "glass": "mr_glass",
    "frame": "mr_frame",
    "louver": "mr_louver",
    "sign": "mr_sign",
    "panel": "mr_panel",
    "canopy": "mr_canopy",
    "coping": "mr_coping",
    "roof": "mr_roof",
    "sign_board": "mr_sign_board",
    "pole": "mr_pole",
    "site": "mr_paving",
    "road": "mr_asphalt",
    "sidewalk": "mr_sidewalk",
    "parking_line": "mr_parking_line",
    "surrounding": "mr_surrounding",
    "ground": "mr_ground",
}


@dataclass
class Part:
    """Blender に置く1つのオブジェクト。"""

    name: str
    part: str
    category: str
    role: str
    material: str
    mesh: Mesh


@dataclass(frozen=True)
class EdgeFrame:
    """外形の辺に沿った座標の取り方。点 = start + t*s + n*o（s は辺に沿う距離、o は外への距離）。"""

    start: Point
    t: Point  # 辺の向き（単位）
    n: Point  # 外向き（単位）
    length: float

    def at(self, s: float, o: float, z: float) -> tuple[float, float, float]:
        """辺に沿って s、外へ o、高さ z の点。"""
        return (
            self.start[0] + self.t[0] * s + self.n[0] * o,
            self.start[1] + self.t[1] * s + self.n[1] * o,
            z,
        )

    def box(self, s0: float, s1: float, o0: float, o1: float, z0: float, z1: float) -> Mesh:
        """辺に沿って s0〜s1、外へ o0〜o1、高さ z0〜z1 の箱。"""
        tx, ty = self.t
        nx, ny = self.n
        return oriented_box(
            self.at(s0, o0, z0),
            (tx * (s1 - s0), ty * (s1 - s0), 0.0),
            (nx * (o1 - o0), ny * (o1 - o0), 0.0),
            (0.0, 0.0, z1 - z0),
        )


def edge_frame(ring: Sequence[Point], index: int) -> EdgeFrame:
    """外形の辺 index の座標の取り方。外向きは点の向き（時計回りか）から決める。"""
    p = ring[index]
    q = ring[(index + 1) % len(ring)]
    length = edge_length(ring, index)
    t = ((q[0] - p[0]) / length, (q[1] - p[1]) / length)
    # 反時計回りなら右が外、時計回りなら左が外
    n = (t[1], -t[0]) if is_ccw(list(ring)) else (-t[1], t[0])
    return EdgeFrame(start=(p[0], p[1]), t=t, n=n, length=length)


# --- 外装 ---------------------------------------------------------------------


def _facade_parts(cfg: Config, i: int, f: Facade) -> list[Part]:
    frame = edge_frame(cfg.building.outline.value, f.edge)
    a, b = f.along.value
    z0, z1 = f.z.value
    d = f.projection
    name = f"body_{f.kind}{i}"
    mat = f.material or DEFAULT_MATERIAL[f.kind]

    if f.kind == "glass":
        pane = frame.box(a, b, GLASS_GAP, GLASS_GAP + GLASS_THICKNESS, z0, z1)
        members = [
            frame.box(a, b, 0, d, z0, z0 + FRAME_WIDTH),
            frame.box(a, b, 0, d, z1 - FRAME_WIDTH, z1),
            frame.box(a, a + FRAME_WIDTH, 0, d, z0, z1),
            frame.box(b - FRAME_WIDTH, b, 0, d, z0, z1),
        ]
        panes = f.panes or 1
        for k in range(1, panes):
            c = a + (b - a) * k / panes
            members.append(frame.box(c - MULLION_WIDTH / 2, c + MULLION_WIDTH / 2, 0, d, z0, z1))
        return [
            Part(name, name, "facade", "glass", mat, pane),
            Part(
                f"{name}_frame",
                name,
                "facade",
                "frame",
                DEFAULT_MATERIAL["frame"],
                Mesh.join(members),
            ),
        ]
    if f.kind == "louver":
        pitch = f.pitch or LOUVER_PITCH
        fins = []
        k = 0
        while a + k * pitch + LOUVER_THICKNESS <= b + 1e-9:
            s = a + k * pitch
            fins.append(frame.box(s, s + LOUVER_THICKNESS, 0, d, z0, z1))
            k += 1
        return [Part(name, name, "facade", "louver", mat, Mesh.join(fins))]
    # sign・panel・canopy は、壁から出の分だけの箱
    return [Part(name, name, "facade", f.kind, mat, frame.box(a, b, 0, d, z0, z1))]


# --- 屋根 ---------------------------------------------------------------------


def _base_outline(cfg: Config, part: str) -> list[Point]:
    if part == "body":
        return cfg.building.outline.value
    v = cfg.volume(part)
    assert v is not None  # 読み込みで確かめてある
    return cfg.volume_outline(v)


def _base_material(cfg: Config, part: str) -> str:
    if part == "body":
        return cfg.building.material or DEFAULT_MATERIAL["wall"]
    v = cfg.volume(part)
    return (v.material if v else None) or DEFAULT_MATERIAL["wall"]


def roof_heights(cfg: Config, roof: Roof, points: Sequence[Point]) -> list[float]:
    """勾配屋根の、点ごとの屋根の面の高さ。

    起点の辺からの内向きの距離 d を、載せる部品の外形の中でいちばん遠い距離 dmax で割り、
    起点の高さから終わりの高さへ直線で変える。起点の辺の外（d < 0）は起点の高さ、
    dmax より遠い点は終わりの高さに抑える（凹んだ外形で、屋根が起点より下がらないように）。
    """
    assert roof.slope is not None
    base = _base_outline(cfg, roof.on)
    fr = edge_frame(base, roof.slope.edge)
    inward = (-fr.n[0], -fr.n[1])

    def dist(p: Point) -> float:
        return (p[0] - fr.start[0]) * inward[0] + (p[1] - fr.start[1]) * inward[1]

    dmax = max(dist(p) for p in base)
    z0, z1 = roof.slope.start.value, roof.slope.end.value
    return [z0 + (z1 - z0) * min(max(dist(p) / dmax, 0.0), 1.0) for p in points]


def _roof_parts(cfg: Config, roof: Roof) -> list[Part]:
    base = _base_outline(cfg, roof.on)
    base_top = cfg.base_top(roof.on)
    assert base_top is not None
    top = roof.parapet_top.value
    parts: list[Part] = []
    has_parapet = top > base_top + 1e-9
    if has_parapet:
        coping_bottom = max(base_top, top - COPING_HEIGHT)
        if coping_bottom > base_top + 1e-9:
            parts.append(
                Part(
                    f"{roof.name}_parapet",
                    roof.name,
                    "roof",
                    "parapet",
                    _base_material(cfg, roof.on),
                    shell(base, PARAPET_THICKNESS, base_top, coping_bottom),
                )
            )
        parts.append(
            Part(
                f"{roof.name}_coping",
                roof.name,
                "roof",
                "coping",
                DEFAULT_MATERIAL["coping"],
                shell(
                    offset_ring(base, -COPING_OVERHANG),
                    PARAPET_THICKNESS + 2 * COPING_OVERHANG,
                    coping_bottom,
                    top,
                ),
            )
        )
    inner = offset_ring(base, PARAPET_THICKNESS) if has_parapet else list(base)
    if roof.slope is not None:
        zs = roof_heights(cfg, roof, inner)
        mesh = prism(inner, [z - SLOPED_ROOF_THICKNESS for z in zs], zs)
    else:
        mesh = prism(inner, base_top, base_top + FLAT_ROOF_THICKNESS)
    parts.append(Part(roof.name, roof.name, "roof", "roof", DEFAULT_MATERIAL["roof"], mesh))
    return parts


# --- 看板・敷地・道路・駐車場・周り --------------------------------------------


def _sign_parts(cfg: Config) -> list[Part]:
    front = edge_frame(cfg.building.outline.value, cfg.building.front_edge)
    parts = []
    for s in cfg.signs:
        x, y = s.position.value
        w, h = s.board.value
        top = s.height.value
        t, n = front.t, front.n
        origin = (
            x - t[0] * w / 2 - n[0] * SIGN_BOARD_THICKNESS / 2,
            y - t[1] * w / 2 - n[1] * SIGN_BOARD_THICKNESS / 2,
            top - h,
        )
        board = oriented_box(
            origin,
            (t[0] * w, t[1] * w, 0.0),
            (n[0] * SIGN_BOARD_THICKNESS, n[1] * SIGN_BOARD_THICKNESS, 0.0),
            (0.0, 0.0, h),
        )
        parts.append(
            Part(s.name, s.name, "sign", "sign_board", DEFAULT_MATERIAL["sign_board"], board)
        )
        parts.append(
            Part(
                f"{s.name}_pole",
                s.name,
                "sign",
                "pole",
                DEFAULT_MATERIAL["pole"],
                cylinder((x, y), POLE_SIGN_RADIUS, 0.0, top - h + 0.1),
            )
        )
    return parts


def _parking_lines(cfg: Config) -> list[Part]:
    if cfg.parking is None:
        return []
    lines = []
    for row in cfg.parking.rows:
        n = row.count.value
        if n == 0:
            continue
        w, depth = row.width.value, row.depth.value
        a = math.radians(row.angle)
        u = (math.cos(a), math.sin(a))
        left = (-u[1], u[0])
        ox, oy = row.origin.value
        # 区画の境の線は count + 1 本
        for k in range(n + 1):
            cx, cy = ox + u[0] * w * k, oy + u[1] * w * k
            origin = (
                cx - u[0] * PARKING_LINE_WIDTH / 2,
                cy - u[1] * PARKING_LINE_WIDTH / 2,
                SITE_TOP,
            )
            lines.append(
                oriented_box(
                    origin,
                    (u[0] * PARKING_LINE_WIDTH, u[1] * PARKING_LINE_WIDTH, 0.0),
                    (left[0] * depth, left[1] * depth, 0.0),
                    (0.0, 0.0, 0.004),
                )
            )
    if not lines:
        return []
    return [
        Part(
            "parking_lines",
            "parking_lines",
            "parking",
            "parking_line",
            DEFAULT_MATERIAL["parking_line"],
            Mesh.join(lines),
        )
    ]


def _ground(cfg: Config) -> Part:
    xs = [p[0] for p in cfg.site.outline.value]
    ys = [p[1] for p in cfg.site.outline.value]
    cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
    h = GROUND_SIZE / 2
    ring = [(cx - h, cy - h), (cx + h, cy - h), (cx + h, cy + h), (cx - h, cy + h)]
    return Part(
        "ground", "ground", "ground", "ground", DEFAULT_MATERIAL["ground"], plane(ring, GROUND_Z)
    )


# --- 全体 ---------------------------------------------------------------------


def build_parts(cfg: Config) -> list[Part]:
    """建物と敷地の部品を全部作る（添景は geometry/entourage.py）。"""
    b = cfg.building
    parts = [
        Part(
            "body",
            "body",
            "building",
            "wall",
            b.material or DEFAULT_MATERIAL["wall"],
            prism(b.outline.value, 0.0, b.height.value),
        )
    ]
    for i, f in enumerate(b.facades):
        parts += _facade_parts(cfg, i, f)
    for v in cfg.volumes:
        outline = cfg.volume_outline(v)
        mesh = (
            shell(outline, v.shell, v.bottom.value, v.top.value)
            if v.shell
            else prism(outline, v.bottom.value, v.top.value)
        )
        role = "canopy" if v.kind == "canopy" else "volume"
        default = DEFAULT_MATERIAL["canopy"] if v.kind == "canopy" else DEFAULT_MATERIAL["wall"]
        parts.append(Part(v.name, v.name, "building", role, v.material or default, mesh))
    for roof in cfg.roofs:
        parts += _roof_parts(cfg, roof)
    parts += _sign_parts(cfg)
    parts.append(
        Part(
            "site",
            "site",
            "site",
            "site",
            DEFAULT_MATERIAL["site"],
            prism(cfg.site.outline.value, PAVEMENT_BOTTOM, SITE_TOP),
        )
    )
    for i, r in enumerate(cfg.roads):
        name = r.name or f"{r.kind}_{i}"
        top = r.step.value if r.step is not None else 0.0
        parts.append(
            Part(
                name,
                name,
                "road",
                r.kind,
                DEFAULT_MATERIAL[r.kind],
                prism(r.outline.value, PAVEMENT_BOTTOM, top),
            )
        )
    parts += _parking_lines(cfg)
    for s in cfg.surroundings:
        parts.append(
            Part(
                s.name,
                s.name,
                "surrounding",
                "surrounding",
                DEFAULT_MATERIAL["surrounding"],
                prism(s.outline.value, 0.0, s.height.value),
            )
        )
    parts.append(_ground(cfg))
    return parts
