"""建物の部品の形のテスト。

本体は (8,0)-(32,0)-(32,20)-(8,20)、高さ 6.5 m。辺0 は南の面 (8,0)→(32,0)、外向きは -y。
正解は手で計算した座標と体積。
"""

import pytest

from massing_render.config.load import parse_config
from massing_render.geometry.mesh import bounds, is_closed, signed_volume
from massing_render.geometry.parts import build_parts, roof_heights


def _parts(cfg_dict):
    return {p.name: p for p in build_parts(parse_config(cfg_dict))}


def _bounds(part):
    (x0, y0, z0), (x1, y1, z1) = bounds(part.mesh)
    return tuple(round(v, 6) + 0.0 for v in (x0, y0, z0, x1, y1, z1))


def test_本体(base_config):
    body = _parts(base_config)["body"]
    assert body.part == "body"
    assert body.category == "building"
    assert is_closed(body.mesh)
    assert signed_volume(body.mesh) == pytest.approx(480 * 6.5)


def test_ガラスは壁の外に付き方立で割る(base_config):
    base_config["building"]["facades"] = [
        {"edge": 0, "along": [2, 10], "z": [0, 3], "kind": "glass", "panes": 4}
    ]
    parts = _parts(base_config)
    pane = parts["body_glass0"]
    # 辺0 の始点 x=8 から 2〜10 m → x 10〜18。壁の外 0.005〜0.025 m（-y の向き）
    assert _bounds(pane) == (10, -0.025, 0, 18, -0.005, 3)
    assert pane.role == "glass"
    frame = parts["body_glass0_frame"]
    assert frame.part == "body_glass0"
    assert is_closed(frame.mesh)
    # 枠4本 + 方立3本 = 箱7つ
    assert len(frame.mesh.vertices) == 7 * 8
    # 窓枠と方立の出は既定 0.08 m
    assert _bounds(frame) == (10, -0.08, 0, 18, 0, 3)


def test_方立の位置(base_config):
    base_config["building"]["facades"] = [
        {"edge": 0, "along": [2, 10], "z": [0, 3], "kind": "glass", "panes": 4}
    ]
    frame = _parts(base_config)["body_glass0_frame"]
    # 箱は8頂点ずつ。5〜7番目の箱が方立。中心は x = 10 + 8*k/4 = 12, 14, 16
    centers = []
    for k in range(4, 7):
        xs = [v[0] for v in frame.mesh.vertices[8 * k : 8 * k + 8]]
        centers.append(round((min(xs) + max(xs)) / 2, 6))
    assert centers == [12, 14, 16]


def test_時計回りの外形でも外装は外に付く(base_config):
    # 辺0 は西の面 (8,0)→(8,20)、外向きは -x
    base_config["building"]["outline"]["value"] = [[8, 0], [8, 20], [32, 20], [32, 0]]
    base_config["building"]["facades"] = [
        {"edge": 0, "along": [2, 10], "z": [0, 3], "kind": "panel"}
    ]
    assert _bounds(_parts(base_config)["body_panel0"]) == (7.97, 2, 0, 8, 10, 3)


def test_ルーバーの羽(base_config):
    base_config["building"]["facades"] = [
        {"edge": 0, "along": [2, 4], "z": [1, 5], "kind": "louver", "pitch": 0.5}
    ]
    louver = _parts(base_config)["body_louver0"]
    # 羽は x = 10, 10.5, 11, 11.5（12 からは厚み 0.04 が範囲を出る）
    assert len(louver.mesh.vertices) == 4 * 8
    assert _bounds(louver) == (10, -0.15, 1, 11.54, 0, 5)


def test_外装の庇は出の分だけ外へ(base_config):
    base_config["building"]["facades"] = [
        {"edge": 0, "along": [0, 24], "z": [3, 3.2], "kind": "canopy", "depth": 1.8}
    ]
    assert _bounds(_parts(base_config)["body_canopy0"]) == (8, -1.8, 3, 32, 0, 3.2)


def test_立体と外周の壁だけの立体(base_config):
    base_config["volumes"] = [
        {"name": "tower", "outline": [[10, 5], [14, 5], [14, 9], [10, 9]], "bottom": 6.5, "top": 9},
        {
            "name": "wall_box",
            "outline": [[20, 5], [30, 5], [30, 15], [20, 15]],
            "bottom": 6.5,
            "top": 7.5,
            "shell": 0.2,
        },
        {
            "name": "canopy",
            "kind": "canopy",
            "outline": [[8, -2], [32, -2], [32, 0], [8, 0]],
            "bottom": 3,
            "top": 3.3,
        },
    ]
    parts = _parts(base_config)
    assert signed_volume(parts["tower"].mesh) == pytest.approx(16 * 2.5)
    # 外 10x10=100、内 9.6x9.6=92.16、差 7.84、高さ 1
    assert signed_volume(parts["wall_box"].mesh) == pytest.approx(7.84)
    assert parts["canopy"].role == "canopy"
    assert parts["tower"].role == "volume"


