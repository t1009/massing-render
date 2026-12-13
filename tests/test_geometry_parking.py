"""駐車区画の列のテスト。正解は手で計算した四隅の座標。"""

import pytest

from massing_render.geometry.parking import stall_rectangles


def _round(rects):
    return [[(round(x, 9) + 0.0, round(y, 9) + 0.0) for x, y in r] for r in rects]


def test_右向きの列_区画は列の左側に奥行きだけ伸びる():
    # 原点 (0,0)、向き 0度（+x へ並ぶ）、幅 2.5、奥行 5、3台
    rects = stall_rectangles(origin=(0, 0), angle_deg=0, width=2.5, depth=5, count=3)
    assert _round(rects) == [
        [(0, 0), (2.5, 0), (2.5, 5), (0, 5)],
        [(2.5, 0), (5, 0), (5, 5), (2.5, 5)],
        [(5, 0), (7.5, 0), (7.5, 5), (5, 5)],
    ]


def test_上向きの列():
    # 向き 90度（+y へ並ぶ）。左側は -x
    rects = stall_rectangles(origin=(50, 0), angle_deg=90, width=2.5, depth=5, count=2)
    assert _round(rects) == [
        [(50, 0), (50, 2.5), (45, 2.5), (45, 0)],
        [(50, 2.5), (50, 5), (45, 5), (45, 2.5)],
    ]


def test_区画の面積の合計():
    rects = stall_rectangles(origin=(3, 4), angle_deg=30, width=2.5, depth=5, count=10)
    from massing_render.geometry.polygon import area

    assert sum(area(r) for r in rects) == pytest.approx(2.5 * 5 * 10)


def test_台数0は空():
    assert stall_rectangles(origin=(0, 0), angle_deg=0, width=2.5, depth=5, count=0) == []
