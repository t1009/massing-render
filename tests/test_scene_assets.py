"""scene.json に素材と空の画像を結びつけるテスト（scene/assets.py）。"""

import math
from pathlib import Path

import pytest

from massing_render.assets.hdr import SunSpot
from massing_render.assets.polyhaven import Assets, Credit, SkyFile, TextureFiles
from massing_render.config.load import parse_config
from massing_render.scene.assets import (
    SKY_TARGET,
    SUN_CLAMP,
    attach_assets,
    hdri_rotation,
    wanted_assets,
)
from massing_render.scene.build import build_scene


def _scene(base_config, **kw):
    base_config["materials"] = {"wall": {"color": "#D9D6CF", "texture": "plaster"}}
    base_config["building"]["material"] = "wall"
    base_config.update(kw)
    return build_scene(parse_config(base_config))


def _assets(textures=("plaster",), sky_u=0.5):
    a = Assets()
    for t in textures:
        a.textures[t] = TextureFiles(Path(f"/c/{t}_diff.jpg"), Path(f"/c/{t}_disp.jpg"), 1.5)
    if sky_u is not None:
        a.sky = SkyFile(Path("/c/sky.hdr"), SunSpot(sky_u, 40.0, 5000.0, 0.5))
    a.credits.append(Credit("plaster_grey_04", "Plaster Grey 04", ("Rob Tuytel",), "CC0", "u"))
    a.notes.append("素材の注意")
    return a


def test_使う質感と空を拾う(base_config):
    tex, sky = wanted_assets(_scene(base_config))
    assert "plaster" in tex and "asphalt" in tex  # 条件ファイルの材料と、道具の既定の材料
    assert sky is True


def test_白模型は素材も空の画像も使わない(base_config):
    tex, sky = wanted_assets(_scene(base_config, look="white_model"))
    assert tex == set() and sky is False


def test_質感の画像を材料に結びつける(base_config):
    scene = _scene(base_config)
    attach_assets(scene, _assets(textures=("plaster",)))
    wall = scene["materials"]["wall"]
    assert wall["texture_files"] == {
        "color": str(Path("/c/plaster_diff.jpg")),
        "height": str(Path("/c/plaster_disp.jpg")),
        "size_m": 1.5,
    }
    # 取れなかった質感は色だけ
    assert scene["materials"]["mr_ground"]["texture_files"] is None


def test_使った素材と注意をscene_jsonに残す(base_config):
    scene = _scene(base_config)
    attach_assets(scene, _assets())
    assert scene["assets"] == [
        {
            "asset_id": "plaster_grey_04",
            "name": "Plaster Grey 04",
            "authors": ["Rob Tuytel"],
            "license": "CC0",
            "url": "u",
        }
    ]
    assert "素材の注意" in scene["notes"]


# 手で計算した正解: 図面の北の取り方は geometry/sun.py と同じ（θ = north + az を +y から時計回り）。
# 太陽の向き φ_太陽 = 90° − θ（+X から反時計回り）。空の画像の太陽 u は φ_画像 = −(u − 0.5)·360°。
# 回す角度 = φ_画像 − φ_太陽 を −180〜180 にそろえる
@pytest.mark.parametrize(
    ("u", "az", "north", "expected_deg"),
    [
        (0.5, 90.0, 0.0, 0.0),  # 画像の太陽が +X、太陽は東（+X）→ 回さない
        (0.25, 90.0, 0.0, 90.0),  # 画像の太陽が +Y（90°）、太陽 0° → 90°
        (0.5, 180.0, 0.0, 90.0),  # 太陽は南（−Y、φ=−90°）→ 0 − (−90) = 90°
        (0.5, 90.0, 30.0, 30.0),  # θ=120°、φ_太陽 = −30° → 0 − (−30) = 30°
        (0.875, 45.0, 0.0, -180.0),  # φ_画像 = −135°、φ_太陽 = 45° → −180°（180° と同じ）
    ],
)
def test_空の画像を回す角度(u, az, north, expected_deg):
    theta = math.radians(north + az)
    to_sun = (math.sin(theta), math.cos(theta), 0.5)
    got = math.degrees(hdri_rotation(u, to_sun))
    if abs(expected_deg) == 180.0:
        assert abs(got) == pytest.approx(180.0)
    else:
        assert got == pytest.approx(expected_deg)


def test_昼の空に空の画像を結びつける(base_config):
    scene = _scene(base_config)
    attach_assets(scene, _assets(sky_u=0.25))
    w = scene["world"]
    assert w["hdri_file"] == str(Path("/c/sky.hdr"))
    sun = next(lt for lt in scene["lights"] if lt["type"] == "SUN")
    to_sun = [-c for c in sun["direction"]]
    assert w["hdri_rotation_z"] == pytest.approx(hdri_rotation(0.25, to_sun))
    # 写る空の中央値を SKY_TARGET にそろえ、中央値の SUN_CLAMP 倍で切って太陽の円盤を消す
    assert w["hdri_strength"] == pytest.approx(SKY_TARGET / 0.5)
    assert w["hdri_clamp"] == pytest.approx(SUN_CLAMP * 0.5)


def test_空の画像がなければグラデーション(base_config):
    scene = _scene(base_config)
    attach_assets(scene, _assets(sky_u=None))
    w = scene["world"]
    assert w["hdri_file"] is None
    assert len(w["zenith"]) == 3 and len(w["horizon"]) == 3


def test_昼は照らす光を空と分ける(base_config):
    w = _scene(base_config)["world"]
    # 写る空・映り込みは空、照らすのは太陽と、弱い一様な光（影を真っ黒にしない）
    assert w["ambient"]["strength"] > 0
    assert w["sky_lights_scene"] is False


def test_夜は空の画像を使わない(base_config):
    scene = _scene(
        base_config,
        light={
            "mode": "night",
            "when": "2026-10-15 18:30:00+09:00",
            "latitude": 35.0,
            "longitude": 135.5,
        },
    )
    assert wanted_assets(scene)[1] is False
    attach_assets(scene, _assets(sky_u=0.5))
    assert "hdri_file" not in scene["world"]