def test_パラペットと笠木(base_config):
    base_config["roofs"] = [{"name": "roof_main", "on": "body", "parapet_top": 7.0}]
    parts = _parts(base_config)
    parapet = parts["roof_main_parapet"]
    assert parapet.part == "roof_main"
    # 本体の天端 6.5 から 笠木の下 6.95 まで。厚み 0.2
    # 体積 = (24*20 - 23.6*19.6) * 0.45 = 17.44 * 0.45
    assert signed_volume(parapet.mesh) == pytest.approx(17.44 * 0.45)
    coping = parts["roof_main_coping"]
    # 笠木は外へ 0.03 出し、厚み 0.26、6.95〜7.0
    assert _bounds(coping) == (7.97, -0.03, 6.95, 32.03, 20.03, 7.0)
    roof = parts["roof_main"]
    # 平らな屋根はパラペットの内側に、本体の天端から 0.02
    assert _bounds(roof) == (8.2, 0.2, 6.5, 31.8, 19.8, 6.52)


def test_勾配屋根の高さ(base_config):
    base_config["roofs"] = [
        {
            "name": "roof_main",
            "on": "body",
            "parapet_top": 7.0,
            "slope": {"edge": 0, "start": 5.6, "end": 6.4},
        }
    ]
    roof = _parts(base_config)["roof_main"]
    tops = sorted({round(v[2], 6) for v in roof.mesh.vertices})
    # パラペットの内側 y=0.2 で 5.6 + 0.8*0.2/20 = 5.608、y=19.8 で 5.6 + 0.8*19.8/20 = 6.392
    # 屋根の厚み 0.15 の下の面も入る
    assert tops == [5.458, 5.608, 6.242, 6.392]
    assert is_closed(roof.mesh)


def test_勾配屋根の起点の外の点は起点の高さ(base_config):
    # L字の本体。起点は辺2 (30,10)→(10,10)。内側は -y の向きで、y=0 がいちばん遠い（10 m）
    # 上の腕 (y>10) は起点の辺の外なので、起点の高さに抑える
    base_config["building"]["outline"]["value"] = [
        [0, 0],
        [30, 0],
        [30, 10],
        [10, 10],
        [10, 25],
        [0, 25],
    ]
    base_config["roofs"] = [
        {
            "name": "roof_main",
            "on": "body",
            "parapet_top": 7.0,
            "slope": {"edge": 2, "start": 5.0, "end": 6.0},
        }
    ]
    cfg = parse_config(base_config)
    outline = cfg.building.outline.value
    zs = roof_heights(cfg, cfg.roofs[0], outline)
    assert [round(z, 6) for z in zs] == [6.0, 6.0, 5.0, 5.0, 5.0, 5.0]
    # 起点と終わりの間: y=5 は 5.5
    assert roof_heights(cfg, cfg.roofs[0], [(20, 5)]) == [pytest.approx(5.5)]


def test_ポール看板は正面の辺に沿って向く(base_config):
    base_config["signs"] = [
        {"name": "pole_sign", "position": [2, 2], "height": 8.0, "board": [2.0, 3.0]}
    ]
    parts = _parts(base_config)
    # 板の幅 2.0 は正面の辺（+x）に沿う。厚み 0.3。高さ 5〜8
    assert _bounds(parts["pole_sign"]) == (1, 1.85, 5, 3, 2.15, 8)
    pole = parts["pole_sign_pole"]
    assert pole.part == "pole_sign"
    assert _bounds(pole)[2::3] == (0, 5.1)


def test_敷地_道路_駐車の白線_周りの建物_地面(base_config):
    base_config["roads"] = [
        {"outline": [[-10, -12], [50, -12], [50, -3], [-10, -3]]},
        {"kind": "sidewalk", "outline": [[-10, -3], [50, -3], [50, 0], [-10, 0]], "step": 0.15},
    ]
    base_config["parking"] = {"rows": [{"origin": [0, 22], "count": 10, "width": 2.5, "depth": 5}]}
    base_config["surroundings"] = [
        {"name": "east_shop", "outline": [[45, 5], [55, 5], [55, 15], [45, 15]], "height": 8}
    ]
    parts = _parts(base_config)
    assert _bounds(parts["site"])[2::3] == (-0.05, 0.01)
    assert _bounds(parts["road_0"])[2::3] == (-0.05, 0)
    assert _bounds(parts["sidewalk_1"])[2::3] == (-0.05, 0.15)
    # 10区画 → 境の線は 11本
    assert len(parts["parking_lines"].mesh.vertices) == 11 * 8
    assert signed_volume(parts["east_shop"].mesh) == pytest.approx(800)
    assert parts["east_shop"].category == "surrounding"
    ground = parts["ground"]
    assert ground.category == "ground"
    assert len(ground.mesh.faces) == 1


def test_部品の名前は重ならず_地面のほかは閉じている(base_config):
    base_config["building"]["facades"] = [
        {"edge": 0, "along": [2, 10], "z": [0, 3], "kind": "glass", "panes": 4},
        {"edge": 1, "along": [2, 10], "z": [0, 3], "kind": "glass"},
    ]
    base_config["roofs"] = [{"name": "roof_main", "on": "body", "parapet_top": 7.0}]
    parts = build_parts(parse_config(base_config))
    names = [p.name.casefold() for p in parts]
    assert len(names) == len(set(names))
    for p in parts:
        if p.category != "ground":
            assert is_closed(p.mesh), p.name
            assert signed_volume(p.mesh) > 0, p.name
