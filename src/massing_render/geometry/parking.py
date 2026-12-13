"""駐車区画の列から、区画ごとの四角を作る。"""

from __future__ import annotations

import math

from massing_render.geometry.polygon import Point


def stall_rectangles(
    origin: Point, angle_deg: float, width: float, depth: float, count: int
) -> list[list[Point]]:
    """区画の列を区画ごとの四角（4点、反時計回り）にする。

    - origin: 列の端の角
    - angle_deg: 列が並ぶ向き（+x から反時計回りの度）
    - 区画は並ぶ向きの左側へ depth だけ伸びる。反対側に伸ばしたいときは、origin を
      反対の端にして angle_deg を 180 度回す
    """
    a = math.radians(angle_deg)
    ux, uy = math.cos(a), math.sin(a)  # 並ぶ向き
    nx, ny = -uy, ux  # 左側（奥行きの向き）
    ox, oy = origin
    rects: list[list[Point]] = []
    for i in range(count):
        s0, s1 = i * width, (i + 1) * width
        p0 = (ox + ux * s0, oy + uy * s0)
        p1 = (ox + ux * s1, oy + uy * s1)
        p2 = (p1[0] + nx * depth, p1[1] + ny * depth)
        p3 = (p0[0] + nx * depth, p0[1] + ny * depth)
        rects.append([p0, p1, p2, p3])
    return rects
