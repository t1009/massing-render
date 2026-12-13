"""テストで共通に使うもの。"""

import copy

import pytest

#: 最小の条件ファイル（架空の物件）。
#: 敷地 40x30 = 1200 m²、建物 24x20 = 480 m²、1階、高さ 6.5 m。
BASE_CONFIG = {
    "name": "test_site",
    "description": "テスト用の架空の物件",
    "site": {
        "outline": {"value": [[0, 0], [40, 0], [40, 30], [0, 30]], "source": "A-01: 配置図"},
        "registered_area": {"value": 1200.0, "source": "R-01: 地積"},
        "road_edges": [0],
    },
    "law": {
        "coverage_max": {"value": 0.6, "source": "B-01: 建ぺい率"},
        "floor_area_ratio_max": {"value": 2.0, "source": "B-01: 容積率"},
        "height_max": {"value": 10.0, "source": "B-01: 高さ制限"},
    },
    "building": {
        "outline": {"value": [[8, 0], [32, 0], [32, 20], [8, 20]], "source": "A-01: 配置図"},
        "height": {"value": 6.5, "source": "A-05: 南立面"},
        "floors": {"value": 1, "source": "A-02: 平面図"},
        "front_edge": 0,
    },
}


@pytest.fixture
def base_config() -> dict:
    """毎回まっさらな最小の条件ファイル（辞書）を返す。"""
    return copy.deepcopy(BASE_CONFIG)
