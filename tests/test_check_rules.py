"""check の判定（spec「check」の1〜13）のテスト。

敷地は 40x30 = 1200 m²、建ぺい率の上限 60%、容積率の上限 200%、高さの制限 10 m。
"""

import pytest

from massing_render.check.findings import Level
from massing_render.check.run import evaluate
from massing_render.config.documents import DocumentIndex
from massing_render.config.load import parse_config


def _run(cfg_dict, documents=None):
    docs = DocumentIndex.model_validate({"documents": documents}) if documents is not None else None
    return evaluate(parse_config(cfg_dict), docs)


def _levels(result, no):
    return [f.level for f in result.findings if f.no == no]


def _msgs(result, no):
    return "\n".join(f.message for f in result.findings if f.no == no)


DOCS_ALL_READ = [
    {"id": "A-01", "kind": "drawing", "use": "shape", "read": True},
    {"id": "A-02", "kind": "drawing", "use": "shape", "read": True},
    {"id": "A-05", "kind": "drawing", "use": "shape", "read": True},
    {"id": "B-01", "kind": "other", "use": "shape", "read": True},
    {"id": "R-01", "kind": "registry", "use": "shape", "read": True},
]


def test_最小の物件はNGも要確認もない(base_config):
    r = _run(base_config, DOCS_ALL_READ)
    bad = [f for f in r.findings if f.level is not Level.OK]
    assert bad == []
    assert r.worst is Level.OK
    assert {f.no for f in r.findings} == set(range(1, 14))  # どの項目も1行は出る


# --- 1 建物の位置 ------------------------------------------------------------


def test_1_敷地の辺にぴったり接する建物はOK(base_config):
    base_config["building"]["outline"]["value"] = [[0, 0], [24, 0], [24, 30], [0, 30]]
    assert _levels(_run(base_config), 1) == [Level.OK]


def test_1_1cmはみ出す建物はNG(base_config):
    base_config["building"]["outline"]["value"] = [[8, -0.01], [32, -0.01], [32, 20], [8, 20]]
    r = _run(base_config)
    assert Level.NG in _levels(r, 1)
    assert "0.24" in _msgs(r, 1)  # 24 * 0.01


def test_1_敷地の外の立体は理由があってもNG(base_config):
    base_config["volumes"] = [
        {
            "name": "canopy",
            "kind": "canopy",
            "outline": [[8, -2], [32, -2], [32, 0], [8, 0]],
            "bottom": 3,
            "top": 3.3,
            "reason": "正面の庇（A-05）",
        }
    ]
    r = _run(base_config)
    assert Level.NG in _levels(r, 1)
    assert "canopy" in _msgs(r, 1)
    assert r.worst is Level.NG


def test_1_凹んだ敷地の凹みに入る建物はNG(base_config):
    # L字の敷地。(12,12)-(20,20) は凹みの部分
    base_config["site"]["outline"]["value"] = [
        [0, 0],
        [30, 0],
        [30, 10],
        [10, 10],
        [10, 25],
        [0, 25],
    ]
    base_config["site"]["registered_area"]["value"] = 450.0
    base_config["building"]["outline"]["value"] = [[12, 12], [20, 12], [20, 20], [12, 20]]
    assert Level.NG in _levels(_run(base_config), 1)


# --- 2 本体の外の立体 ---------------------------------------------------------

CANOPY_OUT_OF_BODY = {
    "name": "canopy",
    "kind": "canopy",
    "outline": [[8, 20], [32, 20], [32, 22], [8, 22]],
    "bottom": 3,
    "top": 3.3,
}


def test_2_本体の外の立体に理由がなければ要確認(base_config):
    base_config["volumes"] = [dict(CANOPY_OUT_OF_BODY)]
    r = _run(base_config)
    assert _levels(r, 2) == [Level.WARN]
    assert "canopy" in _msgs(r, 2)


def test_2_理由があればOK(base_config):
    base_config["volumes"] = [{**CANOPY_OUT_OF_BODY, "reason": "北側の庇（A-06 北立面）"}]
    r = _run(base_config)
    assert _levels(r, 2) == [Level.OK]
    assert "北側の庇" in _msgs(r, 2)


