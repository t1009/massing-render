"""名前の決まりのテスト（spec「名前の決まり」）。

名前がぶつかると、名前つきパース・重ね図・指摘の表で部品を取り違える。読む段階で止める。
"""

import pytest

from massing_render.config.load import ConfigError, parse_config

BOX = [[10, 5], [14, 5], [14, 9], [10, 9]]
OUTSIDE = [[50, 50], [60, 50], [60, 60], [50, 60]]


def _vol(name):
    return {"name": name, "outline": BOX, "bottom": 6.5, "top": 9}


def _sur(name):
    return {"name": name, "outline": OUTSIDE, "height": 10}


def _errors(data) -> str:
    with pytest.raises(ConfigError) as e:
        parse_config(data)
    return str(e.value)


@pytest.mark.parametrize("name", ["塔屋", "tower 1", "tower.001", "_tower", ""])
def test_名前は半角英数字(base_config, name):
    base_config["volumes"] = [_vol(name)]
    assert "volumes[0].name" in _errors(base_config)


def test_物件の名前も半角英数字(base_config):
    base_config["name"] = "ロードサイド店舗"
    assert "name" in _errors(base_config)


def test_同じ名前の立体と周りの建物(base_config):
    base_config["volumes"] = [_vol("annex")]
    base_config["surroundings"] = [_sur("annex")]
    msg = _errors(base_config)
    assert "annex" in msg
    assert "volumes[0]" in msg and "surroundings[0]" in msg


def test_大文字小文字だけ違う部品の名前(base_config):
    base_config["volumes"] = [_vol("Tower"), {**_vol("tower"), "outline": BOX}]
    assert "Tower" in _errors(base_config)


def test_大文字小文字だけ違う2つのカメラ(base_config):
    base_config["cameras"] = [
        {"name": "Eye", "kind": "eye"},
        {"name": "eye", "kind": "eye"},
    ]
    msg = _errors(base_config)
    assert "cameras[0]" in msg and "cameras[1]" in msg


@pytest.mark.parametrize("name", ["body", "Body", "SIGN", "ground", "site"])
def test_道具が使う名前は使えない(base_config, name):
    base_config["volumes"] = [_vol(name)]
    assert "予約" in _errors(base_config)


@pytest.mark.parametrize(("a", "b"), [("tower", "tower_roof"), ("tower", "Tower-2")])
def test_名前に別の名前が接尾辞つきで重なる(base_config, a, b):
    base_config["volumes"] = [_vol(a)]
    base_config["roofs"] = [{"name": b, "on": a, "parapet_top": 9.5}]
    msg = _errors(base_config)
    assert a in msg and b in msg


def test_道具の名前に接尾辞をつけた名前も止める(base_config):
    # 道具は本体の部品を body_xxx のように名づけるので、body_annex は取り違える
    base_config["volumes"] = [_vol("body_annex")]
    assert "body" in _errors(base_config)


def test_接尾辞でない重なりはよい(base_config):
    # towerx は tower に区切りなしで続くだけなので、取り違えない（名前は完全一致で引く）
    base_config["volumes"] = [_vol("tower"), _vol("towerx")]
    parse_config(base_config)


@pytest.mark.parametrize("name", ["eye_named", "EYE_IDS", "eye_mask", "front_work"])
def test_出力の接尾辞と紛れるカメラ名(base_config, name):
    base_config["cameras"] = [{"name": name, "kind": "eye"}]
    msg = _errors(base_config)
    assert "cameras[0].name" in msg
    assert "接尾辞" in msg


def test_カメラ名と部品の名前は別でよい(base_config):
    base_config["volumes"] = [_vol("tower")]
    base_config["cameras"] = [{"name": "tower", "kind": "eye"}]
    parse_config(base_config)


def test_名前の問題はまとめて出す(base_config):
    base_config["volumes"] = [_vol("body"), _vol("annex")]
    base_config["surroundings"] = [_sur("annex")]
    msg = _errors(base_config)
    assert "body" in msg and "annex" in msg


def test_BUG001回帰_ポール看板にpole_signと名づけられる(base_config):
    # BUG-001 回帰: 電柱の予約名を pole にしていたため、接尾辞の決まりで pole_sign が止められた
    base_config["signs"] = [
        {"name": "pole_sign", "position": [2, 2], "height": 8.0, "board": [2.0, 3.0]}
    ]
    cfg = parse_config(base_config)
    assert cfg.signs[0].name == "pole_sign"


@pytest.mark.parametrize("name", ["mr_glass", "MR_wall"])
def test_材料の名前はmr_で始められない(base_config, name):
    base_config["materials"] = {name: {"color": "#FFFFFF"}}
    assert f"materials.{name}" in _errors(base_config)
