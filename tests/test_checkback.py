"""checkback（指摘の読み取り）のテスト。spec「checkback」の各項目を、事故を再現する形で1つずつ確かめる。

名前つきパースと色分けの絵は、色の帯と窓の格子で手作りする（Blender なし）。書き込みは OpenCV で赤い線を描き、
余白・縮小・JPEG・回転で、返ってくる画像の崩れ方をまねる。
"""

import json

import cv2
import numpy as np
import pytest

from massing_render.checkback import (
    MARKER,
    TABLE,
    CheckbackError,
    checkback,
    default_out,
)
from massing_render.imaging import read_rgb, write_rgb
from massing_render.render.ids import IdTable, id_rgb
from massing_render.render.named import decode_ids, named_image
from massing_render.render.outputs import Manifest, write_manifest

W, H = 640, 400
RED = (220, 30, 30)
PARTS = ["store", "office", "store_glass", "office_glass", "pole_sign"]
CATEGORIES = ["building", "building", "facade", "facade", "sign"]
TABLE_IDS = IdTable(PARTS, [], dict(zip(PARTS, CATEGORIES, strict=True)))

# 目の高さ（eye）: 左に店舗、中ほどにポール看板、右に事務所。座標は (x0, y0, x1, y1)、x1・y1 は含まない
STORE = (80, 120, 300, 300)
STORE_GLASS = (120, 200, 260, 290)
SIGN = (400, 70, 470, 130)


def _view(camera):
    """手作りの1つのカメラの絵。(本番の絵, 色分けの絵)。"""
    rng = np.random.default_rng(1 if camera == "eye" else 2)
    img = np.zeros((H, W, 3), np.uint8)
    img[:240] = np.linspace([150, 175, 205], [205, 212, 220], 240).astype(np.uint8)[:, None, :]
    ground = rng.normal(108, 10, (H - 240, W, 1)).clip(0, 255).astype(np.uint8)
    img[240:] = np.concatenate([ground, ground, ground - 4], axis=2)
    ids = np.zeros((H, W, 3), np.uint8)

    def box(part, b, color):
        x0, y0, x1, y1 = b
        img[y0:y1, x0:x1] = color
        ids[y0:y1, x0:x1] = id_rgb(PARTS.index(part) + 1)

    def office(b):
        box("office", b, (170, 170, 175))
        x0, y0, x1, y1 = b
        for y in range(y0 + 10, y1 - 20, 24):
            for x in range(x0 + 8, x1 - 16, 20):
                box("office_glass", (x, y, x + 12, y + 14), (70, 82, 95))

    def store(b, glass):
        box("store", b, (205, 190, 160))
        img[b[1] : glass[1] : 12, b[0] : b[2]] = (170, 155, 130)  # 横張りの目地
        box("store_glass", glass, (80, 95, 110))

    if camera == "eye":
        store(STORE, STORE_GLASS)
        box("pole_sign", SIGN, (40, 140, 70))
        box("pole_sign", (431, 130, 439, 300), (120, 120, 120))
        office((500, 90, 620, 300))
    else:
        office((60, 60, 300, 300))
        store((380, 140, 560, 300), (410, 210, 530, 290))
    return img, ids


@pytest.fixture
def render(tmp_path):
    """カメラ2つ（eye・side）の書き出しフォルダ。"""
    d = tmp_path / "render"
    d.mkdir()
    for cam in ("eye", "side"):
        img, ids = _view(cam)
        write_rgb(d / f"{cam}.png", img)
        write_rgb(d / f"{cam}_ids.png", ids)
        write_rgb(d / f"{cam}_named.png", named_image(img, decode_ids(ids), TABLE_IDS))
    write_manifest(d, Manifest(["eye", "side"], PARTS, ["eye", "side"]))
    return d


def _named(render, cam="eye"):
    return read_rgb(render / f"{cam}_named.png").copy()


