"""カメラのテスト。

本体は (8,0)-(32,0)-(32,20)-(8,20)、高さ 6.5 m。正面は辺0（南、外向き -y）で、その真ん中は (20, 0)。
道路は y = -14〜-3、歩道は y = -3〜0。
"""

import math

import pytest

from massing_render.config.load import parse_config
from massing_render.geometry.camera import (
    EYE_HEIGHT,
    MARGIN,
    MIN_HORIZON,
    build_cameras,
    project,
)
from massing_render.geometry.parts import build_parts

ROADS = [
    {"outline": [[-10, -14], [50, -14], [50, -3], [-10, -3]]},
    {"kind": "sidewalk", "outline": [[-10, -3], [50, -3], [50, 0], [-10, 0]], "step": 0.15},
]


def _cams(cfg_dict):
    cfg = parse_config(cfg_dict)
    return cfg, {c.name: c for c in build_cameras(cfg, build_parts(cfg))}


def _building_points(cfg):
    return [
        v
        for p in build_parts(cfg)
        if p.category in ("building", "facade", "roof")
        for v in p.mesh.vertices
    ]


def _inside(cam, points, margin=MARGIN - 1e-6):
    for p in points:
        u, v = project(cam, p)
        assert margin <= u <= 1 - margin, (p, u)
        assert margin <= v <= 1 - margin, (p, v)


# --- 目の高さ -----------------------------------------------------------------


def test_目の高さは道路の反対側の1_5m(base_config):
    base_config["roads"] = ROADS
    base_config["cameras"] = [{"name": "eye", "kind": "eye"}]
    _, cams = _cams(base_config)
    eye = cams["eye"]
    # 道路の向こうの端 y=-14 から 1.5 m 先: (20, -15.5, 1.5)
    assert eye.location == pytest.approx((20, -15.5, EYE_HEIGHT))
    assert eye.direction == pytest.approx((0, 1, 0))
    # 水平に構える（縦の線がまっすぐ立つ）
    assert math.degrees(eye.rotation_euler[0]) == pytest.approx(90)
    assert eye.rotation_euler[1] == 0


def test_目の高さ_焦点距離は建物の幅が入るように(base_config):
    base_config["roads"] = ROADS
    base_config["cameras"] = [{"name": "eye", "kind": "eye"}]
    _, cams = _cams(base_config)
    # いちばん横に広がるのは手前の角: 横 ±12 m、奥行 15.5 m → 12/15.5
    # f = (36/2 - 0.06*36) * 15.5 / 12 = 15.84 * 15.5 / 12 = 20.46 mm
    assert cams["eye"].lens_mm == pytest.approx(15.84 * 15.5 / 12)


def test_目の高さ_水平線は下から3分の1(base_config):
    base_config["roads"] = ROADS
    base_config["cameras"] = [{"name": "eye", "kind": "eye", "aspect": 1.6}]
    cfg, cams = _cams(base_config)
    eye = cams["eye"]
    # ずらし = (0.5 - 1/3) / 1.6
    assert eye.shift_y == pytest.approx((0.5 - 1 / 3) / 1.6)
    _, v = project(eye, (20, 1e7, EYE_HEIGHT))  # とても遠い目の高さの点 = 水平線
    assert v == pytest.approx(1 / 3, abs=1e-4)
    assert eye.horizon == pytest.approx(1 / 3)
    _inside(eye, _building_points(cfg))


def test_目の高さ_高い建物は頂部が入るまで上へずらす(base_config):
    base_config["roads"] = ROADS
    base_config["building"]["height"]["value"] = 30.0
    base_config["volumes"] = [
        {
            "name": "penthouse",
            "outline": [[18, 8], [22, 8], [22, 12], [18, 12]],
            "bottom": 30,
            "top": 34,
        }
    ]
    base_config["law"]["height_max"]["value"] = 40
    base_config["cameras"] = [{"name": "eye", "kind": "eye"}]
    cfg, cams = _cams(base_config)
    eye = cams["eye"]
    assert MIN_HORIZON <= eye.horizon < 1 / 3
    assert math.degrees(eye.rotation_euler[0]) == pytest.approx(90)  # ずらすだけで傾けない
    _inside(eye, _building_points(cfg))
    assert any("水平線" in n for n in eye.notes)


def test_目の高さ_高すぎて入らなければ焦点距離を短くする(base_config):
    # 60 m 先から高さ 40 m。幅だけなら f = 15.84 * 60 / 12 = 79.2 mm だが、頂部が入らないので短くする
    base_config["building"]["height"]["value"] = 40.0
    base_config["law"]["height_max"]["value"] = 50
    base_config["cameras"] = [{"name": "eye", "kind": "eye", "distance": 60}]
    cfg, cams = _cams(base_config)
    eye = cams["eye"]
    assert eye.lens_mm < 15.84 * 60 / 12
    assert eye.horizon >= MIN_HORIZON - 1e-9
    _inside(eye, _building_points(cfg))


