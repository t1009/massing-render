"""部品ごとの色分け（色の番号）のテスト。"""

import pytest

from massing_render.config.load import parse_config
from massing_render.render.ids import (
    LEVELS,
    MAX_IDS,
    STEP,
    assign_ids,
    id_raw,
    id_rgb,
    index_of_rgb,
)
from massing_render.scene.build import build_scene


def test_段と色の数():
    # 8bit の 6 段（0, 51, 102, 153, 204, 255）。3 色で 216 通り、黒は背景なので 215
    assert LEVELS == 6
    assert STEP == 51
    assert MAX_IDS == 215


@pytest.mark.parametrize(
    ("i", "rgb"),
    [
        (1, (0, 0, 51)),  # 青が 1 段
        (5, (0, 0, 255)),
        (6, (0, 51, 0)),  # 6 で緑が 1 段
        (36, (51, 0, 0)),  # 36 で赤が 1 段
        (43, (51, 51, 51)),  # 36 + 6 + 1
        (215, (255, 255, 255)),  # 5·36 + 5·6 + 5
    ],
)
def test_番号から色(i, rgb):
    assert id_rgb(i) == rgb
    assert id_raw(i) == pytest.approx(tuple(c / 255 for c in rgb))
    assert index_of_rgb(rgb) == i


@pytest.mark.parametrize(
    ("rgb", "expected"),
    [
        ((0, 0, 0), 0),
        ((4, 49, 105), 1 * 6 + 2),  # 少しずれても近い段に戻す（0, 51, 102）
        ((0, 0, 25), None),  # 段のあいだ（縁のにじみ）は戻さない
        ((0, 128, 0), None),
    ],
)
def test_色から番号_ずれの許し(rgb, expected):
    assert index_of_rgb(rgb) == expected


def _obj(name, part, category):
    return {"name": name, "part": part, "category": category}


def test_名前を書く部品を先に番号を振る():
    objs = [
        _obj("site", "site", "site"),
        _obj("car_001", "car_001", "entourage"),
        _obj("body", "body", "building"),
        _obj("body_glass0", "body_glass0", "facade"),
        _obj("body_glass0_frame", "body_glass0", "facade"),  # 窓枠はガラスと同じ部品
        _obj("ground", "ground", "ground"),
    ]
    t = assign_ids(objs)
    assert t.parts == ["body", "body_glass0", "site", "car_001"]
    assert t.index("body_glass0") == 2
    assert t.index("ground") == 0  # 地面は名前なし（背景）
    assert t.overflow == []


def test_色の数を超えたら名前なしにして注意():
    objs = [_obj(f"house{i:03d}", f"house{i:03d}", "surrounding") for i in range(220)]
    t = assign_ids(objs)
    assert len(t.parts) == MAX_IDS
    assert t.overflow == [f"house{i:03d}" for i in range(215, 220)]
    assert t.index("house219") == 0
    assert "5" in t.note() and "house215" in t.note()


def test_scene_jsonに色の番号を入れる(base_config):
    scene = build_scene(parse_config(base_config))
    ids = scene["ids"]
    assert ids["levels"] == 6
    objs = {o["name"]: o for o in scene["objects"]}
    assert ids["parts"][0] == "body"
    assert objs["body"]["id"] == 1
    assert objs["body"]["id_color"] == pytest.approx(id_raw(1))
    assert objs["ground"]["id"] == 0
    # 色分けの書き出しの設定: 表示変換なし・縁のにじみなし・ディザなし
    p = ids["pass"]
    assert p["view_transform"] == "Raw"
    assert p["filter_width"] <= 0.01
    assert p["dither"] == 0
    assert p["samples"] == 1
