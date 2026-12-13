"""Blender を動かすテスト。持ち主の PC で ``pytest -m blender`` で回す（CI では回さない）。

書き出した画像を測って確かめる（spec のテスト）:

- 見本の物件が書き出せる（下見の大きさ・素材は取り置きだけ）
- 空の画像の向き: 方位を変えて、空の画像の太陽が計算した太陽の方位に来るか。
  回す向きを逆にすると外れることも確かめる（テストが向きの取り違えを見分けられる）
- 遠くの地面の明るさの揺れ: 距離で質感を消すと揺れが小さい。消さないと揺れが大きい（直す前の状態）
"""

from __future__ import annotations

import json
import math
import random
from pathlib import Path

import pytest

from massing_render.assets.hdr import angle_to_u, write_hdr
from massing_render.geometry.orient import look_euler
from massing_render.render.runner import find_blender, run_blender
from massing_render.scene.assets import hdri_rotation

pytestmark = pytest.mark.blender

Image = pytest.importorskip("PIL.Image")

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


@pytest.fixture(scope="module")
def blender():
    try:
        b = find_blender()
    except Exception as e:  # 環境変数の指す先がないなど
        pytest.skip(f"Blender が使えません: {e}")
    if b is None:
        pytest.skip("Blender が見つかりません")
    return b


def _luma(img) -> list[list[float]]:
    """画像の輝度（0〜1）を行の並びで返す。"""
    rgb = img.convert("RGB")
    w, h = rgb.size
    px = rgb.load()
    return [
        [
            (0.2126 * px[x, y][0] + 0.7152 * px[x, y][1] + 0.0722 * px[x, y][2]) / 255
            for x in range(w)
        ]
        for y in range(h)
    ]


def _camera(name, location, direction, *, lens=35.0, size=(96, 96)):
    return {
        "name": name,
        "kind": "free",
        "type": "PERSP",
        "location": list(location),
        "rotation_euler": list(look_euler(direction)),
        "direction": list(direction),
        "lens_mm": lens,
        "sensor_width_mm": 36.0,
        "sensor_fit": "HORIZONTAL",
        "shift_x": 0.0,
        "shift_y": 0.0,
        "ortho_scale": None,
        "resolution": list(size),
        "clip_start": 0.1,
        "clip_end": 5000.0,
        "hidden_categories": [],
    }


def _scene(*, world, cameras, objects=(), materials=None, lights=(), fade=(150.0, 400.0)):
    return {
        "schema": "massing-render/scene",
        "version": 1,
        "name": "test",
        "look": "normal",
        "render": {"engine": "CYCLES", "width": cameras[0]["resolution"][0], "samples": 16},
        "world": world,
        "ground": {"fade_start": fade[0], "fade_end": fade[1]},
        "materials": materials or {},
        "objects": list(objects),
        "lights": list(lights),
        "cameras": cameras,
        "notes": [],
    }


def _render(blender, scene: dict, out: Path):
    out.mkdir(parents=True, exist_ok=True)
    path = out / "scene.json"
    path.write_text(json.dumps(scene), encoding="utf-8")
    return run_blender(blender, path, out, timeout=600)


# --- 見本 ---------------------------------------------------------------------------


@pytest.mark.parametrize("example", ["roadside_store", "white_office"])
def test_見本を書き出せる(blender, example, tmp_path, monkeypatch):
    from massing_render.cli import PREVIEW_WIDTH, main

    monkeypatch.setenv("MASSING_RENDER_BLENDER", str(blender))
    out = tmp_path / example
    code = main(
        [
            "render",
            str(EXAMPLES / example / "site.yaml"),
            "--preview",
            "--offline",
            "--out",
            str(out),
        ]
    )
    assert code == 0
    scene = json.loads((out / "scene.json").read_text(encoding="utf-8"))
    for cam in scene["cameras"]:
        img = Image.open(out / f"{cam['name']}.png")
        assert img.size == tuple(cam["resolution"])
        assert img.size[0] == PREVIEW_WIDTH
        rows = _luma(img)
        flat = [v for r in rows for v in r]
        mean = sum(flat) / len(flat)
        std = math.sqrt(sum((v - mean) ** 2 for v in flat) / len(flat))
        assert 0.05 < mean < 0.95, f"{cam['name']} が真っ黒か真っ白（平均 {mean:.2f}）"
        assert std > 0.03, f"{cam['name']} がのっぺり（ばらつき {std:.3f}）"
    assert (out / "scene.blend").is_file()