def _save(tmp_path, img, name="returned.jpg", quality=95):
    """返ってきた書き込みの画像を、資料フォルダ（mail）に置く。"""
    folder = tmp_path / "mail"
    folder.mkdir(exist_ok=True)
    p = folder / name
    if p.suffix == ".jpg":
        ok, buf = cv2.imencode(
            ".jpg", cv2.cvtColor(img, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, quality]
        )
        p.write_bytes(buf.tobytes())
    else:
        write_rgb(p, img)
    return p


def _margin(img, pad=40):
    return cv2.copyMakeBorder(img, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=(255, 255, 255))


def _shrink(img, f):
    return cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)


def _center(note):
    x0, y0, x1, y1 = note.box
    return (x0 + x1) / 2, (y0 + y1) / 2


# --- 下の部品 ------------------------------------------------------------------------


def test_丸で囲んだ書き込みは囲んだ中の部品だけを出す(render, tmp_path):
    # 線は店舗の壁と地面にかかるが、囲んだ中はほぼ店舗のガラス
    img = _named(render)
    cv2.ellipse(img, (190, 245), (72, 50), 0, 0, 360, RED, 3)
    r = checkback(render, _save(tmp_path, img))
    assert len(r.notes) == 1
    assert r.notes[0].kind == "囲み"
    assert r.notes[0].parts == ["store_glass"]


def test_小さな部品を囲めば_中にかかる大きな部品より囲まれた部品を出す(render, tmp_path):
    # 看板（400〜470）をまるごと囲み、囲みの右の端が事務所（x=500〜）に少しかかる。
    # 中の画素の数では事務所も 5% を超えるが、囲まれているのは看板
    img = _named(render)
    cv2.ellipse(img, (450, 100), (75, 50), 0, 0, 360, RED, 3)
    r = checkback(render, _save(tmp_path, img))
    assert r.notes[0].parts == ["pole_sign"]


def test_丸の中に部品がなければ線の下の部品を出す(render, tmp_path):
    # 店舗の上の空を囲み、線の下側だけが店舗の上端（y=120）にかかる
    img = _named(render)
    cv2.ellipse(img, (190, 93), (32, 27), 0, 0, 360, RED, 3)
    r = checkback(render, _save(tmp_path, img))
    assert r.notes[0].kind == "囲み"
    assert r.notes[0].parts == ["store"]


def test_何もない所に書いて矢印で指したものはなし_近いのは(render, tmp_path):
    # 店舗の上端（y=120）の 12 画素上で止まる矢印
    img = _named(render)
    cv2.arrowedLine(img, (250, 48), (190, 108), RED, 3, tipLength=0.25)
    r = checkback(render, _save(tmp_path, img))
    n = r.notes[0]
    assert n.kind == "線"
    assert n.parts == []
    assert n.nearest == "store"
    assert n.parts_text() == "なし（近いのは store）"


# --- 書き込みの取り出し --------------------------------------------------------------------


def test_明るさだけの差_縮めて戻したぼやけは拾わない(render, tmp_path):
    img = cv2.resize(_shrink(_named(render), 0.5), (W, H), interpolation=cv2.INTER_LINEAR)
    r = checkback(render, _save(tmp_path, img, quality=85))
    assert r.notes == []
    assert any("1か所も取れません" in m for m in r.messages)


def test_JPEGで濁った赤ペンの細い線を拾う(render, tmp_path):
    img = _named(render)
    cv2.line(img, (100, 280), (220, 330), RED, 2)
    r = checkback(render, _save(tmp_path, _shrink(_margin(img), 0.8), quality=55))
    assert len(r.notes) == 1


