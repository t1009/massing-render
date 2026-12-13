"""立体（メッシュ）を作る。Blender にはここで作った頂点と面をそのまま渡す。

- 頂点は (x, y, z) [m]、面は頂点の番号の並び。面の向きは外向き（外から見て反時計回り）
- 立体は閉じている（どの辺もちょうど2つの面で使われる）。テストで確かめる
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

from massing_render.geometry.polygon import Point, is_ccw, offset_ring

Vec3 = tuple[float, float, float]


@dataclass
class Mesh:
    """頂点と面。"""

    vertices: list[Vec3] = field(default_factory=list)
    faces: list[tuple[int, ...]] = field(default_factory=list)

    @staticmethod
    def join(meshes: Sequence[Mesh]) -> Mesh:
        """いくつかのメッシュを1つにする（面の頂点番号をずらす）。"""
        out = Mesh()
        for m in meshes:
            base = len(out.vertices)
            out.vertices.extend(m.vertices)
            out.faces.extend(tuple(base + i for i in f) for f in m.faces)
        return out


def _ccw(ring: Sequence[Point]) -> list[Point]:
    pts = [(float(x), float(y)) for x, y in ring]
    return pts if is_ccw(pts) else list(reversed(pts))


def prism(
    ring: Sequence[Point],
    bottom: float | Sequence[float],
    top: float | Sequence[float],
) -> Mesh:
    """外形を押し出した立体。bottom・top は高さ1つか、点ごとの高さの並び（ring の順）。

    点ごとの高さは、勾配屋根のように天端が傾いた形に使う。
    """
    n = len(ring)
    zb = list(bottom) if isinstance(bottom, Sequence) else [float(bottom)] * n
    zt = list(top) if isinstance(top, Sequence) else [float(top)] * n
    if not is_ccw(list(ring)):
        ring, zb, zt = list(reversed(ring)), list(reversed(zb)), list(reversed(zt))
    verts: list[Vec3] = [(x, y, zb[i]) for i, (x, y) in enumerate(ring)]
    verts += [(x, y, zt[i]) for i, (x, y) in enumerate(ring)]
    faces: list[tuple[int, ...]] = [tuple(reversed(range(n))), tuple(range(n, 2 * n))]
    for i in range(n):
        j = (i + 1) % n
        faces.append((i, j, n + j, n + i))
    return Mesh(verts, faces)


def shell(ring: Sequence[Point], thickness: float, bottom: float, top: float) -> Mesh:
    """外周の壁だけの立体（中が空く）。壁は外形から内側へ thickness の厚み。"""
    outer = _ccw(ring)
    inner = offset_ring(outer, thickness)
    n = len(outer)
    verts: list[Vec3] = []
    for ring_pts, z in ((outer, bottom), (outer, top), (inner, bottom), (inner, top)):
        verts += [(x, y, z) for x, y in ring_pts]
    ob, ot, ib, it = 0, n, 2 * n, 3 * n
    faces: list[tuple[int, ...]] = []
    for i in range(n):
        j = (i + 1) % n
        faces.append((ob + i, ob + j, ot + j, ot + i))  # 外の壁（外向き）
        faces.append((ib + j, ib + i, it + i, it + j))  # 内の壁（中の空いた所を向く）
        faces.append((ot + i, ot + j, it + j, it + i))  # 天端（上向き）
        faces.append((ob + j, ob + i, ib + i, ib + j))  # 下端（下向き）
    return Mesh(verts, faces)


def oriented_box(origin: Vec3, u: Vec3, v: Vec3, w: Vec3) -> Mesh:
    """origin の角から、辺 u・v・w で張る平行六面体。辺の向きの組がどちらの手でも外を向く。"""
    if _dot(_cross(u, v), w) < 0:
        u, v = v, u
    o = origin
    corners = [
        o,
        _add(o, u),
        _add(_add(o, u), v),
        _add(o, v),
    ]
    verts = corners + [_add(c, w) for c in corners]
    faces: list[tuple[int, ...]] = [
        (3, 2, 1, 0),
        (4, 5, 6, 7),
        (0, 1, 5, 4),
        (1, 2, 6, 5),
        (2, 3, 7, 6),
        (3, 0, 4, 7),
    ]
    return Mesh(verts, faces)


def box(x0: float, y0: float, z0: float, x1: float, y1: float, z1: float) -> Mesh:
    """軸にそろった箱。"""
    return oriented_box((x0, y0, z0), (x1 - x0, 0, 0), (0, y1 - y0, 0), (0, 0, z1 - z0))


def frustum(center: Point, r0: float, r1: float, z0: float, z1: float, segments: int = 12) -> Mesh:
    """円錐台（正多角形の断面）。r0 が下、r1 が上の半径（外接円）。"""
    cx, cy = center
    angles = [2 * math.pi * k / segments for k in range(segments)]
    bottom = [(cx + r0 * math.cos(a), cy + r0 * math.sin(a)) for a in angles]
    top = [(cx + r1 * math.cos(a), cy + r1 * math.sin(a)) for a in angles]
    n = segments
    verts: list[Vec3] = [(x, y, z0) for x, y in bottom] + [(x, y, z1) for x, y in top]
    faces: list[tuple[int, ...]] = [tuple(reversed(range(n))), tuple(range(n, 2 * n))]
    for i in range(n):
        j = (i + 1) % n
        faces.append((i, j, n + j, n + i))
    return Mesh(verts, faces)


def cylinder(center: Point, radius: float, z0: float, z1: float, segments: int = 12) -> Mesh:
    """円柱（正多角形の断面）。"""
    return frustum(center, radius, radius, z0, z1, segments)


def plane(ring: Sequence[Point], z: float) -> Mesh:
    """上を向いた1枚の面（地面）。閉じた立体ではない。"""
    pts = _ccw(ring)
    return Mesh([(x, y, z) for x, y in pts], [tuple(range(len(pts)))])


# --- 確かめるための道具 -------------------------------------------------------


def signed_volume(mesh: Mesh) -> float:
    """符号つきの体積。面が外を向いていれば正。"""
    total = 0.0
    vs = mesh.vertices
    for f in mesh.faces:
        a = vs[f[0]]
        for k in range(1, len(f) - 1):
            total += _dot(a, _cross(vs[f[k]], vs[f[k + 1]]))
    return total / 6.0


def is_closed(mesh: Mesh) -> bool:
    """どの辺も、向きの違う2つの面でちょうど1回ずつ使われていれば True。"""
    directed: Counter[tuple[int, int]] = Counter()
    for f in mesh.faces:
        for k in range(len(f)):
            directed[(f[k], f[(k + 1) % len(f)])] += 1
    return all(c == 1 and directed.get((b, a)) == 1 for (a, b), c in directed.items())


def bounds(mesh: Mesh) -> tuple[Vec3, Vec3]:
    """包む箱の (最小, 最大)。"""
    xs, ys, zs = zip(*mesh.vertices, strict=True)
    return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))


def _add(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: Vec3, b: Vec3) -> Vec3:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
