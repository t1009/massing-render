"""形の計算の基本（面積・向き・内外・はみ出し）のテスト。

正解はすべて手で計算した値。コードの出力を正解にしない。
"""

import math

import pytest

from massing_render.geometry.polygon import (
    area,
    clean_ring,
    edge_length,
    inset,
    is_ccw,
    outside_area,
    overlap_area,
    union_area,
)

# --- 面積の正解表（手で計算） -------------------------------------------------
AREA_TABLE = [
    # (名前, 点の並び, 面積[m²], 手計算)
    ("長方形 40x30", [(0, 0), (40, 0), (40, 30), (0, 30)], 1200.0, "40*30"),
    (
        "L字（凹んだ形）",
        [(0, 0), (30, 0), (30, 10), (10, 10), (10, 25), (0, 25)],
        450.0,
        "30*10 + 10*15",
    ),
    ("台形", [(0, 0), (40, 0), (30, 20), (0, 20)], 700.0, "(40+30)/2*20"),
    ("直角三角形", [(0, 0), (12, 0), (0, 5)], 30.0, "12*5/2"),
    (
        "斜めの正方形（3-4-5）",
        [(0, 0), (8, 6), (2, 14), (-6, 8)],
        100.0,
        "辺の長さ sqrt(8^2+6^2)=10 の正方形",
    ),
    (
        "図面の座標（原点から離れた所）",
        [(1000.0, 2000.0), (1012.5, 2000.0), (1012.5, 2008.0), (1000.0, 2008.0)],
        100.0,
        "12.5*8",
    ),
]


@pytest.mark.parametrize(("name", "points", "expected", "hand"), AREA_TABLE)
def test_面積は手計算の正解表と合う(name, points, expected, hand):
    assert area(points) == pytest.approx(expected, abs=1e-9), f"{name}: {hand}"


@pytest.mark.parametrize(("name", "points", "expected", "hand"), AREA_TABLE)
def test_面積は点の向きによらない(name, points, expected, hand):
    assert area(list(reversed(points))) == pytest.approx(expected, abs=1e-9)


def test_向き_反時計回りと時計回り():
    ccw = [(0, 0), (10, 0), (10, 5), (0, 5)]
    assert is_ccw(ccw) is True
    assert is_ccw(list(reversed(ccw))) is False


def test_閉じた点の並びの最後の重複は落とす():
    assert clean_ring([(0, 0), (1, 0), (1, 1), (0, 0)]) == [(0, 0), (1, 0), (1, 1)]
    assert clean_ring([(0, 0), (1, 0), (1, 1)]) == [(0, 0), (1, 0), (1, 1)]


def test_辺の長さ_辺の番号は書いた順():
    pts = [(0, 0), (40, 0), (40, 30), (0, 30)]
    # 辺0: (0,0)→(40,0)、辺1: (40,0)→(40,30)、辺3: (0,30)→(0,0)
    assert edge_length(pts, 0) == pytest.approx(40.0)
    assert edge_length(pts, 1) == pytest.approx(30.0)
    assert edge_length(pts, 3) == pytest.approx(30.0)
    # 3-4-5 の斜めの辺
    assert edge_length([(0, 0), (3, 4), (0, 4)], 0) == pytest.approx(5.0)


# --- はみ出し（境界の値） ------------------------------------------------------
SITE = [(0, 0), (40, 0), (40, 30), (0, 30)]


def test_敷地の辺にぴったり接する建物ははみ出しゼロ():
    building = [(8, 0), (32, 0), (32, 30), (8, 30)]  # 下と上の辺が敷地の辺に重なる
    assert outside_area(building, SITE) == pytest.approx(0.0, abs=1e-9)


def test_敷地の角に接する建物ははみ出しゼロ():
    building = [(0, 0), (10, 0), (10, 10), (0, 10)]
    assert outside_area(building, SITE) == pytest.approx(0.0, abs=1e-9)


def test_1cmはみ出す建物():
    building = [(8, -0.01), (32, -0.01), (32, 10), (8, 10)]
    # はみ出しは 24 * 0.01 = 0.24 m²
    assert outside_area(building, SITE) == pytest.approx(0.24, abs=1e-9)


def test_L字の敷地の凹みに入る建物ははみ出す():
    site = [(0, 0), (30, 0), (30, 10), (10, 10), (10, 25), (0, 25)]
    # (12,12)-(20,20) は外形の箱(0..30, 0..25)の中だが、凹みの部分なので全部が外
    building = [(12, 12), (20, 12), (20, 20), (12, 20)]
    assert outside_area(building, site) == pytest.approx(64.0)  # 8*8
    # 凹みの角にぴったり沿う建物は外に出ない
    fit = [(0, 0), (30, 0), (30, 10), (10, 10), (10, 25), (0, 25)]
    assert outside_area(fit, site) == pytest.approx(0.0, abs=1e-9)


def test_重なりの面積():
    a = [(0, 0), (10, 0), (10, 10), (0, 10)]
    b = [(8, 2), (14, 2), (14, 6), (8, 6)]  # 重なりは x 8..10, y 2..6 → 2*4 = 8
    assert overlap_area(a, b) == pytest.approx(8.0)
    touching = [(10, 0), (20, 0), (20, 10), (10, 10)]  # 辺で接するだけ
    assert overlap_area(a, touching) == pytest.approx(0.0, abs=1e-9)


def test_和の面積():
    body = [(0, 0), (20, 0), (20, 10), (0, 10)]  # 200
    inside = [(5, 2), (9, 2), (9, 6), (5, 6)]  # 本体の中 → 増えない
    half_out = [(18, 4), (24, 4), (24, 8), (18, 8)]  # 6*4=24 のうち外は 4*4=16
    separate = [(30, 0), (36, 0), (36, 5), (30, 5)]  # 別棟 6*5=30
    assert union_area([body]) == pytest.approx(200.0)
    assert union_area([body, inside]) == pytest.approx(200.0)
    assert union_area([body, half_out]) == pytest.approx(216.0)
    assert union_area([body, inside, half_out, separate]) == pytest.approx(246.0)
    assert union_area([]) == 0.0


def test_外形を内側に縮める():
    # 20x10 を 1m 縮める → 18x8 = 144
    shrunk = inset([(0, 0), (20, 0), (20, 10), (0, 10)], 1.0)
    assert area(shrunk) == pytest.approx(144.0)
    xs = sorted({round(x, 9) for x, _ in shrunk})
    ys = sorted({round(y, 9) for _, y in shrunk})
    assert xs == [1.0, 19.0]
    assert ys == [1.0, 9.0]


def test_L字を縮めても角は直角のまま():
    # L字(450) を 1m 縮める: 外の角は直角のまま（丸めない）
    # 縮めた形は (1,1),(29,1),(29,9),(9,9),(9,24),(1,24)
    # 面積 = 28*8 + 8*15 = 224 + 120 = 344
    shrunk = inset([(0, 0), (30, 0), (30, 10), (10, 10), (10, 25), (0, 25)], 1.0)
    assert area(shrunk) == pytest.approx(344.0)


def test_縮めて消える形はエラー():
    with pytest.raises(ValueError, match="縮める"):
        inset([(0, 0), (2, 0), (2, 2), (0, 2)], 1.5)


def test_斜め45度の辺の長さ():
    # (0,0)→(1,1) の長さは sqrt(2)
    assert edge_length([(0, 0), (1, 1), (0, 1)], 0) == pytest.approx(math.sqrt(2))