def test_細い文字の線が途切れて書き込みが割れない_ごみは消す(render, tmp_path):
    img = _named(render)
    cv2.putText(img, "2F OK?", (60, 350), cv2.FONT_HERSHEY_SIMPLEX, 0.9, RED, 1, cv2.LINE_AA)
    for x, y in ((520, 30), (350, 200), (300, 20)):  # ばらばらの小さな赤い点
        img[y : y + 2, x : x + 2] = RED
    r = checkback(render, _save(tmp_path, img, quality=80))
    assert len(r.notes) == 1  # 文字が1つの書き込みのまま、点は消える
    x, y = _center(r.notes[0])
    assert 60 < x < 200 and 320 < y < 360


def test_BUG003回帰_線の途中が薄くなっても書き込みが割れない(render, tmp_path):
    # 名前つきパースの縁取りに重なった文字が、JPEG で薄くなって途中で切れ、1つの書き込みが2つに割れた。
    # 濃い線の間を、色の差が 18（しきい値 25 より下）の薄い線でつなぐ。濃い線どうしは、まとめる距離（16）より離れる
    img = _named(render)
    cv2.line(img, (60, 340), (100, 340), RED, 3)
    cv2.line(img, (101, 340), (139, 340), (140, 100, 98), 3)
    cv2.line(img, (140, 340), (180, 340), RED, 3)
    r = checkback(render, _save(tmp_path, img))
    assert len(r.notes) == 1
    assert r.notes[0].box[0] <= 61 and r.notes[0].box[2] >= 179


def test_薄い色だけの差は拾わない(render, tmp_path):
    # 濃い線につながらない薄い差は書き込みにしない（ぼやけ・にじみと同じ扱い）
    img = _named(render)
    cv2.line(img, (60, 340), (180, 340), (140, 100, 98), 3)
    r = checkback(render, _save(tmp_path, img))
    assert r.notes == []


def test_暗い面に黒のペンは取れず注意する(render, tmp_path):
    x0, y0, x1, y1 = STORE_GLASS
    img = _named(render)
    cv2.line(img, (x0 + 20, y0 + 20), (x0 + 60, y0 + 50), (20, 20, 20), 2)
    r = checkback(render, _save(tmp_path, img))
    assert r.notes == []
    assert any("色のついたペン" in m for m in r.messages)


def test_端の書き込みも黙って消さない(render, tmp_path):
    img = _named(render)
    cv2.line(img, (W - 1, 330), (W - 40, 370), RED, 3)  # 右の端にかかる
    r = checkback(render, _save(tmp_path, _shrink(_margin(img), 0.7), quality=80))
    assert len(r.notes) == 1
    assert r.notes[0].box[2] >= W - 4


# --- 位置合わせ ---------------------------------------------------------------------------


def test_縦横比が同じなら白い余白を切り落として伸ばす(render, tmp_path):
    img = _named(render)
    cv2.circle(img, (340, 330), 15, RED, 3)
    r = checkback(render, _save(tmp_path, _shrink(_margin(img, 60), 0.6), quality=80))
    assert r.method == "伸ばし"
    assert len(r.notes) == 1
    assert _center(r.notes[0]) == pytest.approx((340, 330), abs=4)


def test_画面の写しのように回っていれば特徴点で合わせる(render, tmp_path):
    img = _named(render)
    cv2.circle(img, (340, 330), 15, RED, 3)
    m = cv2.getRotationMatrix2D((W / 2, H / 2), 4, 0.85)
    shot = cv2.warpAffine(img, m, (W, H), borderValue=(40, 40, 40))  # 画面の写し（周りが暗い）
    r = checkback(render, _save(tmp_path, shot, quality=85))
    assert r.method == "特徴点"
    assert len(r.notes) == 1
    assert _center(r.notes[0]) == pytest.approx((340, 330), abs=5)


def test_特徴点の合わせは回転と等倍の拡大縮小と平行移動だけ(render, tmp_path):
    # 射影変換は特徴点の少ない白模型で傾くので使わない
    m = cv2.getRotationMatrix2D((W / 2, H / 2), 3, 0.9)
    r = checkback(render, _save(tmp_path, cv2.warpAffine(_named(render), m, (W, H))))
    assert r.method == "特徴点"
    a = r.matrix[:, :2]
    assert a[0, 0] == pytest.approx(a[1, 1], abs=1e-9)
    assert a[0, 1] == pytest.approx(-a[1, 0], abs=1e-9)