def test_目の高さ_どうしても入らなければ水平線を下限にして注意(base_config):
    # 15.5 m 先から高さ 120 m は 10 mm でも入らない
    base_config["roads"] = ROADS
    base_config["building"]["height"]["value"] = 120.0
    base_config["law"]["height_max"]["value"] = 200
    base_config["cameras"] = [{"name": "eye", "kind": "eye"}]
    _, cams = _cams(base_config)
    eye = cams["eye"]
    assert eye.horizon == pytest.approx(MIN_HORIZON)
    assert eye.lens_mm == pytest.approx(10.0)
    assert any("入りません" in n for n in eye.notes)


def test_目の高さ_距離と横のずらしを書ける(base_config):
    base_config["cameras"] = [{"name": "eye", "kind": "eye", "distance": 30, "offset": 5}]
    _, cams = _cams(base_config)
    assert cams["eye"].location == pytest.approx((25, -30, EYE_HEIGHT))


def test_目の高さ_道路がなければ30mにして注意(base_config):
    base_config["cameras"] = [{"name": "eye", "kind": "eye"}]
    _, cams = _cams(base_config)
    assert cams["eye"].location == pytest.approx((20, -30, EYE_HEIGHT))
    assert any("道路" in n for n in cams["eye"].notes)


def test_目の高さ_焦点距離を書けばそれを使う(base_config):
    base_config["roads"] = ROADS
    base_config["cameras"] = [{"name": "eye", "kind": "eye", "lens_mm": 50}]
    _, cams = _cams(base_config)
    assert cams["eye"].lens_mm == 50
    assert any("入りません" in n for n in cams["eye"].notes)  # 50mm では幅が入らない


# --- 鳥瞰 ---------------------------------------------------------------------


def test_鳥瞰は敷地全体が入り道路側の斜め上から(base_config):
    base_config["cameras"] = [{"name": "air", "kind": "aerial"}]
    cfg, cams = _cams(base_config)
    air = cams["air"]
    # 見下ろす角 35°
    assert air.direction[2] == pytest.approx(-math.sin(math.radians(35)))
    # 正面の外向き -y から反時計回りに 30° → カメラは注視点 (20,15,0) から (cos -60°, sin -60°) の向き
    assert air.location[0] > 20 and air.location[1] < 15
    horiz = math.atan2(air.location[1] - 15, air.location[0] - 20)
    assert math.degrees(horiz) == pytest.approx(-60)
    points = [(x, y, 0) for x, y in cfg.site.outline.value] + _building_points(cfg)
    _inside(air, points)
    # いちばん近づけた距離なので、どこかの点は余白の線の上にある
    uvs = [project(air, p) for p in points]
    assert min(min(u, 1 - u, v, 1 - v) for u, v in uvs) == pytest.approx(MARGIN, abs=1e-3)


# --- 正面の平行投影 -----------------------------------------------------------


def test_正面の平行投影(base_config):
    base_config["cameras"] = [{"name": "elev", "kind": "front_ortho", "aspect": 2.5}]
    _, cams = _cams(base_config)
    elev = cams["elev"]
    assert elev.projection == "ORTHO"
    assert elev.direction == pytest.approx((0, 1, 0))
    # 幅 24 m と 高さ 6.5 m × 2.5 = 16.25 の大きいほう、余白を足して 24 × (1 + 2×0.06)
    assert elev.ortho_scale == pytest.approx(24 * (1 + 2 * MARGIN))
    assert elev.location[0] == pytest.approx(20)
    assert elev.location[2] == pytest.approx(3.25)
    # 立面図と重ねて確かめる用なので、手前の車などの添景は隠す
    assert elev.hidden_categories == ("entourage",)


# --- 自由 ---------------------------------------------------------------------


def test_自由のカメラ(base_config):
    base_config["cameras"] = [
        {"name": "free1", "kind": "free", "position": [0, -20, 10], "target": [20, 10, 0]}
    ]
    _, cams = _cams(base_config)
    c = cams["free1"]
    assert c.location == (0, -20, 10)
    n = math.sqrt(20**2 + 30**2 + 10**2)
    assert c.direction == pytest.approx((20 / n, 30 / n, -10 / n))
    assert c.lens_mm == 35


# --- 画素 ---------------------------------------------------------------------


@pytest.mark.parametrize(("aspect", "height"), [(1.6, 1200), (2.2, 872), (1.0, 1920)])
def test_画素の数(base_config, aspect, height):
    base_config["cameras"] = [{"name": "eye", "kind": "eye", "aspect": aspect}]
    _, cams = _cams(base_config)
    assert cams["eye"].resolution == (1920, height)