def test_2_本体の中の立体と縮めた箱は理由が要らない(base_config):
    base_config["volumes"] = [
        {"name": "tower", "outline": [[10, 5], [14, 5], [14, 9], [10, 9]], "bottom": 6.5, "top": 9},
        {"name": "upper", "inset": 1, "bottom": 3.5, "top": 6.5},
    ]
    assert _levels(_run(base_config), 2) == [Level.OK]


# --- 3 敷地の面積 -------------------------------------------------------------


@pytest.mark.parametrize(
    ("height", "registered", "level", "hand"),
    [
        (30, 1205.0, Level.OK, "|1200-1205|/1205 = 0.41%"),
        (30, 1230.0, Level.WARN, "|1200-1230|/1230 = 2.4%"),
        (30.3, 1200.0, Level.OK, "40*30.3=1212、差 12 = 1200 の 1% ちょうど"),
        (30.31, 1200.0, Level.WARN, "40*30.31=1212.4、差 12.4 = 1.03%"),
    ],
)
def test_3_敷地の面積と登記の面積(base_config, height, registered, level, hand):
    base_config["site"]["outline"]["value"] = [[0, 0], [40, 0], [40, height], [0, height]]
    base_config["site"]["registered_area"]["value"] = registered
    assert _levels(_run(base_config), 3) == [level], hand


def test_3_許容は変えられる(base_config):
    base_config["site"]["registered_area"]["value"] = 1230.0  # 2.4% ずれ
    base_config["site"]["area_tolerance"] = 0.03
    assert _levels(_run(base_config), 3) == [Level.OK]


def test_3_登記の面積がなければ要確認(base_config):
    del base_config["site"]["registered_area"]
    assert _levels(_run(base_config), 3) == [Level.WARN]


# --- 4 建ぺい率 ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("x2", "level", "hand"),
    [
        (32, Level.OK, "24*30=720、720/1200 = 60% ちょうど"),
        (32.01, Level.NG, "24.01*30=720.3、60.025%"),
    ],
)
def test_4_建ぺい率の境界(base_config, x2, level, hand):
    base_config["building"]["outline"]["value"] = [[8, 0], [x2, 0], [x2, 30], [8, 30]]
    assert _levels(_run(base_config), 4) == [level], hand


def test_4_資料の建築面積と計算が違えば要確認(base_config):
    base_config["building"]["building_area"] = {"value": 470.0, "source": "B-02: 建築概要"}
    r = _run(base_config)
    assert Level.WARN in _levels(r, 4)
    assert "470" in _msgs(r, 4) and "480" in _msgs(r, 4)


def test_4_資料の建築面積と計算が合えばOK(base_config):
    base_config["building"]["building_area"] = {"value": 480.0, "source": "B-02: 建築概要"}
    assert _levels(_run(base_config), 4) == [Level.OK, Level.OK]


# --- 5 容積率 -----------------------------------------------------------------


def test_5_延床面積がなければ推定したことを書く(base_config):
    r = _run(base_config)
    assert _levels(r, 5) == [Level.OK]
    assert "推定" in _msgs(r, 5)


def test_5_容積率を超えればNG(base_config):
    base_config["building"]["outline"]["value"] = [[8, 0], [32, 0], [32, 30], [8, 30]]
    base_config["building"]["floors"]["value"] = 4  # 720*4/1200 = 240%
    assert _levels(_run(base_config), 5) == [Level.NG]


def test_5_資料の延床面積でちょうど上限はOK(base_config):
    base_config["building"]["floor_area"] = {"value": 2400.0, "source": "B-02: 建築概要"}
    r = _run(base_config)
    assert _levels(r, 5) == [Level.OK]
    assert "推定" not in _msgs(r, 5)


# --- 6 高さ -------------------------------------------------------------------


def test_6_制限ちょうどはOK_超えればNG(base_config):
    base_config["building"]["height"]["value"] = 10.0
    assert _levels(_run(base_config), 6) == [Level.OK]
    base_config["roofs"] = [{"name": "roof_main", "on": "body", "parapet_top": 10.2}]
    r = _run(base_config)
    assert _levels(r, 6) == [Level.NG]
    assert "roof_main" in _msgs(r, 6)


def test_6_高さの制限が書いてなければ要確認(base_config):
    del base_config["law"]["height_max"]
    assert _levels(_run(base_config), 6) == [Level.WARN]


