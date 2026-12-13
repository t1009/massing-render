"""添景（車・人・木・電柱と街灯）の置き方のテスト。正解は手で計算した座標。"""

import pytest

from massing_render.config.load import parse_config
from massing_render.geometry.entourage import (
    CAR_LENGTH,
    CAR_WIDTH,
    POLE_OFFSET,
    STREETLIGHT_ARM,
    STREETLIGHT_HEIGHT,
    place_entourage,
)
from massing_render.geometry.mesh import is_closed


def _ent(cfg_dict):
    return place_entourage(parse_config(cfg_dict))


def _bbox(points):
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return tuple(round(v, 6) + 0.0 for v in (min(xs), min(ys), max(xs), max(ys)))


def _row(**kw):
    return {"origin": [0, 22], "count": 4, "width": 2.5, "depth": 5, **kw}


def test_車は区画の真ん中に奥行きの向きで置く(base_config):
    base_config["parking"] = {"rows": [_row()]}
    base_config["entourage"] = {"cars": 1.0, "utility_poles": False}
    ent = _ent(base_config)
    cars = [b for b in ent.bodies if b.kind == "car"]
    assert len(cars) == 4
    # 1つ目の区画 x 0〜2.5、y 22〜27。車の幅 1.75 は x、長さ 4.4 は y
    assert CAR_WIDTH == 1.75 and CAR_LENGTH == 4.4
    assert _bbox(cars[0].footprint) == (0.375, 22.3, 2.125, 26.7)


def test_上向きの列の車(base_config):
    base_config["parking"] = {"rows": [_row(origin=[50, 0], angle=90, count=1)]}
    base_config["entourage"] = {"cars": 1.0, "utility_poles": False}
    car = _ent(base_config).bodies[0]
    # 区画は x 45〜50、y 0〜2.5
    assert _bbox(car.footprint) == (45.3, 0.375, 49.7, 2.125)


def test_車の割合と乱数の種(base_config):
    base_config["parking"] = {"rows": [_row(count=40)]}
    base_config["entourage"] = {"cars": 0.0, "utility_poles": False}
    assert [b for b in _ent(base_config).bodies if b.kind == "car"] == []

    base_config["entourage"] = {"cars": 0.5, "seed": 3, "utility_poles": False}
    a = [b.name for b in _ent(base_config).bodies]
    b = [b.name for b in _ent(base_config).bodies]
    assert a == b  # 同じ種なら同じ
    assert 10 < len(a) < 30

    base_config["entourage"] = {"cars": 0.5, "seed": 4, "utility_poles": False}
    c = [p.mesh.vertices[0] for p in _ent(base_config).parts]
    base_config["entourage"] = {"cars": 0.5, "seed": 3, "utility_poles": False}
    d = [p.mesh.vertices[0] for p in _ent(base_config).parts]
    assert c != d  # 種を変えれば並びが変わる


def test_人と木(base_config):
    base_config["entourage"] = {"people": [[10, -2]], "trees": [[2, 25]], "utility_poles": False}
    ent = _ent(base_config)
    names = {p.name for p in ent.parts}
    assert names == {"person_01", "tree_01", "tree_01_trunk"}
    kinds = sorted(b.kind for b in ent.bodies)
    assert kinds == ["person", "tree_crown", "tree_trunk"]


def test_電柱は道路に面した辺に沿って間隔ごと(base_config):
    # 敷地の辺0 (0,0)→(40,0)、長さ 40。外向きは -y
    base_config["entourage"] = {"pole_spacing": 10}
    ent = _ent(base_config)
    poles = [b for b in ent.bodies if b.kind == "pole"]
    # 5, 15, 25, 35 m の所、敷地の外へ 0.6 m
    centers = [_bbox(b.footprint) for b in poles]
    xs = [round((c[0] + c[2]) / 2, 6) for c in centers]
    ys = [round((c[1] + c[3]) / 2, 6) for c in centers]
    assert xs == [5, 15, 25, 35]
    assert ys == [-POLE_OFFSET] * 4
    # 街灯は道路の側へ腕を伸ばした先
    assert ent.streetlights[0] == pytest.approx(
        (5, -POLE_OFFSET - STREETLIGHT_ARM, STREETLIGHT_HEIGHT)
    )


def test_電柱の既定は30mおき(base_config):
    poles = [b for b in _ent(base_config).bodies if b.kind == "pole"]
    assert len(poles) == 1  # 15 m の所だけ（45 m は辺の外）


def test_電柱を立てない(base_config):
    base_config["entourage"] = {"utility_poles": False}
    ent = _ent(base_config)
    assert ent.parts == [] and ent.streetlights == []


def test_添景の部品は閉じていて名前が重ならない(base_config):
    base_config["parking"] = {"rows": [_row(count=12)]}
    base_config["entourage"] = {
        "cars": 1.0,
        "people": [[10, -2], [12, -2]],
        "trees": [[2, 25], [38, 25]],
        "pole_spacing": 10,
    }
    parts = _ent(base_config).parts
    names = [p.name for p in parts]
    assert len(names) == len(set(names))
    for p in parts:
        assert is_closed(p.mesh), p.name
        assert p.category == "entourage"