# --- どのカメラの絵か -----------------------------------------------------------------------


def test_どのカメラの絵かを自動で決める(render, tmp_path):
    img = _named(render, "side")
    cv2.circle(img, (340, 330), 15, RED, 3)
    r = checkback(render, _save(tmp_path, img, quality=85))
    assert r.camera == "side"


def test_決められなければ原因の候補とカメラ名を出して止める(render, tmp_path):
    other = np.random.default_rng(9).integers(0, 255, (H, W, 3), dtype=np.uint8)
    with pytest.raises(CheckbackError) as e:
        checkback(render, _save(tmp_path, other))
    msg = str(e.value)
    assert "eye" in msg and "side" in msg
    assert "別の版" in msg and "切れた" in msg and "大きな" in msg


def test_カメラを指定しても_ほかのカメラがはっきり合うなら止める(render, tmp_path):
    with pytest.raises(CheckbackError, match="side"):
        checkback(render, _save(tmp_path, _named(render, "side")), camera="eye")


def test_カメラを指定すればそのカメラで読む_大文字小文字はそろえる(render, tmp_path):
    img = _named(render, "eye")
    cv2.circle(img, (340, 330), 15, RED, 3)
    r = checkback(render, _save(tmp_path, img), camera="EYE")
    assert r.camera == "eye"


# --- 合わない絵 --------------------------------------------------------------------------------


def test_書き込みが絵の大きな割合を占めると合わないと出す(render, tmp_path):
    img = _named(render)
    img[60:340, 80:560] = RED  # 大きな塗り
    with pytest.raises(CheckbackError, match="大きな"):
        checkback(render, _save(tmp_path, img), camera="eye")


def test_別の版の絵は合わないと出す(render, tmp_path):
    img = _named(render)
    img[:, 300:] = _named(render, "side")[:, 300:]  # 右半分が書き出し直した後の絵
    with pytest.raises(CheckbackError, match="別の版"):
        checkback(render, _save(tmp_path, img), camera="eye")


