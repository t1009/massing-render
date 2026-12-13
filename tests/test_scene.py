"""Blender に渡す scene.json の組み立てのテスト。"""

import datetime as dt
import json
import math

import pytest

from massing_render.config.load import parse_config
from massing_render.geometry.sun import sun_direction, sun_position
from massing_render.scene.build import SCENE_VERSION, build_scene
from massing_render.scene.materials import srgb_to_linear

JST = dt.timezone(dt.timedelta(hours=9))


# --- 色 -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("hex_", "expected", "hand"),
    [
        ("#000000", (0, 0, 0), "0"),
        ("#FFFFFF", (1, 1, 1), "1"),
        ("#808080", (0.2158605,) * 3, "((128/255 + 0.055)/1.055)^2.4"),
        ("#0A0A0A", (0.0030353,) * 3, "10/255/12.92（0.04045 以下は直線）"),
    ],
)
def test_sRGBの色を線形にする(hex_, expected, hand):
    assert srgb_to_linear(hex_) == pytest.approx(expected, abs=1e-6), hand


# --- 組み立て -----------------------------------------------------------------

LIGHT_DAY = {"when": dt.datetime(2026, 6, 21, 14, 0, tzinfo=JST), "latitude": 35, "longitude": 137}


def _scene(cfg_dict):
    return build_scene(parse_config(cfg_dict))


def _objects(scene):
    return {o["name"]: o for o in scene["objects"]}


def _full(base_config):
    base_config["building"]["facades"] = [
        {
            "edge": 0,
            "along": [2, 10],
            "z": [0, 3],
            "kind": "glass",
            "panes": 4,
            "material": "glass",
        },
        {"edge": 0, "along": [12, 20], "z": [3.5, 4.5], "kind": "sign"},
    ]
    base_config["volumes"] = [
        {
            "name": "canopy",
            "kind": "canopy",
            "outline": [[8, 20], [32, 20], [32, 22], [8, 22]],
            "bottom": 3.0,
            "top": 3.3,
            "reason": "北の庇",
        }
    ]
    base_config["materials"] = {
        "glass": {"color": "#8FA3AD"},
        "wall": {"color": "#D9D6CF", "texture": "plaster"},
    }
    base_config["building"]["material"] = "wall"
    base_config["cameras"] = [{"name": "eye", "kind": "eye"}, {"name": "air", "kind": "aerial"}]
    base_config["light"] = dict(LIGHT_DAY)
    return base_config


def test_JSONにできて版の番号がある(base_config):
    scene = _scene(_full(base_config))
    text = json.dumps(scene, ensure_ascii=False)
    back = json.loads(text)
    assert back["schema"] == "massing-render/scene"
    assert back["version"] == SCENE_VERSION
    assert back["name"] == "test_site"


def test_オブジェクトの名前は重ならず_材料は全部そろっている(base_config):
    scene = _scene(_full(base_config))
    names = [o["name"].casefold() for o in scene["objects"]]
    assert len(names) == len(set(names))
    for o in scene["objects"]:
        assert o["material"] in scene["materials"], o["name"]
    assert "body" in names and "car_001" not in names  # 駐車場がないので車はない
    assert "utility_pole_01" in names


def test_条件ファイルの材料と道具の既定の材料(base_config):
    scene = _scene(_full(base_config))
    objs = _objects(scene)
    assert objs["body"]["material"] == "wall"
    assert objs["body_glass0"]["material"] == "glass"
    assert objs["body_glass0_frame"]["material"] == "mr_frame"
    wall = scene["materials"]["wall"]
    assert wall["color"] == pytest.approx(srgb_to_linear("#D9D6CF"), abs=1e-6)
    assert wall["texture"] == "plaster"
    assert scene["materials"]["glass"]["kind"] == "glass"


def test_昼は資料の日時の太陽で照らす(base_config):
    scene = _scene(_full(base_config))
    suns = [lt for lt in scene["lights"] if lt["type"] == "SUN"]
    assert len(suns) == 1
    s = sun_position(LIGHT_DAY["when"], 35, 137)
    to_sun = sun_direction(s.azimuth, s.elevation, 0.0)
    # 太陽の光は太陽から地面へ向かう
    assert suns[0]["direction"] == pytest.approx(tuple(-c for c in to_sun), abs=1e-6)
    world = scene["world"]
    assert world["mode"] == "day"
    assert world["sky_lights_scene"] is False  # 空の画像では照らさない
    assert world["sun_disc"] is False


def test_昼に太陽が沈んでいれば注意(base_config):
    base_config["light"] = {**LIGHT_DAY, "when": dt.datetime(2026, 6, 21, 22, 0, tzinfo=JST)}
    scene = _scene(base_config)
    assert [lt for lt in scene["lights"] if lt["type"] == "SUN"] == []
    assert any("地平線" in n for n in scene["notes"])


