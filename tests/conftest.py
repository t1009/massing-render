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


# --- PDF を作る（段階4のテスト） -------------------------------------------------------------

MM = 72 / 25.4


@pytest.fixture
def make_pdf(tmp_path):
    """reportlab で1ページの PDF を作る。draw(c) は mm で描く関数（c.scale 済み）。

    make_pdf(draw, size=(幅mm, 高さmm), rotation=0, name="drawing.pdf", folder="docs") → パス
    """
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfgen import canvas

    pdfmetrics.registerFont(UnicodeCIDFont("HeiseiKakuGo-W5"))

    def make(draw, size=(300, 200), rotation=0, name="drawing.pdf", folder="docs", pages=1):
        d = tmp_path / folder
        d.mkdir(parents=True, exist_ok=True)
        path = d / name
        c = canvas.Canvas(str(path), pagesize=(size[0] * MM, size[1] * MM))
        for i in range(pages):
            c.setPageRotation(rotation)
            c.saveState()
            c.scale(MM, MM)
            c.setLineWidth(0.25)
            c.setFont("HeiseiKakuGo-W5", 3)
            draw(c) if pages == 1 else draw(c, i)
            c.restoreState()
            c.showPage()
        c.save()
        return path

    return make
