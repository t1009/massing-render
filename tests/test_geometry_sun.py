"""太陽の位置と、向き（オイラー角）のテスト。

正解は手で出せる天文の値:
- 南中高度 = 90° - 緯度 + 赤緯（夏至 +23.44°、冬至 -23.44°、春分 0°）
- 東経 135° の南中の時刻 = 12:00 JST - 均時差（6月下旬 約 -2 分 → 12:02 ごろ、3月下旬 約 -7 分 → 12:07 ごろ）
"""

import datetime as dt
import math

import pytest

from massing_render.geometry.orient import look_euler
from massing_render.geometry.sun import sun_direction, sun_position

JST = dt.timezone(dt.timedelta(hours=9))


def _noon(date, lat, lon):
    """1分ごとに調べて、いちばん高くなる時刻と高さ。"""
    best = None
    t = dt.datetime(*date, 11, 0, tzinfo=JST)
    for k in range(120):
        s = sun_position(t + dt.timedelta(minutes=k), lat, lon)
        if best is None or s.elevation > best[1]:
            best = (t + dt.timedelta(minutes=k), s.elevation, s.azimuth)
    return best


@pytest.mark.parametrize(
    ("date", "lat", "expected", "hand"),
    [
        ((2026, 6, 21), 35.0, 78.44, "90 - 35 + 23.44"),
        ((2026, 12, 21), 35.0, 31.56, "90 - 35 - 23.44"),
        ((2026, 3, 20), 35.0, 55.0, "90 - 35 + 0"),
        ((2026, 6, 21), 43.0, 70.44, "90 - 43 + 23.44"),
    ],
)
def test_南中高度(date, lat, expected, hand):
    _, elevation, azimuth = _noon(date, lat, 135.0)
    assert elevation == pytest.approx(expected, abs=0.4), hand
    assert azimuth == pytest.approx(180, abs=3)  # 南中なので真南


@pytest.mark.parametrize(
    ("date", "minute"),
    [((2026, 6, 21), 2), ((2026, 3, 20), 7)],
)
def test_東経135度の南中の時刻は均時差だけずれる(date, minute):
    t, _, _ = _noon(date, 35.0, 135.0)
    assert abs((t.hour * 60 + t.minute) - (12 * 60 + minute)) <= 1


def test_経度が西へ1度ずれると南中は4分遅れる():
    t135, _, _ = _noon((2026, 6, 21), 35.0, 135.0)
    t130, _, _ = _noon((2026, 6, 21), 35.0, 130.0)
    assert (t130 - t135).total_seconds() / 60 == pytest.approx(20, abs=1)


def test_午前は東より_午後は西より():
    am = sun_position(dt.datetime(2026, 6, 21, 9, 0, tzinfo=JST), 35, 135)
    pm = sun_position(dt.datetime(2026, 6, 21, 15, 0, tzinfo=JST), 35, 135)
    assert 60 < am.azimuth < 180
    assert 180 < pm.azimuth < 300


def test_南半球の南中は真北():
    _, elevation, azimuth = _noon((2026, 6, 21), -35.0, 135.0)
    assert elevation == pytest.approx(31.56, abs=0.4)  # 90 - 35 - 23.44
    assert min(azimuth, 360 - azimuth) == pytest.approx(0, abs=3)


def test_真夜中は地平線の下():
    s = sun_position(dt.datetime(2026, 6, 21, 0, 0, tzinfo=JST), 35, 135)
    assert s.elevation < 0


def test_タイムゾーンが違っても同じ瞬間なら同じ():
    a = sun_position(dt.datetime(2026, 6, 21, 14, 0, tzinfo=JST), 35, 137)
    b = sun_position(dt.datetime(2026, 6, 21, 5, 0, tzinfo=dt.UTC), 35, 137)
    assert (a.azimuth, a.elevation) == pytest.approx((b.azimuth, b.elevation))


# --- 図面の座標での向き ---------------------------------------------------------


@pytest.mark.parametrize(
    ("azimuth", "elevation", "north", "expected"),
    [
        (180, 0, 0, (0, -1, 0)),  # 南、図面の上が真北
        (90, 0, 0, (1, 0, 0)),  # 東
        (180, 0, 90, (-1, 0, 0)),  # 真北が図面の右（+x）なら、南は左
        (90, 30, 0, (math.cos(math.radians(30)), 0, 0.5)),
        (0, 90, 0, (0, 0, 1)),  # 真上
    ],
)
def test_太陽の向き_図面の座標(azimuth, elevation, north, expected):
    assert sun_direction(azimuth, elevation, north) == pytest.approx(expected, abs=1e-9)


# --- オイラー角 ----------------------------------------------------------------


def _matrix_xyz(rx, ry, rz):
    """Blender の XYZ オイラー（R = Rz · Ry · Rx）。テストのために別に書く。"""
    cx, sx, cy, sy, cz, sz = (
        math.cos(rx),
        math.sin(rx),
        math.cos(ry),
        math.sin(ry),
        math.cos(rz),
        math.sin(rz),
    )
    rx_m = [[1, 0, 0], [0, cx, -sx], [0, sx, cx]]
    ry_m = [[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]]
    rz_m = [[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]]

    def mul(a, b):
        return [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]

    return mul(rz_m, mul(ry_m, rx_m))


def _apply(m, v):
    return tuple(sum(m[i][k] * v[k] for k in range(3)) for i in range(3))


@pytest.mark.parametrize(
    ("direction", "euler_deg"),
    [((0, 1, 0), (90, 0, 0)), ((1, 0, 0), (90, 0, -90)), ((0, -1, 0), (90, 0, 180))],
)
def test_向きのオイラー角_手で決めた値(direction, euler_deg):
    rx, ry, rz = look_euler(direction)
    got = (math.degrees(rx), math.degrees(ry), math.degrees(rz) % 360)
    assert got == pytest.approx((euler_deg[0], euler_deg[1], euler_deg[2] % 360))


@pytest.mark.parametrize(
    "direction",
    [(3, 4, -1), (-2, 1, 0.5), (0.1, -5, -3), (1, 1, 0), (0, 0, -1), (0.3, 0.2, 2)],
)
def test_向きのオイラー角で_マイナスZが向きに重なり_上が傾かない(direction):
    m = _matrix_xyz(*look_euler(direction))
    n = math.sqrt(sum(c * c for c in direction))
    assert _apply(m, (0, 0, -1)) == pytest.approx(tuple(c / n for c in direction), abs=1e-9)
    # カメラの右（ローカル +X）は水平のまま（縦の線が傾かない）
    assert _apply(m, (1, 0, 0))[2] == pytest.approx(0, abs=1e-9)