def test_光がなければ既定の太陽にして注意(base_config):
    scene = _scene(base_config)
    assert len([lt for lt in scene["lights"] if lt["type"] == "SUN"]) == 1
    assert any("light" in n for n in scene["notes"])


def test_夜の光(base_config):
    cfg = _full(base_config)
    cfg["light"]["mode"] = "night"
    scene = _scene(cfg)
    objs = _objects(scene)
    assert scene["world"]["mode"] == "night"
    assert [lt for lt in scene["lights"] if lt["type"] == "SUN"] == []
    # ガラスは上ほど明るく
    g = objs["body_glass0"]["emission_gradient"]
    assert (g["z0"], g["z1"]) == pytest.approx((0, 3))
    assert g["top"] > g["bottom"]
    # 看板は光る
    assert objs["body_sign1"]["emission"]["strength"] > 0
    # 庇の天井にダウンライト: 24 m x 2 m、間隔 2 m、縁から 0.6 m → 横 12 灯、縦 1 灯
    downs = [lt for lt in scene["lights"] if lt["name"].startswith("downlight_")]
    assert len(downs) == 12
    assert {round(lt["location"][1], 6) for lt in downs} == {21.0}
    assert sorted(round(lt["location"][0], 6) for lt in downs) == list(range(9, 32, 2))
    assert all(lt["location"][2] < 3.0 for lt in downs)
    assert all(lt["direction"] == pytest.approx((0, 0, -1)) for lt in downs)
    # ガラスのすぐ外にこぼれ明かり
    spills = [lt for lt in scene["lights"] if lt["name"].startswith("spill_")]
    assert len(spills) == 1
    assert spills[0]["location"][1] < 0  # 壁の外（-y）
    # 電柱に街灯
    assert len([lt for lt in scene["lights"] if lt["name"].startswith("streetlight_")]) == 1


def test_白模型(base_config):
    cfg = _full(base_config)
    cfg["look"] = "white_model"
    cfg["light"]["mode"] = "night"
    scene = _scene(cfg)
    objs = _objects(scene)
    assert objs["body"]["material"] == "mr_white"
    assert objs["canopy"]["material"] == "mr_white"
    assert objs["body_glass0"]["material"] == "mr_white_glass"
    assert objs["ground"]["material"] == "mr_white_ground"
    assert objs["site"]["material"] == "mr_white_ground"
    # 質感・むら・夜の光を消す
    assert all(m["texture"] is None and m["bump"] == 0 for m in scene["materials"].values())
    assert all(
        o.get("emission") is None and o.get("emission_gradient") is None for o in scene["objects"]
    )
    assert scene["world"]["mode"] == "day"
    assert [lt for lt in scene["lights"] if lt["type"] != "SUN"] == []
    assert any("白模型" in n for n in scene["notes"])
    # 白は白、ガラスは薄い青灰色
    white = scene["materials"]["mr_white"]["color"]
    glass = scene["materials"]["mr_white_glass"]["color"]
    assert min(white) > 0.8
    assert glass[2] > glass[0]


def test_カメラ(base_config):
    base_config["cameras"] = [{"name": "eye", "kind": "eye", "aspect": 2.0}]
    cam = _scene(base_config)["cameras"][0]
    assert cam["name"] == "eye"
    assert cam["type"] == "PERSP"
    assert cam["sensor_fit"] == "HORIZONTAL"
    assert cam["sensor_width_mm"] == 36.0
    assert cam["resolution"] == [1920, 960]
    assert math.degrees(cam["rotation_euler"][0]) == pytest.approx(90)


def test_遠くの地面の質感を消す距離と_遠すぎるカメラの注意(base_config):
    base_config["cameras"] = [{"name": "far", "kind": "eye", "distance": 300}]
    scene = _scene(base_config)
    ground = scene["ground"]
    assert (ground["fade_start"], ground["fade_end"]) == (150, 400)
    assert any("far" in n and "150" in n for n in scene["notes"])


def test_数は小数6桁に丸める(base_config):
    base_config["building"]["height"]["value"] = 6.123456789
    scene = _scene(base_config)
    zs = {v[2] for v in _objects(scene)["body"]["vertices"]}
    assert 6.123457 in zs


def test_BUG002回帰_夜の看板は材料の色で光る(base_config):
    # 赤い看板が夜に白く光り、看板の色が消えていた
    cfg = _full(base_config)
    cfg["light"]["mode"] = "night"
    cfg.setdefault("materials", {})["red_sign"] = {"color": "#B3261E"}
    for f in cfg["building"]["facades"]:
        if f["kind"] == "sign":
            f["material"] = "red_sign"
    scene = _scene(cfg)
    sign = _objects(scene)["body_sign1"]
    red = scene["materials"]["red_sign"]["color"]
    assert sign["emission"]["color"] == pytest.approx(red)