# --- 空の画像の向き ---------------------------------------------------------------------

#: 空の画像の太陽を置く横位置（わざと真ん中・4分の1を外す）
SPOT_U = 0.3


@pytest.fixture(scope="module")
def spot_sky(tmp_path_factory):
    """暗い空に、地平線の高さで明るい点が1つある空の画像（幅 256）。"""
    w, h = 256, 128
    sx = int(SPOT_U * w)
    sy = h // 2

    def px(x, y):
        if abs(x - sx) <= 2 and abs(y - sy) <= 2:
            return (40.0, 40.0, 40.0)
        return (0.03, 0.03, 0.03)

    p = tmp_path_factory.mktemp("sky") / "spot.hdr"
    write_hdr(p, w, h, px)
    return p, (sx + 0.5) / w


def _sky_scene(hdri: Path, spot_u: float, azimuth: float, rotation_sign: float):
    """方位 azimuth（真北 = +y から時計回り）に太陽がある昼。カメラはその方位を水平に見る。"""
    a = math.radians(azimuth)
    to_sun = (math.sin(a), math.cos(a), 0.0)
    rot = hdri_rotation(spot_u, to_sun) * rotation_sign
    world = {
        "mode": "day",
        "hdri": "sky",
        "hdri_file": str(hdri),
        "hdri_rotation_z": rot,
        "hdri_strength": 1.0,
        "hdri_clamp": 1e6,
        "strength": 1.0,
        "zenith": [0.1, 0.1, 0.1],
        "horizon": [0.1, 0.1, 0.1],
        "ambient": {"color": [1, 1, 1], "strength": 0.1},
    }
    cam = _camera("look", (0, 0, 0), to_sun, lens=18.0)
    return _scene(world=world, cameras=[cam])


def _spot_offset(img) -> float | None:
    """明るい点（いちばん明るい値の 8 割より明るい画素）の重心の、画面の真ん中からの距離 [画素]。

    明るい点が写っていなければ None。
    """
    rows = _luma(img)
    h, w = len(rows), len(rows[0])
    top = max(v for r in rows for v in r)
    if top < 0.9:  # 空の画像の太陽は表示変換で白になる。白がなければ写っていない
        return None
    pts = [(x, y) for y in range(h) for x in range(w) if rows[y][x] > 0.8 * top]
    cx = sum(x + 0.5 for x, _ in pts) / len(pts)
    cy = sum(y + 0.5 for _, y in pts) / len(pts)
    return math.hypot(cx - w / 2, cy - h / 2)


@pytest.mark.parametrize("azimuth", [30.0, 135.0, 250.0])
def test_空の画像の太陽が計算した太陽の方位に来る(blender, spot_sky, azimuth, tmp_path):
    hdri, u = spot_sky
    _render(blender, _sky_scene(hdri, u, azimuth, +1.0), tmp_path)
    off = _spot_offset(Image.open(tmp_path / "look.png"))
    # 96 画素で 90°。1 画素 ≒ 1°
    assert off is not None and off < 3.0, f"方位 {azimuth}° で太陽が真ん中にない（{off}）"


def test_回す向きを逆にすると外れる(blender, spot_sky, tmp_path):
    # 直す前の状態（回す向きの取り違え）を、このテストが見分けられることを確かめる
    hdri, u = spot_sky
    azimuth = 135.0
    _render(blender, _sky_scene(hdri, u, azimuth, -1.0), tmp_path)
    off = _spot_offset(Image.open(tmp_path / "look.png"))
    assert off is None or off > 15.0, f"逆に回しても太陽が真ん中にある（{off}）"


def test_横位置と角度の決まりを往復できる():
    for phi in (-3.0, -1.0, 0.0, 1.0, 3.0):
        u = angle_to_u(phi)
        assert math.isclose(-(u - 0.5) * 2 * math.pi, phi, abs_tol=1e-9)


# --- 遠くの地面の明るさの揺れ ----------------------------------------------------------


@pytest.fixture(scope="module")
def noise_texture(tmp_path_factory):
    """繰り返しのある質感（256×256、1枚に縦横1周期のむら + 細かいむら）。

    素材の画像は敷き詰めて使うので、遠くで繰り返しの間隔が画素の大きさに近づくと、
    つぶれて縞（水面の波のような模様）になる。細かいむらだけの画像では画素の中で平均されて出ない。
    """
    rnd = random.Random(7)
    n = 256
    data = []
    for y in range(n):
        for x in range(n):
            v = 0.5 + 0.45 * math.sin(2 * math.pi * x / n) * math.sin(2 * math.pi * y / n)
            v += rnd.uniform(-0.1, 0.1)
            c = max(0, min(255, round(v * 255)))
            data.append((c, c, c))
    img = Image.new("RGB", (n, n))
    img.putdata(data)
    p = tmp_path_factory.mktemp("tex") / "waves.png"
    img.save(p)
    return p