def test_6_ポール看板は制限を超えても別の行で出すだけ(base_config):
    base_config["signs"] = [
        {"name": "pole_sign", "position": [2, 2], "height": 12.0, "board": [2.0, 3.0]}
    ]
    r = _run(base_config)
    assert _levels(r, 6) == [Level.OK, Level.OK]
    assert "pole_sign" in _msgs(r, 6)
    assert "対象外" in _msgs(r, 6)


# --- 7 駐車台数 ---------------------------------------------------------------

PARKING_ROWS = [
    {"origin": [0, 22], "count": 10, "width": 2.5, "depth": 5},
    {"origin": [0, 30], "count": 8, "width": 2.5, "depth": 5},
]


@pytest.mark.parametrize(("doc", "level"), [(18, Level.OK), (17, Level.WARN), (None, Level.WARN)])
def test_7_駐車台数(base_config, doc, level):
    base_config["parking"] = {"rows": PARKING_ROWS}
    if doc is not None:
        base_config["parking"]["count"] = {"value": doc, "source": "A-01: 駐車台数"}
    assert _levels(_run(base_config), 7) == [level]


def test_7_駐車場がなければOK(base_config):
    assert _levels(_run(base_config), 7) == [Level.OK]


# --- 8 根拠 -------------------------------------------------------------------


def test_8_根拠のない値と仮置きの値を一覧にする(base_config):
    base_config["building"]["floors"] = 1  # 根拠なし
    base_config["signs"] = [
        {
            "name": "pole_sign",
            "position": {"value": [2, 2], "source": "A-01"},
            "height": {"value": 8.0, "source": "M-01: 打合せ", "provisional": True},
            "board": {"value": [2.0, 3.0], "source": "M-01: 打合せ", "provisional": True},
        }
    ]
    r = _run(base_config)
    assert _levels(r, 8) == [Level.WARN, Level.WARN, Level.WARN]
    msg = _msgs(r, 8)
    assert "building.floors" in msg and "根拠なし" in msg
    assert "signs[pole_sign].height" in msg and "仮置き" in msg


# --- 9 突き合わせ -------------------------------------------------------------


def test_9_2つの資料の値に差があれば要確認(base_config):
    base_config["building"]["height"]["cross"] = {"value": 6.45, "source": "A-07: 断面"}
    r = _run(base_config)
    assert _levels(r, 9) == [Level.WARN]
    assert "6.45" in _msgs(r, 9) and "A-07" in _msgs(r, 9)


def test_9_差がなければOK(base_config):
    base_config["building"]["height"]["cross"] = {"value": 6.5, "source": "A-07: 断面"}
    assert _levels(_run(base_config), 9) == [Level.OK]


def test_9_許容の中の差はOK(base_config):
    base_config["building"]["height"]["cross"] = {
        "value": 6.45,
        "source": "A-07: 断面",
        "tolerance": 0.05,
    }
    assert _levels(_run(base_config), 9) == [Level.OK]


def test_9_点の並びも突き合わせる(base_config):
    base_config["site"]["outline"]["cross"] = {
        "value": [[0, 0], [40, 0], [40, 30.2], [0, 30]],
        "source": "B-02: 建築概要 求積図",
    }
    assert _levels(_run(base_config), 9) == [Level.WARN]


# --- 10・11 資料一覧 ----------------------------------------------------------


def test_10_読んでいない資料を根拠に書いたらNG(base_config):
    docs = [d if d["id"] != "A-05" else {**d, "read": False} for d in DOCS_ALL_READ]
    r = _run(base_config, docs)
    assert Level.NG in _levels(r, 10)
    assert "building.height" in _msgs(r, 10)


def test_10_仮置きの値でも読んでいない資料ならNG(base_config):
    base_config["building"]["height"]["provisional"] = True
    docs = [d if d["id"] != "A-05" else {**d, "read": False} for d in DOCS_ALL_READ]
    assert Level.NG in _levels(_run(base_config, docs), 10)


def test_10_突き合わせの資料も見る(base_config):
    base_config["building"]["height"]["cross"] = {"value": 6.5, "source": "A-07: 断面"}
    docs = [*DOCS_ALL_READ, {"id": "A-07", "kind": "drawing", "use": "shape", "read": False}]
    assert Level.NG in _levels(_run(base_config, docs), 10)


def test_11_資料一覧にない資料が根拠なら要確認(base_config):
    docs = [d for d in DOCS_ALL_READ if d["id"] != "R-01"]
    r = _run(base_config, docs)
    assert _levels(r, 11) == [Level.WARN]
    assert "R-01" in _msgs(r, 11) and "site.registered_area" in _msgs(r, 11)


