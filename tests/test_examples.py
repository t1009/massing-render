"""見本の架空物件で check が手計算どおりに動くことのテスト。

正解は examples/roadside_store/site.yaml の冒頭に書いた手計算。
"""

from pathlib import Path

import pytest

from massing_render.check.findings import Level
from massing_render.check.run import evaluate
from massing_render.cli import main
from massing_render.config.load import load_config
from massing_render.workdir import ENV_WORKDIR

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
ROADSIDE = EXAMPLES / "roadside_store" / "site.yaml"


@pytest.fixture(scope="module")
def roadside():
    loaded = load_config(ROADSIDE)
    return evaluate(loaded.config, loaded.documents)


def test_ロードサイドの店舗_計算した値(roadside):
    m = roadside.measurements
    assert m.site_area_shape == pytest.approx(2700.0)  # 60*45
    assert m.building_area == pytest.approx(720.0)  # 36*20、庇は入れない
    assert m.coverage == pytest.approx(720 / 2700)  # 26.67%
    assert m.floor_area == pytest.approx(702.40)  # 資料
    assert m.floor_area_estimated is False
    assert m.max_height == pytest.approx(6.6)
    assert m.max_height_part == "roof_main"
    assert m.parking_count == 34  # 14+14+6


def test_ロードサイドの店舗_NGなしで仮置きが要確認に出る(roadside):
    assert roadside.count(Level.NG) == 0
    warns = [f for f in roadside.findings if f.level is Level.WARN]
    assert {f.no for f in warns} == {8}
    paths = {f.message.split(":")[0] for f in warns}
    assert paths == {
        "building.facades[2].z",
        "signs[pole_sign].height",
        "signs[pole_sign].board",
        "surroundings[east_shop].outline",
        "surroundings[east_shop].height",
        "surroundings[west_house].outline",
        "surroundings[west_house].height",
    }


def test_ロードサイドの店舗_コマンドで動く(tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_WORKDIR, str(tmp_path))
    assert main(["check", str(ROADSIDE)]) == 0
    assert (tmp_path / "roadside_store" / "report.md").is_file()


# --- 白模型の事務所 -----------------------------------------------------------

OFFICE = EXAMPLES / "white_office" / "site.yaml"


@pytest.fixture(scope="module")
def office():
    loaded = load_config(OFFICE)
    return evaluate(loaded.config, loaded.documents)


def test_白模型の事務所_計算した値(office):
    m = office.measurements
    assert m.site_area_shape == pytest.approx(1080.0)  # 36*30
    assert m.building_area == pytest.approx(504.0)  # 28*18、塔屋は中、庇は入れない
    assert m.floor_area == pytest.approx(2520.0)  # 504*5（推定）
    assert m.floor_area_estimated is True
    assert m.floor_area_ratio == pytest.approx(2520 / 1080)
    assert (m.max_height, m.max_height_part) == (23.5, "roof_ph")


def test_白模型の事務所_NGなしで仮置き10個が要確認(office):
    assert office.count(Level.NG) == 0
    warns = [f for f in office.findings if f.level is Level.WARN]
    assert len(warns) == 10
    assert {f.no for f in warns} == {8}


# --- 白模型の事務所の直した版（compare の見本） ----------------------------------------------

OFFICE_V2 = EXAMPLES / "white_office_v2" / "site.yaml"


def test_白模型の事務所の直した版_庇と塔屋だけが変わる():
    loaded = load_config(OFFICE_V2)
    r = evaluate(loaded.config, loaded.documents)
    m = r.measurements
    assert m.building_area == pytest.approx(504.0)  # 庇は入れないので変わらない
    assert (m.max_height, m.max_height_part) == (24.5, "roof_ph")  # 23.5 + 1
    canopy = next(v for v in loaded.config.volumes if v.name == "entrance_canopy")
    ys = [y for _, y in canopy.outline.value]
    assert max(ys) - min(ys) == pytest.approx(4.0)  # 出 2.5 m → 4 m
    assert r.count(Level.NG) == 0


# --- 見本の scene.json ----------------------------------------------------------


@pytest.mark.parametrize("path", [ROADSIDE, OFFICE, OFFICE_V2])
def test_見本のscene_jsonを作れる(path):
    import json

    from massing_render.scene.build import build_scene

    cfg = load_config(path).config
    scene = json.loads(json.dumps(build_scene(cfg)))
    names = [o["name"].casefold() for o in scene["objects"]]
    assert len(names) == len(set(names))
    assert {c["name"] for c in scene["cameras"]} == {c.name for c in cfg.cameras}
    for o in scene["objects"]:
        assert o["material"] in scene["materials"]
    if cfg.look == "white_model":
        assert set(scene["materials"]) <= {
            "mr_white",
            "mr_white_glass",
            "mr_white_ground",
            "mr_white_line",
        }