def test_切れた絵は合わないと出す(render, tmp_path):
    img = _named(render)[:, : W // 3].copy()
    with pytest.raises(CheckbackError, match="切れた"):
        checkback(render, _save(tmp_path, img), camera="eye")


def test_PDFは段階4まで読まないと出す(render, tmp_path):
    p = tmp_path / "mail.pdf"
    p.write_bytes(b"%PDF-1.4")
    with pytest.raises(CheckbackError, match="PDF"):
        checkback(render, p)


# --- 色分けがない版 ----------------------------------------------------------------------------


def test_色分けがない版では下の部品を引けないと注意し表にも書く(render, tmp_path):
    (render / "eye_ids.png").unlink()
    img = _named(render)
    cv2.circle(img, (340, 330), 15, RED, 3)
    r = checkback(render, _save(tmp_path, img))
    assert r.notes[0].parts is None
    assert any("色分け" in m for m in r.messages)
    assert "引けない（色分けがない）" in (r.out / TABLE).read_text(encoding="utf-8")


# --- 出すもの ------------------------------------------------------------------------------------


def _two_notes(render):
    img = _named(render)
    cv2.circle(img, (340, 330), 15, RED, 3)
    cv2.line(img, (100, 40), (160, 60), RED, 3)
    return img


def test_切り抜きと番号つきの絵と表を書く(render, tmp_path):
    src = _save(tmp_path, _two_notes(render))
    r = checkback(render, src)
    assert r.out == default_out(render, src) == render / "checkback_returned"
    assert [n.no for n in r.notes] == [1, 2]
    assert _center(r.notes[0])[1] < _center(r.notes[1])[1]  # 上から番号を振る
    for n in r.notes:
        assert (r.out / n.crop).is_file()
    assert (r.out / "numbered.png").is_file()
    table = (r.out / TABLE).read_text(encoding="utf-8")
    assert "| 番号 | 下の部品 | 位置 | 指摘 | どうする |" in table
    # 指摘の文面は人が切り抜きを見て書くので空けておく
    row = next(line for line in table.splitlines() if line.startswith("| [1]"))
    assert row.endswith("|  |  |")


def test_人が書き込んだ表を上書きしない(render, tmp_path):
    src = _save(tmp_path, _two_notes(render))
    table = checkback(render, src).out / TABLE
    edited = table.read_text(encoding="utf-8").replace("|  |  |", "| 色が違う | 赤にする |", 1)
    table.write_text(edited, encoding="utf-8")
    with pytest.raises(CheckbackError, match="書き込んだ"):
        checkback(render, src)
    assert "色が違う" in table.read_text(encoding="utf-8")


def test_読み直すと前の切り抜きを残さない(render, tmp_path):
    r = checkback(render, _save(tmp_path, _two_notes(render)))
    img = _named(render)
    cv2.circle(img, (340, 330), 15, RED, 3)
    r2 = checkback(render, _save(tmp_path, img))
    assert len(r2.notes) == 1
    assert not (r.out / r.notes[1].crop).exists()
    assert json.loads((r2.out / MARKER).read_text(encoding="utf-8"))["files"]


def test_出力先が書き込みの画像の所なら止める(render, tmp_path):
    p = _save(tmp_path, _named(render))
    with pytest.raises(CheckbackError, match="元の絵"):
        checkback(render, p, out=p.parent / "cb")


def test_出力先が書き出しフォルダ自身なら止める(render, tmp_path):
    with pytest.raises(CheckbackError, match="書き出しフォルダ"):
        checkback(render, _save(tmp_path, _two_notes(render)), out=render)


# --- コマンド -----------------------------------------------------------------------------


def test_コマンド_表と注意を出す(render, tmp_path, capsys):
    from massing_render.cli import main

    src = _save(tmp_path, _two_notes(render))
    assert main(["checkback", str(render), str(src)]) == 0
    out = capsys.readouterr().out
    assert "書き込み 2 か所" in out and TABLE in out


def test_コマンド_書き込みがなければ1_合わなければ2(render, tmp_path, capsys):
    from massing_render.cli import main

    assert main(["checkback", str(render), str(_save(tmp_path, _named(render)))]) == 1
    assert "1か所も取れません" in capsys.readouterr().out
    noise = np.random.default_rng(9).integers(0, 255, (H, W, 3), dtype=np.uint8)
    assert main(["checkback", str(render), str(_save(tmp_path, noise, "noise.png"))]) == 2
    assert "別の版" in capsys.readouterr().err


def test_BUG009回帰_空の画像は分かりやすいメッセージで止める(render, tmp_path, capsys):
    # 空のファイル（途中で止まった書き出しの残り）で、OpenCV の例外がそのまま出て落ちた
    from massing_render.cli import main
    from massing_render.imaging import read_rgb

    empty = tmp_path / "empty.png"
    empty.write_bytes(b"")
    with pytest.raises(ValueError, match="画像として読めません"):
        read_rgb(empty)
    (render / "side.png").write_bytes(b"")  # 書き出しフォルダの絵が空
    src = _save(tmp_path, _two_notes(render))
    assert main(["checkback", str(render), str(src)]) == 2
    err = capsys.readouterr().err
    assert "画像として読めません" in err and "side.png" in err


def test_コマンド_カメラと出力先を指定できる(render, tmp_path):
    from massing_render.cli import main

    out = tmp_path / "cb"
    src = _save(tmp_path, _two_notes(render))
    assert main(["checkback", str(render), str(src), "--camera", "eye", "--out", str(out)]) == 0
    assert (out / TABLE).is_file()
