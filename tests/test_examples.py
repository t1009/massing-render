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