def test_11_仮置きの値は資料一覧になくても11では出さない(base_config):
    # 仮置きは 8 で要確認に出るので、11 は確定の値だけを見る
    base_config["building"]["height"] = {"value": 6.5, "source": "Z-99", "provisional": True}
    assert _levels(_run(base_config, DOCS_ALL_READ), 11) == [Level.OK]


def test_11_資料一覧がなければ要確認(base_config):
    r = _run(base_config, None)
    assert _levels(r, 11) == [Level.WARN]
    assert "資料一覧" in _msgs(r, 11)


def test_11_資料一覧のidは大文字小文字をそろえて引く(base_config):
    docs = [{**d, "id": d["id"].lower()} for d in DOCS_ALL_READ]
    assert _levels(_run(base_config, docs), 11) == [Level.OK]


# --- 12 周りの建物 ------------------------------------------------------------


def test_12_敷地に重なる周りの建物は要確認(base_config):
    base_config["surroundings"] = [
        {"name": "east_shop", "outline": [[38, 5], [50, 5], [50, 15], [38, 15]], "height": 8}
    ]
    r = _run(base_config)
    assert _levels(r, 12) == [Level.WARN]
    assert "east_shop" in _msgs(r, 12) and "20" in _msgs(r, 12)  # 重なり 2*10


def test_12_敷地に接するだけならOK(base_config):
    base_config["surroundings"] = [
        {"name": "east_shop", "outline": [[40, 5], [50, 5], [50, 15], [40, 15]], "height": 8}
    ]
    assert _levels(_run(base_config), 12) == [Level.OK]


# --- 13 添景 ------------------------------------------------------------------


def _parking(origin, count=2, angle=0):
    return {"rows": [{"origin": origin, "angle": angle, "count": count, "width": 2.5, "depth": 5}]}


def test_13_建物にめり込む車は要確認(base_config):
    # 本体 (8,0)-(32,20) の中に区画がある
    base_config["parking"] = _parking([8, 5])
    base_config["entourage"] = {"cars": 1.0}
    r = _run(base_config)
    assert _levels(r, 13) == [Level.WARN, Level.WARN]
    assert "car_001" in _msgs(r, 13) and "body" in _msgs(r, 13)


def test_13_庇の下の車は高さが重ならないのでOK(base_config):
    # 庇は y 20〜22、高さ 3.0〜3.3。車は y 20.3〜24.7 だが高さ 0〜1.45
    base_config["volumes"] = [
        {
            "name": "canopy",
            "kind": "canopy",
            "outline": [[8, 20], [32, 20], [32, 22], [8, 22]],
            "bottom": 3.0,
            "top": 3.3,
            "reason": "北の庇",
        }
    ]
    base_config["parking"] = _parking([10, 20])
    base_config["entourage"] = {"cars": 1.0}
    assert _levels(_run(base_config), 13) == [Level.OK]


def test_13_木の枝が建物にかかれば要確認_辺で接するだけならOK(base_config):
    # 枝の半径 2.0。(6,10) なら x 4〜8 で本体の辺 x=8 に接するだけ
    base_config["entourage"] = {"trees": [[6, 10]]}
    assert _levels(_run(base_config), 13) == [Level.OK]
    base_config["entourage"] = {"trees": [[6.5, 10]]}
    r = _run(base_config)
    assert _levels(r, 13) == [Level.WARN]
    assert "tree_01" in _msgs(r, 13)


def test_13_ポール看板の柱にめり込む人は要確認(base_config):
    base_config["signs"] = [
        {"name": "pole_sign", "position": [2, 2], "height": 8.0, "board": [2.0, 3.0]}
    ]
    base_config["entourage"] = {"people": [[2.1, 2.0]]}
    r = _run(base_config)
    assert _levels(r, 13) == [Level.WARN]
    assert "pole_sign" in _msgs(r, 13)


def test_13_電柱にめり込む車は要確認(base_config):
    # 電柱は (15, -0.6)。区画を道路側に置く
    base_config["parking"] = _parking([13, -5], count=1)  # 車は y -4.7〜-0.3（本体は y 0 から）
    base_config["entourage"] = {"cars": 1.0}
    r = _run(base_config)
    assert _levels(r, 13) == [Level.WARN]
    assert "utility_pole_01" in _msgs(r, 13)