#: 質感の1枚の大きさ [m]（草地の素材と同じくらい）。繰り返しの間隔が画素の大きさに近づくのは
#: sqrt(TILE_M·CAM_HEIGHT / 1画素の角度) ≒ 400〜550 m で、そこから先でつぶれて縞になる
TILE_M = 15.0
#: カメラの高さ [m]・レンズ [mm]・画像の大きさ [画素]
CAM_HEIGHT = 20.0
LENS = 50.0
SIZE = 320


def _ground_scene(texture: Path, fade: tuple[float, float]):
    half = 1000.0
    ground = {
        "name": "ground",
        "part": "ground",
        "category": "ground",
        "role": "ground",
        "material": "ground",
        "bevel": 0.0,
        "emission": None,
        "emission_gradient": None,
        "vertices": [[-half, -half, 0], [half, -half, 0], [half, half, 0], [-half, half, 0]],
        "faces": [[0, 1, 2, 3]],
    }
    material = {
        "color": [0.25, 0.27, 0.2],
        "kind": "opaque",
        "roughness": 0.95,
        "metallic": 0.0,
        "texture": "grass",
        "texture_strength": 1.0,
        "bump": 0.3,
        "texture_files": {"color": str(texture), "height": str(texture), "size_m": TILE_M},
    }
    sun = {
        "name": "sun",
        "type": "SUN",
        "direction": [0, 0, -1],
        "rotation_euler": [0.0, 0.0, 0.0],
        "strength": 4.0,
        "angle_deg": 0.53,
        "color": [1, 1, 1],
    }
    world = {
        "mode": "day",
        "hdri": None,
        "strength": 1.0,
        "zenith": [0.3, 0.4, 0.6],
        "horizon": [0.7, 0.75, 0.8],
        "ambient": {"color": [0.6, 0.7, 0.85], "strength": 0.45},
    }
    cam = _camera("far", (0, -900, CAM_HEIGHT), (0, 1, 0), lens=LENS, size=(SIZE, SIZE))
    return _scene(
        world=world,
        cameras=[cam],
        objects=[ground],
        materials={"ground": material},
        lights=[sun],
        fade=fade,
    )


#: 測る帯: 質感を消し終わる 400 m から、1500 m まで（地面の端は 1900 m 先）
BAND = (400.0, 1500.0)


def _far_band_variation(img) -> float:
    """遠くの地面の帯の、明るさのばらつき（標準偏差 / 平均）。"""
    rows = _luma(img)
    h = len(rows)
    deg_per_px = math.degrees(2 * math.atan(18 / LENS)) / h

    def row(d):
        return h / 2 + math.degrees(math.atan(CAM_HEIGHT / d)) / deg_per_px

    band = [
        v
        for y in range(math.ceil(row(BAND[1])) + 1, math.floor(row(BAND[0])))
        for v in rows[y][20:-20]
    ]
    mean = sum(band) / len(band)
    return math.sqrt(sum((v - mean) ** 2 for v in band) / len(band)) / mean


def test_遠くの地面は質感を消して揺れない(blender, noise_texture, tmp_path):
    _render(blender, _ground_scene(noise_texture, (150.0, 400.0)), tmp_path / "fade")
    _render(blender, _ground_scene(noise_texture, (1e6, 2e6)), tmp_path / "nofade")
    fade = _far_band_variation(Image.open(tmp_path / "fade" / "far.png"))
    nofade = _far_band_variation(Image.open(tmp_path / "nofade" / "far.png"))
    print(f"遠くの地面の揺れ: 消す {fade:.4f}・消さない {nofade:.4f}")
    # 直す前（消さない）では縞が出て揺れが大きいことを確かめてから、消したときの小ささを確かめる。
    # 持ち主の PC（Blender 5.3.1、OPTIX）で測った値は 消さない 約 0.015・消す 約 0.003
    assert nofade > 0.008
    assert fade < 0.005
    assert fade * 3 < nofade


# --- 名前つきパースの色の戻り ----------------------------------------------------------

