"""立体（メッシュ）の基本のテスト。

立体は閉じていて（どの辺もちょうど2つの面で使われる）、面は外を向く（符号つきの体積が正）こと。
体積は手で計算した値と比べる。
"""

import math

import pytest

from massing_render.geometry.mesh import (
    Mesh,
    cylinder,
    frustum,
    is_closed,
    oriented_box,
    prism,
    shell,
    signed_volume,
)
from massing_render.geometry.polygon import area, offset_ring

RECT = [(0, 0), (20, 0), (20, 10), (0, 10)]
L_SHAPE = [(0, 0), (30, 0), (30, 10), (10, 10), (10, 25), (0, 25)]


def _ok(mesh: Mesh, volume: float):
    assert is_closed(mesh)
    assert signed_volume(mesh) == pytest.approx(volume)


# --- 押し出し -----------------------------------------------------------------


def test_長方形の押し出し():
    _ok(prism(RECT, 0, 6.5), 20 * 10 * 6.5)  # 1300


def test_時計回りの外形でも面は外を向く():
    _ok(prism(list(reversed(RECT)), 0, 6.5), 1300)


def test_L字の押し出し():
    _ok(prism(L_SHAPE, 1, 4), 450 * 3)


def test_天端が傾いた押し出し():
    # 10x10、天端は y=0 で 2 m、y=10 で 4 m → 平均 3 m、体積 300
    sq = [(0, 0), (10, 0), (10, 10), (0, 10)]
    tops = [2, 2, 4, 4]
    _ok(prism(sq, [0, 0, 0, 0], tops), 300)


# --- 外形をずらす --------------------------------------------------------------


def test_内側にずらすと点の対応を保つ():
    inner = offset_ring(RECT, 0.2)
    assert [(round(x, 9), round(y, 9)) for x, y in inner] == [
        (0.2, 0.2),
        (19.8, 0.2),
        (19.8, 9.8),
        (0.2, 9.8),
    ]


def test_時計回りでも内側にずれる():
    inner = offset_ring(list(reversed(RECT)), 0.2)
    assert area(inner) == pytest.approx(19.6 * 9.6)


def test_負の距離は外側にずれる():
    outer = offset_ring(RECT, -0.03)
    assert area(outer) == pytest.approx(20.06 * 10.06)


def test_L字を内側に1mずらす():
    inner = offset_ring(L_SHAPE, 1.0)
    assert len(inner) == 6
    assert area(inner) == pytest.approx(344.0)  # 28*8 + 8*15


def test_ずらしすぎるとエラー():
    with pytest.raises(ValueError, match="ずら"):
        offset_ring([(0, 0), (2, 0), (2, 2), (0, 2)], 1.2)


# --- 外周の壁だけ ---------------------------------------------------------------


def test_外周の壁だけの箱():
    # 外 20x10 = 200、内 19.6x9.6 = 188.16、差 11.84、高さ 1
    _ok(shell(RECT, 0.2, 0, 1), 11.84)


def test_L字の外周の壁():
    # 外 450、内 344、差 106、高さ 2
    _ok(shell(L_SHAPE, 1.0, 3, 5), 212)


# --- 箱・円柱 -------------------------------------------------------------------


def test_向きのある箱():
    _ok(oriented_box((0, 0, 0), (2, 0, 0), (0, 3, 0), (0, 0, 4)), 24)


def test_左手系の向きでも外を向く():
    _ok(oriented_box((0, 0, 0), (0, 3, 0), (2, 0, 0), (0, 0, 4)), 24)
    _ok(oriented_box((5, 5, 0), (2, 0, 0), (0, -3, 0), (0, 0, 4)), 24)


def test_斜めの箱():
    c, s = math.cos(math.radians(30)), math.sin(math.radians(30))
    _ok(oriented_box((1, 2, 3), (2 * c, 2 * s, 0), (-3 * s, 3 * c, 0), (0, 0, 4)), 24)


def test_円柱():
    # 半径 1 に内接する正12角形の面積 = 12/2 * sin(30°) = 3、高さ 2 → 6
    _ok(cylinder((3, 4), 1.0, 0, 2, segments=12), 6)


def test_円錐台():
    # 正4角形の断面（面積 2r²）。下 r=2 → 8、上 r=1 → 2、高さ 3
    # 体積 = h/3 (A0 + A1 + sqrt(A0 A1)) = 1 * (8 + 2 + 4) = 14
    _ok(frustum((0, 0), 2.0, 1.0, 0, 3, segments=4), 14)


def test_つなぐと体積は足し算():
    m = Mesh.join([prism(RECT, 0, 1), oriented_box((30, 0, 0), (2, 0, 0), (0, 3, 0), (0, 0, 4))])
    _ok(m, 200 + 24)
    assert len(m.vertices) == 16


def test_閉じていない立体を見分ける():
    m = prism(RECT, 0, 1)
    open_mesh = Mesh(m.vertices, m.faces[:-1])
    assert not is_closed(open_mesh)
