"""段階2で足した条件ファイルの項目のテスト（外装の出・カメラ・光・添景・書き出しの設定）。"""

import datetime as dt

import pytest

from massing_render.config.load import ConfigError, parse_config


def _errors(data) -> str:
    with pytest.raises(ConfigError) as e:
        parse_config(data)
    return str(e.value)


def _facade(kind, **kw):
    return {"edge": 0, "along": [2, 10], "z": [0, 3], "kind": kind, **kw}


@pytest.mark.parametrize(
    ("kind", "expected"),
    [("glass", 0.08), ("canopy", 1.0), ("louver", 0.15), ("sign", 0.12), ("panel", 0.03)],
)
def test_外装の出の既定(base_config, kind, expected):
    base_config["building"]["facades"] = [_facade(kind)]
    assert parse_config(base_config).building.facades[0].projection == expected


def test_外装の出を書ける(base_config):
    base_config["building"]["facades"] = [
        _facade("canopy", depth={"value": 1.8, "source": "A-05: 庇の出"})
    ]
    assert parse_config(base_config).building.facades[0].projection == 1.8


def test_ルーバーの間隔はルーバーだけ(base_config):
    base_config["building"]["facades"] = [_facade("louver", pitch=0.4)]
    assert parse_config(base_config).building.facades[0].pitch == 0.4
    base_config["building"]["facades"] = [_facade("panel", pitch=0.4)]
    assert "pitch" in _errors(base_config)


def test_光の日時にはタイムゾーンが要る(base_config):
    base_config["light"] = {
        "when": dt.datetime(2026, 6, 21, 14, 0),
        "latitude": 35,
        "longitude": 137,
    }
    msg = _errors(base_config)
    assert "light.when" in msg and "タイムゾーン" in msg


def test_光の日時(base_config):
    when = dt.datetime(2026, 6, 21, 14, 0, tzinfo=dt.timezone(dt.timedelta(hours=9)))
    base_config["light"] = {"when": when, "latitude": 35, "longitude": 137, "mode": "night"}
    light = parse_config(base_config).light
    assert light.when == when
    assert light.mode == "night"


@pytest.mark.parametrize(
    ("cam", "path"),
    [
        ({"name": "e", "kind": "eye", "horizon": 1.2}, "cameras[0].horizon"),
        ({"name": "a", "kind": "aerial", "elevation": 95}, "cameras[0].elevation"),
        ({"name": "e", "kind": "eye", "distance": -3}, "cameras[0].distance"),
        ({"name": "e", "kind": "eye", "lens_mm": 0}, "cameras[0].lens_mm"),
    ],
)
def test_カメラの細かい指定の範囲(base_config, cam, path):
    base_config["cameras"] = [cam]
    assert path in _errors(base_config)


def test_添景の既定(base_config):
    e = parse_config(base_config).entourage
    assert e.cars == 0.6
    assert e.people == []
    assert e.trees == []
    assert e.utility_poles is True


def test_添景を書ける(base_config):
    base_config["entourage"] = {
        "cars": 0.3,
        "seed": 7,
        "people": [[10, -2], [12, -2.5]],
        "trees": [[2, 28]],
        "utility_poles": False,
    }
    e = parse_config(base_config).entourage
    assert e.people == [(10.0, -2.0), (12.0, -2.5)]
    assert e.seed == 7


def test_車の割合は0から1(base_config):
    base_config["entourage"] = {"cars": 1.5}
    assert "entourage.cars" in _errors(base_config)


def test_書き出しの設定の既定(base_config):
    r = parse_config(base_config).render
    assert r.width == 1920
    assert r.samples == 64


def test_パラペット天端が下の部品より低ければ止める(base_config):
    base_config["roofs"] = [{"name": "roof_main", "on": "body", "parapet_top": 6.0}]  # 本体 6.5
    msg = _errors(base_config)
    assert "roofs[0].parapet_top" in msg and "6.5" in msg


def test_看板の板がポールより高ければ止める(base_config):
    base_config["signs"] = [
        {"name": "pole_sign", "position": [2, 2], "height": 3.0, "board": [2, 4]}
    ]
    assert "signs[0].board" in _errors(base_config)


def test_質感の名前は素材の一覧から選ぶ(base_config):
    base_config["materials"] = {"louver": {"color": "#6B5E4F", "texture": "wood"}}
    msg = _errors(base_config)
    assert "materials.louver.texture" in msg
    assert "plaster" in msg  # 選べる名前を出す


def test_質感の名前の型と素材の一覧が同じ():
    from typing import get_args

    from massing_render.assets.catalog import TEXTURE_NAMES
    from massing_render.config.model import TextureName

    assert tuple(sorted(get_args(TextureName))) == TEXTURE_NAMES