#: 色分けの番号を試す箱: (番号, x の範囲)。段の真ん中の色・白・暗い色を混ぜる
ID_BOXES = [(1, (-9, -5)), (43, (-4, 0)), (130, (1, 5)), (215, (6, 10))]


def _ids_scene(id_pass: dict):
    from massing_render.geometry.mesh import box
    from massing_render.render.ids import id_raw

    objects = []
    for i, (x0, x1) in ID_BOXES:
        m = box(x0, -1, 0, x1, 1, 4)
        objects.append(
            {
                "name": f"box{i}",
                "part": f"box{i}",
                "category": "building",
                "role": "wall",
                "material": "wall",
                "bevel": 0.01,
                "emission": None,
                "emission_gradient": None,
                "vertices": [list(v) for v in m.vertices],
                "faces": [list(f) for f in m.faces],
                "id": i,
                "id_color": list(id_raw(i)),
            }
        )
    wall = {
        "color": [0.6, 0.6, 0.6],
        "kind": "opaque",
        "roughness": 0.8,
        "metallic": 0.0,
        "texture": None,
        "texture_strength": 0.0,
        "bump": 0.0,
        "texture_files": None,
    }
    world = {
        "mode": "day",
        "hdri": None,
        "strength": 1.0,
        "zenith": [0.3, 0.4, 0.6],
        "horizon": [0.7, 0.75, 0.8],
        "ambient": {"color": [1, 1, 1], "strength": 0.5},
    }
    cam = _camera("ids", (0.5, -30, 2), (0, 1, 0), lens=50.0, size=(200, 120))
    scene = _scene(world=world, cameras=[cam], objects=objects, materials={"wall": wall})
    scene["ids"] = {
        "levels": 6,
        "parts": [o["part"] for o in objects],
        "categories": ["building"] * len(objects),
        "pass": id_pass,
    }
    return scene


def _decode_boxes(path):
    """(箱の真ん中の番号, 戻らない画素の割合, 段からずれた色の割合)。"""
    from massing_render.render.ids import STEP
    from massing_render.render.named import decode_ids, invalid_ratio

    with Image.open(path) as img:
        rgb = img.convert("RGB")
    idx = decode_ids(rgb)
    w, h = idx.size
    # 箱の真ん中（高さ 2 m）は、カメラ（x=0.5、高さ 2 m、30 m 手前）から見て画面の高さの真ん中
    got = {}
    for i, (x0, x1) in ID_BOXES:
        xm = (x0 + x1) / 2 - 0.5
        u = w / 2 + xm / 29 * LENS / 36 * w
        got[i] = idx.getpixel((round(u), h // 2))
    raw = rgb.tobytes()
    off = sum(1 for c in raw if c % STEP) / len(raw)
    return got, invalid_ratio(idx), off


def test_色分けの色が番号に戻る(blender, tmp_path):
    from massing_render.render.ids import ID_PASS

    r = _render(blender, _ids_scene(dict(ID_PASS)), tmp_path)
    assert [p.name for p in r.ids_images] == ["ids_ids.png"]
    got, bad, off = _decode_boxes(tmp_path / "ids_ids.png")
    assert got == {i: i for i, _ in ID_BOXES}
    # 縁も含めて、全部の画素の色がちょうど段に乗る（ずれを許す幅に頼っていない）
    assert bad == 0
    assert off == 0


@pytest.mark.parametrize(
    ("broken", "decodable"),
    [
        ({"view_transform": "AgX"}, False),  # 表示変換あり: 色が別の段に移る
        ({"filter_width": 1.5, "samples": 16}, False),  # 縁のにじみ: 境に段のあいだの色
        # ディザ: 1 ずれるだけで、ずれを許す幅（12）の内に収まる。それでも段からずれることは測れる
        ({"dither": 1.0}, True),
    ],
)
def test_色分けの設定が欠けると段からずれる(blender, tmp_path, broken, decodable):
    # 直す前の状態（spec の落とし穴のどれかが欠けた設定）を、このテストが見分けられることを確かめる。
    # 持ち主の PC（5.3.1）で測った戻らない画素: AgX 19%・にじみ 1.4%・ディザ 0%
    from massing_render.render.ids import ID_PASS

    _render(blender, _ids_scene({**ID_PASS, **broken}), tmp_path)
    got, bad, off = _decode_boxes(tmp_path / "ids_ids.png")
    assert off > 0
    if decodable:
        assert bad == 0
    else:
        assert got != {i: i for i, _ in ID_BOXES} or bad > 0.005
