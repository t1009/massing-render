"""平面の形の計算（面積・向き・内外・はみ出し・縮め）。

点の並びは図面の座標（メートル、x が右・y が上）のタプルで受け取る。
辺の番号は書いた順のまま数える（辺 i は 点[i] → 点[i+1]、最後の辺は最後の点 → 最初の点）。
向きをそろえるために並べ替えると辺の番号が変わってしまうので、並べ替えない。

面積は shoelace の式を自分で書いて使う。内外の判定・和・差のような頑丈さが要る計算は
shapely に任せる（docs/adr/0004 参照）。
"""

from __future__ import annotations

import math
from collections.abc import Sequence

import shapely
from shapely.geometry import Polygon

Point = tuple[float, float]

#: 面積の許容差 [m²]。浮動小数点の誤差で「ぴったり接する」が「はみ出す」にならないようにする。
AREA_EPS = 1e-6


def clean_ring(points: Sequence[Sequence[float]]) -> list[Point]:
    """点の並びをタプルのリストにし、最後に最初の点が繰り返されていれば落とす。

    CAD から写した座標は閉じた形（最初と最後が同じ点）で書かれることが多いため。
    """
    pts = [(float(p[0]), float(p[1])) for p in points]
    if len(pts) >= 2 and pts[0] == pts[-1]:
        pts = pts[:-1]
    return pts


def signed_area(points: Sequence[Point]) -> float:
    """符号つきの面積（shoelace の式）。反時計回りなら正、時計回りなら負。

    原点から遠い図面の座標で桁落ちしないよう、最初の点を原点にずらしてから計算する。
    """
    n = len(points)
    if n < 3:
        return 0.0
    x0, y0 = points[0]
    s = 0.0
    for i in range(n):
        x1, y1 = points[i][0] - x0, points[i][1] - y0
        x2, y2 = points[(i + 1) % n][0] - x0, points[(i + 1) % n][1] - y0
        s += x1 * y2 - x2 * y1
    return s / 2.0


def area(points: Sequence[Point]) -> float:
    """面積 [m²]。点の向きによらない。"""
    return abs(signed_area(points))


def is_ccw(points: Sequence[Point]) -> bool:
    """点の並びが反時計回りなら True。"""
    return signed_area(points) > 0


def edge_length(points: Sequence[Point], index: int) -> float:
    """辺 index（点[index] → 点[index+1]）の長さ [m]。"""
    p = points[index]
    q = points[(index + 1) % len(points)]
    return math.hypot(q[0] - p[0], q[1] - p[1])


def to_shape(points: Sequence[Point]) -> Polygon:
    """shapely の多角形にする。"""
    return Polygon(points)


def outside_area(inner: Sequence[Point], outer: Sequence[Point]) -> float:
    """inner のうち outer の外に出ている部分の面積 [m²]。

    辺や角でぴったり接するだけなら 0 になる。浮動小数点の誤差は AREA_EPS 以下に切り捨てる。
    """
    a = to_shape(inner).difference(to_shape(outer)).area
    return 0.0 if a <= AREA_EPS else a


def overlap_area(a: Sequence[Point], b: Sequence[Point]) -> float:
    """2つの形が重なる部分の面積 [m²]。辺で接するだけなら 0。"""
    v = to_shape(a).intersection(to_shape(b)).area
    return 0.0 if v <= AREA_EPS else v


def union_area(shapes: Sequence[Sequence[Point]]) -> float:
    """いくつかの形を合わせた（重なりを1回だけ数えた）面積 [m²]。"""
    if not shapes:
        return 0.0
    return float(shapely.union_all([to_shape(s) for s in shapes]).area)


def inset(points: Sequence[Point], distance: float) -> list[Point]:
    """外形を distance [m] だけ内側に縮めた形を返す。角は丸めず直角のまま縮める。

    縮めて消える、または2つ以上に割れるときは ValueError。
    """
    shrunk = to_shape(points).buffer(-distance, join_style="mitre")
    if shrunk.is_empty or shrunk.geom_type != "Polygon":
        raise ValueError(f"外形を {distance} m 縮めると形が消えるか割れます")
    coords = list(shrunk.exterior.coords)[:-1]
    ring = [(float(x), float(y)) for x, y in coords]
    # 入力と同じ向きにそろえる
    if is_ccw(ring) != is_ccw(list(points)):
        ring.reverse()
    return ring


def is_simple(points: Sequence[Point]) -> bool:
    """辺どうしが交差していない（自己交差のない）多角形なら True。"""
    return len(points) >= 3 and to_shape(points).is_valid and area(points) > AREA_EPS
