"""条件ファイルから測る値（建築面積・延床面積・率・最高の高さ・台数）のテスト。

正解はすべて手で計算した値。敷地は 40x30 = 1200 m²。
"""

import pytest

from massing_render.config.load import parse_config
from massing_render.geometry.measure import measure


def _m(cfg_dict):
    return measure(parse_config(cfg_dict))


def test_最小の物件(base_config):
    m = _m(base_config)
    assert m.site_area_shape == pytest.approx(1200.0)  # 40*30
    assert m.site_area == pytest.approx(1200.0)
    assert m.site_area_from == "図形"
    assert m.building_area == pytest.approx(480.0)  # 24*20
    assert m.coverage == pytest.approx(0.4)  # 480/1200
    assert m.floor_area == pytest.approx(480.0)  # 480*1階（推定）
    assert m.floor_area_estimated is True
    assert m.floor_area_ratio == pytest.approx(0.4)
    assert m.max_height == pytest.approx(6.5)
    assert m.max_height_part == "body"


def test_資料の敷地面積があれば率に使う(base_config):
    base_config["site"]["area"] = {"value": 1250.0, "source": "B-02: 建築概要"}
    m = _m(base_config)
    assert m.site_area == pytest.approx(1250.0)
    assert m.site_area_from == "資料"
    assert m.coverage == pytest.approx(480 / 1250)  # 0.384


# 建築面積の正解表。本体 (8,0)-(32,20) = 480 m² に立体を足す。
BUILDING_AREA_TABLE = [
    ("立体なし", [], 480.0, "24*20"),
    (
        "本体の中の塔屋（増えない）",
        [
            {
                "name": "tower",
                "outline": [[10, 5], [14, 5], [14, 9], [10, 9]],
                "bottom": 6.5,
                "top": 9,
            }
        ],
        480.0,
        "480",
    ),
    (
        "別棟",
        [
            {
                "name": "annex",
                "kind": "annex",
                "outline": [[34, 0], [40, 0], [40, 5], [34, 5]],
                "bottom": 0,
                "top": 3,
            }
        ],
        510.0,
        "480 + 6*5",
    ),
    (
        "庇は既定で入れない",
        [
            {
                "name": "canopy",
                "kind": "canopy",
                "outline": [[8, 20], [32, 20], [32, 22], [8, 22]],
                "bottom": 3,
                "top": 3.3,
            }
        ],
        480.0,
        "480",
    ),
    (
        "庇を入れると指定",
        [
            {
                "name": "canopy",
                "kind": "canopy",
                "outline": [[8, 20], [32, 20], [32, 22], [8, 22]],
                "bottom": 3,
                "top": 3.3,
                "in_building_area": True,
            }
        ],
        528.0,
        "480 + 24*2",
    ),
    (
        "半分はみ出す2階（重なりは1回だけ数える）",
        [
            {
                "name": "upper",
                "kind": "upper_floor",
                "outline": [[28, 10], [36, 10], [36, 14], [28, 14]],
                "bottom": 3.5,
                "top": 6.5,
            }
        ],
        496.0,
        "480 + (36-32)*4",
    ),
    (
        "本体を縮めた箱（増えない）",
        [{"name": "upper", "kind": "upper_floor", "inset": 2, "bottom": 3.5, "top": 6.5}],
        480.0,
        "480",
    ),
]


@pytest.mark.parametrize(("name", "volumes", "expected", "hand"), BUILDING_AREA_TABLE)
def test_建築面積の正解表(base_config, name, volumes, expected, hand):
    base_config["volumes"] = volumes
    assert _m(base_config).building_area == pytest.approx(expected), f"{name}: {hand}"


# 容積率の正解表。敷地 1200 m²。
FAR_TABLE = [
    # (建物の外形, 階数, 資料の延床面積, 延床面積, 推定か, 容積率, 手計算)
    ([[8, 0], [32, 0], [32, 30], [8, 30]], 3, None, 2160.0, True, 1.8, "720*3 / 1200"),
    ([[8, 0], [32, 0], [32, 30], [8, 30]], 4, None, 2880.0, True, 2.4, "720*4 / 1200"),
    ([[8, 0], [32, 0], [32, 30], [8, 30]], 4, 2400.0, 2400.0, False, 2.0, "2400 / 1200"),
]


@pytest.mark.parametrize(("outline", "floors", "doc", "fa", "est", "far", "hand"), FAR_TABLE)
def test_容積率の正解表(base_config, outline, floors, doc, fa, est, far, hand):
    base_config["building"]["outline"]["value"] = outline
    base_config["building"]["floors"]["value"] = floors
    if doc is not None:
        base_config["building"]["floor_area"] = {"value": doc, "source": "B-02: 建築概要"}
    m = _m(base_config)
    assert m.floor_area == pytest.approx(fa), hand
    assert m.floor_area_estimated is est
    assert m.floor_area_ratio == pytest.approx(far), hand


def test_最高の高さは本体と立体と屋根から(base_config):
    base_config["volumes"] = [
        {"name": "tower", "outline": [[10, 5], [14, 5], [14, 9], [10, 9]], "bottom": 6.5, "top": 9}
    ]
    m = _m(base_config)
    assert (m.max_height, m.max_height_part) == (9.0, "tower")

    base_config["roofs"] = [{"name": "roof_main", "on": "body", "parapet_top": 9.5}]
    m = _m(base_config)
    assert (m.max_height, m.max_height_part) == (9.5, "roof_main")

    base_config["roofs"] = [
        {
            "name": "roof_main",
            "on": "body",
            "parapet_top": 7.0,
            "slope": {"edge": 0, "start": 6.0, "end": 9.8},
        }
    ]
    m = _m(base_config)
    assert (m.max_height, m.max_height_part) == (9.8, "roof_main")


def test_ポール看板は高さに入れず別に出す(base_config):
    base_config["signs"] = [
        {"name": "pole_sign", "position": [2, 2], "height": 12.0, "board": [2.0, 3.0]}
    ]
    m = _m(base_config)
    assert m.max_height == pytest.approx(6.5)
    assert m.sign_heights == (("pole_sign", 12.0),)


def test_区画から数えた台数(base_config):
    base_config["parking"] = {
        "rows": [
            {"origin": [0, 22], "count": 10, "width": 2.5, "depth": 5},
            {"origin": [0, 30], "angle": 0, "count": 8, "width": 2.5, "depth": 5},
        ]
    }
    assert _m(base_config).parking_count == 18
