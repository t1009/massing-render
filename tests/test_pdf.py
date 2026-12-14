"""pdf（図面から寸法を読む）のテスト。spec「pdf」の各項目と落とし穴を、架空の図面を reportlab で作って確かめる。

座標は紙の mm（表示の向きで、左下が原点、y が上）。正解は描いた座標から手で決める。
"""

import json
import re

import numpy as np
import pytest

from massing_render.imaging import read_rgb
from massing_render.pdf.read import PdfReadError, default_out, read_pdf


def _h(r, y):
    """y [mm] の横の線。"""
    found = [ln for ln in r.lines if ln.orient == "h" and ln.pos == pytest.approx(y, abs=0.05)]
    assert found, f"y={y} の横の線がない: {r.lines}"
    return found[0]


def _v(r, x):
    found = [ln for ln in r.lines if ln.orient == "v" and ln.pos == pytest.approx(x, abs=0.05)]
    assert found, f"x={x} の縦の線がない: {r.lines}"
    return found[0]


def _word(r, text):
    return next(w for w in r.words if w.text == text)


# --- 線と文字 ------------------------------------------------------------------------------


def test_線の座標から位置と長さを出し_縮尺でメートルに直す(make_pdf, tmp_path):
    def draw(c):
        c.line(50, 100, 120, 100)  # 横 70 mm
        c.line(150, 20, 150, 65)  # 縦 45 mm
        c.drawString(200, 10, "南立面図 S=1/100")

    r = read_pdf(make_pdf(draw), out=tmp_path / "out")
    assert r.scale == 100
    h = _h(r, 100)
    assert (h.start, h.end) == (pytest.approx(50, abs=0.05), pytest.approx(120, abs=0.05))
    # 1/100: 紙の 1 mm = 0.1 m。手で計算: 70 mm → 7.0 m、y 100 mm → 10.0 m
    assert h.length_m(r.scale) == pytest.approx(7.0, abs=0.005)
    assert h.pos_m(r.scale) == pytest.approx(10.0, abs=0.005)
    v = _v(r, 150)
    assert v.length_m(r.scale) == pytest.approx(4.5, abs=0.005)


def test_寸法の文字と位置と数(make_pdf, tmp_path):
    def draw(c):
        c.drawString(100, 40, "28,000")
        c.drawString(100, 60, "GL+19,500")
        c.drawString(100, 80, "S=1/200")

    r = read_pdf(make_pdf(draw), out=tmp_path / "out")
    w = _word(r, "28,000")
    assert w.number == 28000
    assert w.x0 == pytest.approx(100, abs=0.1)
    assert w.y == pytest.approx(41, abs=1.0)  # 文字の高さ 3 mm の真ん中あたり
    assert _word(r, "GL+19,500").number == 19500


#: 高さの記号の文字と、手で決めた数（GL・FL より下はマイナス、階の名前の数は数にしない）
LEVEL_TEXTS = [
    ("GL-1,500", -1500),
    ("GL\u22121,500", -1500),  # 数学のマイナス（−）
    ("GL\uff0d800", -800),  # 全角のハイフン（－）
    ("\u25bd-500", -500),  # ▽-500
    ("2FL+3,500", 3500),  # 2 は階の名前
    ("1FL", None),
    ("3F", None),
    ("GL\u00b10", 0),  # GL±0
    ("12,3456", None),  # 桁区切りが3桁ずつでない。読み違えないよう拾わない
    ("2,500mm", 2500),
    ("1,080.00\u33a1", 1080),  # 1,080.00㎡
]


def test_BUG010回帰_高さの記号の符号と階の名前を読み違えない(make_pdf, tmp_path):
    # 数の列が符号を落とし（GL-1,500 → 1500）、階の名前の数を拾った（2FL+3,500 → 2）
    def draw(c):
        for i, (text, _) in enumerate(LEVEL_TEXTS):
            c.drawString(20, 190 - 12 * i, text)

    r = read_pdf(make_pdf(draw), out=tmp_path)
    # 上から描いた順に並ぶ。フォントによっては全角のハイフンが「−」で読み出されるので、文字でなく順で比べる
    words = sorted(r.words, key=lambda w: -w.y)
    assert len(words) == len(LEVEL_TEXTS), [w.text for w in words]
    for w, (text, want) in zip(words, LEVEL_TEXTS, strict=True):
        assert w.number == want, f"{text}（読んだ文字 {w.text}）: {w.number}（正しくは {want}）"


def test_範囲を指定すれば中の線と文字だけを出す(make_pdf, tmp_path):
    def draw(c):
        c.line(10, 50, 60, 50)
        c.line(200, 50, 280, 50)
        c.drawString(20, 30, "inside")
        c.drawString(220, 30, "outside")

    r = read_pdf(make_pdf(draw), box=(0, 0, 100, 100), out=tmp_path / "out")
    assert [ln.pos for ln in r.lines] == [pytest.approx(50, abs=0.05)]
    assert [w.text for w in r.words] == ["inside"]


def test_範囲にかかる線は範囲の中の分を出す(make_pdf, tmp_path):
    r = read_pdf(make_pdf(lambda c: c.line(50, 50, 250, 50)), box=(100, 0, 200, 100), out=tmp_path)
    h = _h(r, 50)
    assert (h.start, h.end) == (pytest.approx(100), pytest.approx(200))


# --- 回ったページ ------------------------------------------------------------------------------


def _upright_on_rotated_page(c):
    """/Rotate 90 のページに、表示で正しい向きになるよう回して描く（CAD の書き出しでよくある形）。

    表示は 300 x 200（横長）、紙（MediaBox）は 200 x 300（縦長）。reportlab の pagesize は表示の大きさで、
    回転があると MediaBox を入れ替えて書く。表示の (X, Y) は紙の (200 - Y, X)。
    """
    c.line(200 - 100, 50, 200 - 100, 120)  # 表示で y=100 の横の線、x 50〜120
    c.saveState()
    c.translate(200 - 20, 20)
    c.rotate(90)
    c.drawString(0, 0, "S=1/100")
    c.restoreState()


def test_回ったページは表示の向きで読む(make_pdf, tmp_path):
    r = read_pdf(make_pdf(_upright_on_rotated_page, size=(300, 200), rotation=90), out=tmp_path)
    assert r.size == (pytest.approx(300), pytest.approx(200))
    h = _h(r, 100)
    assert (h.start, h.end) == (pytest.approx(50, abs=0.05), pytest.approx(120, abs=0.05))
    assert r.scale == 100
    assert r.turned == 0


def test_回ったページの拡大画像と線の位置が合う(make_pdf, tmp_path):
    r = read_pdf(make_pdf(_upright_on_rotated_page, size=(300, 200), rotation=90), out=tmp_path)
    img = read_rgb(r.zoom)
    for x in (55, 85, 115):
        px, py = r.to_pixel(x, 100)
        assert img[py - 2 : py + 3, px].min() < 100, f"x={x} mm の線が拡大画像の {px},{py} にない"


def test_BUG004回帰_回ったページで範囲を指定した拡大画像が線と合う(make_pdf, tmp_path):
    # 回ったページの範囲の拡大画像が、違う所を違う向きで写した（pypdfium2 の描く向きの思い込み）
    path = make_pdf(_upright_on_rotated_page, size=(300, 200), rotation=90)
    r = read_pdf(path, box=(40, 80, 140, 120), out=tmp_path)
    img = read_rgb(r.zoom)
    # 範囲は横 100 x 縦 40 mm。拡大画像も横長で、目盛りの余白の分だけ大きい
    assert (img.shape[1] - 56) / (img.shape[0] - 56) == pytest.approx(100 / 40, rel=0.02)
    for x in (55, 85, 115):
        px, py = r.to_pixel(x, 100)
        assert img[py - 2 : py + 3, px].min() < 100, f"x={x} mm の線が拡大画像の {px},{py} にない"
    px, py = r.to_pixel(130, 90)  # 線のない所は白い
    assert img[py - 2 : py + 3, px].min() > 200


@pytest.mark.parametrize("rotation", [0, 90])
def test_BUG008回帰_表示範囲のあるページは表示範囲を紙にする(make_pdf, tmp_path, rotation):
    # CropBox（表示範囲）のあるページで、座標は MediaBox、絵は CropBox で、拡大画像と線の位置がずれた。
    # PDF の画面で見える範囲（CropBox）を紙とし、座標もその左下から測る
    MM = 72 / 25.4

    def draw(c):
        if rotation == 0:
            c.setCropBox((20 * MM, 10 * MM, 280 * MM, 190 * MM))
            c.line(50, 100, 150, 100)
        else:  # 紙（MediaBox）は縦 200 x 300。表示で y=100 の横の線、x 50〜150
            c.setCropBox((10 * MM, 20 * MM, 190 * MM, 280 * MM))
            c.line(100, 50, 100, 150)

    r = read_pdf(make_pdf(draw, size=(300, 200), rotation=rotation), out=tmp_path)
    assert r.size == (pytest.approx(260, abs=0.1), pytest.approx(180, abs=0.1))
    h = _h(r, 90)  # 表示範囲の下の辺（y=10）から測ると 100 - 10
    assert (h.start, h.end) == (pytest.approx(30, abs=0.05), pytest.approx(130, abs=0.05))
    img = read_rgb(r.zoom)
    for x in (40, 80, 120):
        px, py = r.to_pixel(x, 90)
        assert img[py - 2 : py + 3, px].min() < 100, f"x={x} mm の線が拡大画像にない"


def test_横倒しの図面は文字の向きで起こす(make_pdf, tmp_path):
    # /Rotate なしで、図面を横倒しに描いたページ（スキャンや貼り込みで起きる）。文字が下から上へ読める
    def draw(c):
        c.saveState()
        c.translate(200, 0)
        c.rotate(90)  # 図面の (X, Y) → 紙の (200 - Y, X)
        c.line(50, 100, 120, 100)
        c.drawString(20, 20, "S=1/100")
        c.restoreState()

    r = read_pdf(make_pdf(draw, size=(200, 300)), out=tmp_path)
    assert r.turned != 0
    assert any("回して" in m for m in r.messages)
    h = _h(r, 100)
    assert (h.start, h.end) == (pytest.approx(50, abs=0.05), pytest.approx(120, abs=0.05))
    img = read_rgb(r.zoom)
    px, py = r.to_pixel(85, 100)
    assert img[py - 2 : py + 3, px].min() < 100
    # 範囲を指定しても、起こした向きで切り出す
    r = read_pdf(make_pdf(draw, size=(200, 300)), box=(60, 80, 160, 120), out=tmp_path / "box")
    img = read_rgb(r.zoom)
    assert (img.shape[1] - 56) / (img.shape[0] - 56) == pytest.approx(100 / 40, rel=0.02)
    for x in (65, 90, 115):
        px, py = r.to_pixel(x, 100)
        assert img[py - 2 : py + 3, px].min() < 100, f"x={x} mm"
    px, py = r.to_pixel(140, 100)  # 線の端 120 より先は白い
    assert img[py - 2 : py + 3, px].min() > 200


def _section_with_vertical_dims(c):
    """立った断面図。横書きの文字は3つ、縦の寸法の文字（下から上へ読む。JIS の縦の寸法）は8つ。"""
    c.line(50, 40, 250, 40)  # GL
    c.drawString(30, 39, "GL")
    c.drawString(120, 20, "A-31")
    c.drawString(200, 10, "S=1/100")
    for i in range(8):
        y = 40 + i * 18
        c.line(60, y, 60, y + 18)
        c.saveState()
        c.translate(58, y + 4)
        c.rotate(90)
        c.drawString(0, 0, "3,500")
        c.restoreState()


def test_BUG014回帰_縦の寸法の文字が多い立った図面は回さない(make_pdf, tmp_path):
    """文字の数の多数決だと、縦の寸法（下から上へ読む）が多い立った図面を横倒しと見て回していた。

    立った図面の文字は「右へ読む」と「上へ読む（縦の寸法）」の2つ。横倒しの図面ならこの2つが
    そろって回る。2つの向きの組で決める。
    """
    r = read_pdf(make_pdf(_section_with_vertical_dims), out=tmp_path / "up")
    assert r.turned == 0
    assert not any("回して" in m for m in r.messages)

    # 同じ図面を横倒しに描けば、時計回りに 90 度回して起こす
    def sideways(c):
        c.saveState()
        c.translate(200, 0)
        c.rotate(90)
        _section_with_vertical_dims(c)
        c.restoreState()

    r = read_pdf(make_pdf(sideways, size=(200, 300), name="side.pdf"), out=tmp_path / "side")
    assert r.turned == 90


def test_向きを指定すればそのとおり回す(make_pdf, tmp_path):
    r = read_pdf(make_pdf(lambda c: c.line(50, 100, 120, 100)), rotate=90, out=tmp_path)
    # 時計回りに 90 度回すと、紙の横の線は縦の線になる。表示 300 x 200 → 200 x 300
    assert r.size == (pytest.approx(200), pytest.approx(300))
    assert r.lines[0].orient == "v"


# --- 縮尺 ------------------------------------------------------------------------------------


def test_縮尺が2つある図面では決めずメートルを出さない(make_pdf, tmp_path):
    def draw(c):
        c.line(50, 100, 120, 100)
        c.drawString(200, 10, "南立面図 S=1/100")
        c.drawString(200, 150, "部分詳細 S=1:50")

    r = read_pdf(make_pdf(draw), out=tmp_path / "a")
    assert r.scale is None
    assert sorted(r.scales_found) == [50, 100]
    assert any("縮尺が2つ以上" in m and "--scale" in m for m in r.messages)
    assert "| m |" not in r.report.read_text(encoding="utf-8")
    r2 = read_pdf(make_pdf(draw, name="b.pdf"), scale=100, out=tmp_path / "b")
    assert _h(r2, 100).length_m(r2.scale) == pytest.approx(7.0, abs=0.005)


def test_日付を縮尺と読まない(make_pdf, tmp_path):
    def draw(c):
        c.drawString(200, 10, "配置図 S=1/200")
        c.drawString(200, 20, "2026/1/20 改訂")

    assert read_pdf(make_pdf(draw), out=tmp_path).scales_found == [200]


def test_縮尺が書いてなければメートルを出さず指定を求める(make_pdf, tmp_path):
    r = read_pdf(make_pdf(lambda c: c.line(50, 100, 120, 100)), out=tmp_path)
    assert r.scale is None
    assert any("--scale" in m for m in r.messages)


def test_図面にない縮尺を指定したら注意する(make_pdf, tmp_path):
    r = read_pdf(make_pdf(lambda c: c.drawString(200, 10, "S=1/100")), scale=200, out=tmp_path)
    assert r.scale == 200
    assert any("1/200" in m and "1/100" in m for m in r.messages)


# --- 枠の線・破線 ------------------------------------------------------------------------------


def test_文字を囲む枠の線に印を付ける_屋上の線と読み違えない(make_pdf, tmp_path):
    def draw(c):
        c.line(20, 150, 180, 150)  # 屋上の線（長い）
        c.drawString(200, 151, "RFL")
        c.rect(199, 150, 9, 5)  # 文字の枠。下の辺は屋上の線と同じ高さ
        c.drawString(100, 10, "S=1/100")

    r = read_pdf(make_pdf(draw), out=tmp_path)
    roof = next(ln for ln in r.lines if ln.orient == "h" and ln.start < 50)
    assert roof.frame_of is None
    frames = [ln for ln in r.lines if ln.frame_of == "RFL"]
    assert len(frames) == 4  # 枠の4辺
    assert "枠" in r.report.read_text(encoding="utf-8")


def test_枠が近くに2つあれば近いほうの文字の枠にする(make_pdf, tmp_path):
    # 上下に並んだ「PH」「RFL」の枠。RFL の枠の上の辺は PH の文字にも近いが、RFL のほうが近い
    def draw(c):
        c.drawString(100, 151, "PH")
        c.rect(99, 150, 9, 5)
        c.drawString(100, 145, "RFL")
        c.rect(99, 144, 9, 5)
        c.drawString(20, 10, "S=1/100")

    r = read_pdf(make_pdf(draw), out=tmp_path)
    assert _h(r, 149).frame_of == "RFL"
    assert _h(r, 150).frame_of == "PH"
    assert _h(r, 144).frame_of == "RFL"
    assert _h(r, 155).frame_of == "PH"


def test_文字と線が多い図面でも枠の文字を速く探す():
    """文字 2500 個・線 7500 本。線ごとに全部の文字と四角形を見ると数秒かかる（O(線×文字)）。

    正解は描き方から決める: 四角形の辺（下と右）はその中の文字、半分は四角形なしで線だけの枠
    （近い文字で探す）、枠でない線は None。
    """
    import time

    from massing_render.pdf.doc import Segment, Word
    from massing_render.pdf.frames import frames_of

    words, rects, segs, want = [], [], [], []
    for i in range(50):
        for j in range(50):
            x, y = i * 20.0, j * 10.0
            label = f"{i}-{j}"
            words.append(Word(label, x + 1, y + 1, x + 6, y + 4))
            if (i + j) % 2 == 0:
                rects.append((x, y, x + 7, y + 5))
            segs += [
                Segment("h", y, x, x + 7, False),
                Segment("v", x + 7, y, y + 5, False),
                Segment("h", y + 8, x + 10, x + 18, False),  # 枠でない線（どの文字からも遠い）
            ]
            want += [label, label, None]
    t = time.perf_counter()
    got = frames_of(segs, words, rects)
    took = time.perf_counter() - t
    assert got == want
    assert took < 2.0, f"{took:.1f} 秒かかった"


def _d(r, a, b):
    """端が a・b [mm] の斜めの線（どちらの端が先かは問わない）。"""
    want = {a, b}
    for ln in r.slants:
        ends = {(round(ln.x0, 1), round(ln.y0, 1)), (round(ln.x1, 1), round(ln.y1, 1))}
        if ends == want:
            return ln
    raise AssertionError(f"{a}〜{b} の斜めの線がない: {r.slants}")


def test_斜めの線を端の向きのままメートルで出す(make_pdf, tmp_path):
    # 外接する箱は同じでも、右上がりと右下がりを取り違えない
    def draw(c):
        c.line(100, 20, 160, 60)  # 右上がり。長さ √(60² + 40²) = 72.111 mm
        c.line(100, 160, 160, 120)  # 右下がり
        c.drawString(20, 190, "S=1/100")

    r = read_pdf(make_pdf(draw), out=tmp_path)
    up = _d(r, (100, 20), (160, 60))
    assert up.length == pytest.approx(72.111, abs=0.01)
    assert up.length_m(r.scale) == pytest.approx(7.2111, abs=0.001)
    assert up.angle == pytest.approx(33.69, abs=0.01)  # atan(40 / 60)、x の向きから左回り
    down = _d(r, (100, 160), (160, 120))
    assert down.angle == pytest.approx(146.31, abs=0.01)
    assert not [ln for ln in r.lines if ln.orient == "v"], "斜めの線を縦の線にした"
    img = read_rgb(r.zoom)
    px, py = r.to_pixel(130, 40)  # 右上がりの線の真ん中
    assert img[py - 2 : py + 3, px - 2 : px + 3].min() < 100
    report = r.report.read_text(encoding="utf-8")
    assert "## 斜めの線" in report and "| D1 |" in report
    data = json.loads(r.json.read_text(encoding="utf-8"))
    assert len(data["slants"]) == 2


def test_斜めの辺のある敷地を辺ごとに出す(make_pdf, tmp_path):
    def draw(c):
        p = c.beginPath()
        p.moveTo(20, 20)
        p.lineTo(120, 20)
        p.lineTo(140, 90)
        p.lineTo(30, 80)
        p.close()  # 閉じた辺 (30, 80)〜(20, 20) も1本の線
        c.drawPath(p)

    r = read_pdf(make_pdf(draw), out=tmp_path)
    h = _h(r, 20)
    assert (h.start, h.end) == (pytest.approx(20, abs=0.05), pytest.approx(120, abs=0.05))
    _d(r, (120, 20), (140, 90))
    _d(r, (140, 90), (30, 80))
    closing = _d(r, (30, 80), (20, 20))
    assert closing.length == pytest.approx((10**2 + 60**2) ** 0.5, abs=0.01)  # 60.83
    assert len(r.slants) == 3


def test_分かれた斜めの線をつなぎ_平行な線はつながない(make_pdf, tmp_path):
    def draw(c):
        c.line(10, 10, 40, 30)
        c.line(40, 30, 70, 50)  # 同じ向きで続く（CAD は1本の線を分けて書き出す）
        c.line(10, 20, 70, 60)  # 平行で 10 mm 上

    r = read_pdf(make_pdf(draw), out=tmp_path)
    _d(r, (10, 10), (70, 50))
    _d(r, (10, 20), (70, 60))
    assert len(r.slants) == 2


def test_斜めの線は範囲で切る(make_pdf, tmp_path):
    r = read_pdf(make_pdf(lambda c: c.line(100, 20, 160, 60)), box=(0, 0, 130, 200), out=tmp_path)
    _d(r, (100, 20), (130, 40))


def test_BUG005回帰_曲線の両端を直線と読まない(make_pdf, tmp_path):
    # 半円を1つの曲線で描くと、PDF の部品は両端を結んだ水平の線（弦）も返す。
    # 扉の開き・円柱の図面で、ない線を屋根や床の高さと読み違える
    def draw(c):
        p = c.beginPath()
        p.moveTo(50, 100)
        p.curveTo(50, 130, 90, 130, 90, 100)  # 半円のアーチ
        c.drawPath(p)
        c.circle(200, 100, 20)
        p = c.beginPath()  # 直線と曲線が混ざった線
        p.moveTo(10, 10)
        p.lineTo(40, 10)
        p.curveTo(50, 10, 60, 20, 60, 30)
        p.lineTo(60, 50)
        c.drawPath(p)

    r = read_pdf(make_pdf(draw), out=tmp_path)
    assert not [ln for ln in r.lines if ln.orient == "h" and ln.pos == pytest.approx(100)]
    assert r.slants == []  # 円の弦を斜めの線にしない
    h = _h(r, 10)
    assert (h.start, h.end) == (pytest.approx(10, abs=0.05), pytest.approx(40, abs=0.05))
    v = [ln for ln in r.lines if ln.orient == "v"]
    assert len(v) == 1 and (v[0].start, v[0].end) == (pytest.approx(30), pytest.approx(50))


def _hatch(c, x0, y0, w, h, ks):
    """箱 (x0, y0, w, h) [mm] の中に、45 度の線 y - y0 = (x - x0) - k を引く（箱で切る）。"""
    c.setLineWidth(0.1)
    for k in ks:
        xa = x0 + max(0, k)
        xb = x0 + min(w, h + k)
        c.line(xa, y0 + xa - x0 - k, xb, y0 + xb - x0 - k)
    c.setLineWidth(0.25)


def test_ハッチングは1つにまとめ_斜めの線の表に入れない(make_pdf, tmp_path):
    # 断面の壁 40 x 100 mm に 45 度・x の向きに 2 mm おきのハッチング。k = -98, -96, …, 38 の 69 本
    def draw(c):
        c.rect(60, 30, 40, 100)
        _hatch(c, 60, 30, 40, 100, range(-98, 40, 2))
        c.line(120, 40, 180, 80)  # 本物の斜めの線（敷地の辺）

    r = read_pdf(make_pdf(draw), out=tmp_path)
    assert len(r.slants) == 1, f"ハッチングが斜めの線の表に入った: {len(r.slants)} 本"
    assert r.slants[0].no == "D1"
    _d(r, (120, 40), (180, 80))
    assert len(r.hatches) == 1
    ht = r.hatches[0]
    assert ht.no == "HT1"
    assert ht.count == 69
    assert ht.angle == pytest.approx(45, abs=0.01)
    assert ht.pitch == pytest.approx(2 / 2**0.5, abs=0.01)  # 線と直角の向きの間隔 1.414 mm
    # 範囲は壁の箱（k = -98 の線は (60, 128)〜(62, 130)、k = 38 の線は (98, 30)〜(100, 32)）
    assert (ht.x0, ht.y0, ht.x1, ht.y1) == (
        pytest.approx(60, abs=0.05),
        pytest.approx(30, abs=0.05),
        pytest.approx(100, abs=0.05),
        pytest.approx(130, abs=0.05),
    )
    report = r.report.read_text(encoding="utf-8")
    assert "## ハッチング" in report and "| HT1 |" in report
    data = json.loads(r.json.read_text(encoding="utf-8"))
    assert len(data["slants"]) == 1
    assert data["hatches"][0]["count"] == 69
    assert len(data["hatches"][0]["lines"]) == 69  # 表から外した線も、座標は JSON に残す


def test_離れた2つの壁のハッチングは別に数える(make_pdf, tmp_path):
    def draw(c):
        _hatch(c, 20, 30, 30, 60, range(-58, 30, 2))  # 44 本
        _hatch(c, 200, 30, 30, 60, range(-58, 30, 2))

    r = read_pdf(make_pdf(draw), out=tmp_path)
    assert [h.count for h in r.hatches] == [44, 44]
    assert not r.slants


def test_間の広い平行な線や少ない平行な線はハッチングにしない(make_pdf, tmp_path):
    def draw(c):
        for i in range(6):  # 斜めの駐車の区画の線: x の向きに 12.5 mm おき（1/200 で 2.5 m）
            c.line(20 + 12.5 * i, 20, 40 + 12.5 * i, 50)
        c.line(150, 100, 250, 150)  # 屋根の勾配の2本（厚み 0.5 mm）
        c.line(150, 100.5, 250, 150.5)

    r = read_pdf(make_pdf(draw), out=tmp_path)
    assert not r.hatches
    assert len(r.slants) == 8


def test_塗った細い四角形で書き出した太い線は真ん中の1本にする(make_pdf, tmp_path):
    # CAD は太い線を「線のない、塗った細い四角形」で書き出すことがある。縁の2本に読まない
    def draw(c):
        c.rect(40, 100, 120, 0.7, stroke=0, fill=1)  # 横: y 100〜100.7 → 真ん中 100.35
        c.rect(180, 40, 0.7, 90, stroke=0, fill=1)  # 縦: x 180〜180.7 → 真ん中 180.35

    r = read_pdf(make_pdf(draw), out=tmp_path)
    assert len(r.lines) == 2, [(ln.no, ln.pos, ln.start, ln.end) for ln in r.lines]
    h = _h(r, 100.35)
    assert (h.start, h.end) == (pytest.approx(40, abs=0.05), pytest.approx(160, abs=0.05))
    assert h.width == pytest.approx(0.7, abs=0.01)
    v = _v(r, 180.35)
    assert (v.start, v.end) == (pytest.approx(40, abs=0.05), pytest.approx(130, abs=0.05))
    assert v.width == pytest.approx(0.7, abs=0.01)
    report = r.report.read_text(encoding="utf-8")
    assert "塗りの四角形（幅 0.70 mm）の真ん中" in report


def test_塗った細い平行四辺形で書き出した太い斜めの線も真ん中の1本にする(make_pdf, tmp_path):
    # (100, 20)〜(160, 60) の線を幅 0.6 mm で。向き (60, 40) / 72.111、法線の半分 = (-40, 60) / 72.111 × 0.3
    nx, ny = -40 / 72.111 * 0.3, 60 / 72.111 * 0.3

    def draw(c):
        p = c.beginPath()
        p.moveTo(100 + nx, 20 + ny)
        p.lineTo(160 + nx, 60 + ny)
        p.lineTo(160 - nx, 60 - ny)
        p.lineTo(100 - nx, 20 - ny)
        p.close()
        c.drawPath(p, stroke=0, fill=1)

    r = read_pdf(make_pdf(draw), out=tmp_path)
    assert len(r.slants) == 1
    _d(r, (100, 20), (160, 60))


def test_幅のある塗りの四角形は今までどおり両側の線にする(make_pdf, tmp_path):
    # 幅 2 mm（1/100 で 200 mm の壁の塗り）は太い線ではない。壁の両側の面を読む
    r = read_pdf(make_pdf(lambda c: c.rect(40, 100, 120, 2, stroke=0, fill=1)), out=tmp_path)
    assert _h(r, 100).width == 0 and _h(r, 102).width == 0


def test_図形の部品と拡大や回転の中の線も紙の座標で読む(make_pdf, tmp_path):
    # CAD は繰り返す部品（窓など）を Form XObject にし、拡大・回転して置く。pdfplumber が座標を
    # 変換しているかを守るテスト（試したときは読めていた）
    def draw(c):
        c.beginForm("window")  # 10 x 20 の窓。置く所の座標（mm）で描く
        c.setLineWidth(0.25)
        c.rect(0, 0, 10, 20)
        c.endForm()
        for i in range(3):
            c.saveState()
            c.translate(60 + 30 * i, 60)
            c.scale(2, 1)  # 横に 2 倍 → 20 x 20
            c.doForm("window")
            c.restoreState()
        c.saveState()
        c.translate(200, 60)
        c.rotate(90)
        c.line(0, 0, 40, 0)  # 回した座標の横の線 → 紙の縦の線 x 200、y 60〜100
        c.restoreState()

    r = read_pdf(make_pdf(draw), out=tmp_path)
    for y in (60, 80):
        spans = sorted(
            (round(ln.start, 1), round(ln.end, 1))
            for ln in r.lines
            if ln.orient == "h" and ln.pos == pytest.approx(y, abs=0.05)
        )
        assert spans == [(60, 80), (90, 110), (120, 140)]
    for x in (60, 80, 90, 110, 120, 140):
        v = _v(r, x)
        assert (v.start, v.end) == (pytest.approx(60, abs=0.05), pytest.approx(80, abs=0.05))
    v = _v(r, 200)
    assert (v.start, v.end) == (pytest.approx(60, abs=0.05), pytest.approx(100, abs=0.05))
    assert len(r.lines) == 13


def test_文字がひとつもない図面は文字が形になっているかもと注意する(make_pdf, tmp_path):
    def draw(c):
        c.line(20, 30, 200, 30)
        c.line(20, 30, 20, 130)

    r = read_pdf(make_pdf(draw), out=tmp_path)
    assert any("文字がありません" in m and "線や塗りの形" in m for m in r.messages), r.messages


def test_BUG017回帰_塗りだけの細い曲がった帯を弦の線にしない(make_pdf, tmp_path):
    # 中心 (100, 60)、外の半径 50・内の半径 49.3 の 90 度の曲がった壁を、ベジエ 1 本ずつで塗る。
    # 曲線の制御点は pdfplumber の点に入らないので、角 4 つの細い長方形に見えてしまう
    k = 0.5523  # 円の 1/4 をベジエで描く係数

    def draw(c):
        p = c.beginPath()
        p.moveTo(100, 110)
        p.curveTo(100 + 50 * k, 110, 150, 60 + 50 * k, 150, 60)
        p.lineTo(149.3, 60)
        p.curveTo(149.3, 60 + 49.3 * k, 100 + 49.3 * k, 109.3, 100, 109.3)
        p.close()
        c.drawPath(p, stroke=0, fill=1)

    r = read_pdf(make_pdf(draw), out=tmp_path)
    long = [sl for sl in r.slants if sl.length > 1]
    assert not long, f"円弧の弦を斜めの線にした: {long}"


def test_BUG018回帰_長い平行な線や間隔のそろわない線はハッチングにしない(make_pdf, tmp_path):
    def draw(c):
        # 屋根の断面: 仕上げ・野地板・垂木の上・垂木の下・天井（縦に 0.3 / 0.3 / 2.3 / 1.0 mm）
        for dy in (0, 0.3, 0.6, 2.9, 3.9):
            c.line(20, 100 + dy, 100, 136 + dy)
        # 配置図の斜めの道路に沿う線 5 本（2 mm おき・長さ 150 mm）
        for i in range(5):
            c.line(120, 20 + 2 * i, 250, 95 + 2 * i)
        # 10 層の断面（縦に 0.3 と 2.5 mm が交互）。本数は多いが間隔がそろわない
        y = 150.0
        for i in range(10):
            c.line(20, y, 100, y + 30)
            y += 0.3 if i % 2 == 0 else 2.5

    r = read_pdf(make_pdf(draw), out=tmp_path)
    assert not r.hatches
    assert len(r.slants) == 20


def test_BUG019回帰_塗りだけの太い線は前の破線の模様を引き継がない(make_pdf, tmp_path):
    def draw(c):
        c.setDash(2, 1)
        c.line(40, 50, 160, 50)
        c.rect(40, 100, 120, 0.7, stroke=0, fill=1)  # 破線の模様は線にだけ効き、塗りには効かない

    r = read_pdf(make_pdf(draw), out=tmp_path)
    assert _h(r, 50).dashed
    assert not _h(r, 100.35).dashed


def test_BUG020回帰_薄い壁のハッチングもまとめる(make_pdf, tmp_path):
    # 1/200 の 150 mm の壁（紙で 0.75 mm）に、45 度・x の向きに 2 mm おきの線 40 本（k = 20, 22, …, 98）
    def draw(c):
        c.setLineWidth(0.1)
        for k in range(20, 100, 2):
            c.line(k, 50, k + 0.75, 50.75)

    r = read_pdf(make_pdf(draw), out=tmp_path)
    assert [h.count for h in r.hatches] == [40]
    assert not r.slants


def test_BUG021回帰_ごく短い斜めの線があってもハッチングの判定で落ちない():
    from massing_render.pdf.doc import Slant
    from massing_render.pdf.lines import find_hatches

    lines = [Slant(10 + 2 * i, 10, 13 + 2 * i, 13, False) for i in range(10)]
    tiny = Slant(50, 50, 50 + 2e-6, 50 + 2e-6, False)  # 範囲の角をかすめた線の切れ端
    rest, found = find_hatches([*lines, tiny])
    assert [len(h) for h in found] == [10]
    assert rest == [tiny]


def test_BUG022回帰_太い線の幅を斜めの線と破線でも保ち_細い線に広げない(make_pdf, tmp_path):
    nx, ny = -40 / 72.111 * 0.3, 60 / 72.111 * 0.3  # (100, 20)〜(160, 60) の幅 0.6 mm の法線の半分

    def draw(c):
        p = c.beginPath()
        p.moveTo(100 + nx, 20 + ny)
        p.lineTo(160 + nx, 60 + ny)
        p.lineTo(160 - nx, 60 - ny)
        p.lineTo(100 - nx, 20 - ny)
        p.close()
        c.drawPath(p, stroke=0, fill=1)
        for i in range(5):  # 塗った短い四角形の並び（太い破線）: 長さ 4、すき間 2、幅 0.7
            c.rect(20 + 6 * i, 150, 4, 0.7, stroke=0, fill=1)
        c.line(20, 100.35, 100, 100.35)  # 細い線と、同じ位置で続く太い線
        c.rect(100, 100, 120, 0.7, stroke=0, fill=1)

    r = read_pdf(make_pdf(draw), out=tmp_path)
    assert _d(r, (100, 20), (160, 60)).width == pytest.approx(0.6, abs=0.01)
    dash = _h(r, 150.35)
    assert dash.dashed and dash.width == pytest.approx(0.7, abs=0.01)
    at = sorted(
        (round(ln.start), round(ln.end), round(ln.width, 2))
        for ln in r.lines
        if ln.orient == "h" and ln.pos == pytest.approx(100.35, abs=0.05)
    )
    assert at == [(20, 100, 0.0), (100, 220, 0.7)]


def test_BUG023回帰_開口で切れたハッチングも線の本数と間隔を数える(make_pdf, tmp_path):
    # 壁 40 x 100 mm の 45 度・x の向きに 2 mm おきのハッチング 69 本を、y 60〜70 と y 90〜100 の開口で切る
    def draw(c):
        c.setLineWidth(0.1)
        for k in range(-98, 40, 2):
            xa, xb = 60 + max(0, k), 60 + min(40, 100 + k)
            ya, yb = 30 + xa - 60 - k, 30 + xb - 60 - k
            cuts = [ya, *[v for v in (60, 70, 90, 100) if ya < v < yb], yb]
            for y0, y1 in zip(cuts[::2], cuts[1::2], strict=False):
                c.line(60 + k + y0 - 30, y0, 60 + k + y1 - 30, y1)

    r = read_pdf(make_pdf(draw), out=tmp_path)
    assert len(r.hatches) == 1
    ht = r.hatches[0]
    assert ht.count == 69
    assert ht.pitch == pytest.approx(2 / 2**0.5, abs=0.01)


def test_破線の模様で描いた線を破線として出す(make_pdf, tmp_path):
    def draw(c):
        c.setDash(2, 1)
        c.line(12, 35, 20, 35)
        c.setDash()
        c.line(12, 60, 20, 60)

    r = read_pdf(make_pdf(draw), out=tmp_path)
    assert _h(r, 35).dashed is True
    assert _h(r, 60).dashed is False


def test_短い線の並びで描いた破線を1本の破線にまとめる(make_pdf, tmp_path):
    def draw(c):
        for x in range(0, 60, 4):  # 長さ 2.5 mm の線を 4 mm おきに（CAD の書き出しでよくある形）
            c.line(30 + x, 80, 32.5 + x, 80)

    r = read_pdf(make_pdf(draw), out=tmp_path)
    h = _h(r, 80)
    assert h.dashed is True
    assert (h.start, h.end) == (pytest.approx(30, abs=0.05), pytest.approx(88.5, abs=0.05))
    assert len([ln for ln in r.lines if ln.orient == "h"]) == 1


def test_つながった線は1本にまとめる(make_pdf, tmp_path):
    def draw(c):
        c.line(10, 50, 40, 50)
        c.line(40, 50, 90, 50)

    r = read_pdf(make_pdf(draw), out=tmp_path)
    h = _h(r, 50)
    assert (h.start, h.end, h.dashed) == (pytest.approx(10), pytest.approx(90), False)


# --- スキャン・ページ・出力 ----------------------------------------------------------------------


def test_ベクターの線がないスキャンの図面は目分量と注意する(make_pdf, tmp_path):
    from PIL import Image

    png = tmp_path / "scan.png"
    Image.fromarray(np.full((100, 150, 3), 240, np.uint8)).save(png)
    r = read_pdf(make_pdf(lambda c: c.drawImage(str(png), 10, 10, 150, 100)), out=tmp_path / "o")
    assert r.lines == []
    assert any("ベクターの線がありません" in m and "目分量" in m for m in r.messages)


def test_ページの番号が範囲の外なら止める(make_pdf, tmp_path):
    with pytest.raises(PdfReadError, match="2 ページ"):
        read_pdf(make_pdf(lambda c, i: None, pages=2), page=3, out=tmp_path)


def test_2ページ目を読む(make_pdf, tmp_path):
    def draw(c, i):
        c.line(10, 20 + 10 * i, 50, 20 + 10 * i)

    r = read_pdf(make_pdf(draw, pages=2), page=2, out=tmp_path)
    assert _h(r, 30)


def test_既定の出力先は作業フォルダで_資料のフォルダには書かない(make_pdf, tmp_path, monkeypatch):
    from massing_render.workdir import ENV_WORKDIR

    monkeypatch.setenv(ENV_WORKDIR, str(tmp_path / "work"))
    path = make_pdf(lambda c: c.line(10, 20, 50, 20), name="A-21.pdf")
    out = default_out(path, 1)
    assert out.parent == tmp_path / "work" / "pdf"
    assert re.fullmatch(r"A-21_[0-9a-f]{8}_p1", out.name)
    r = read_pdf(path)
    assert r.zoom.parent == out
    with pytest.raises(PdfReadError, match="資料"):
        read_pdf(path, out=path.parent / "out")


def test_既定の出力先は物件をまたいで重ならない(make_pdf, tmp_path, monkeypatch):
    """別の物件の同じ名前の図面（どちらも A-21.pdf の1ページ）を、同じ所に書かない。"""
    from massing_render.workdir import ENV_WORKDIR

    monkeypatch.setenv(ENV_WORKDIR, str(tmp_path / "work"))
    a = make_pdf(lambda c: c.line(10, 20, 50, 20), name="A-21.pdf", folder="office/docs")
    b = make_pdf(lambda c: c.line(10, 20, 50, 20), name="A-21.pdf", folder="shop/docs")
    assert default_out(a, 1) != default_out(b, 1)
    # 同じ図面なら、パスの書き方が違っても同じ所（読み直しで上書き）
    assert default_out(a, 1) == default_out(a.parent / ".." / "docs" / "A-21.pdf", 1)
    assert default_out(a, 1) != default_out(a, 2)


def test_BUG013回帰_資料フォルダの下のフォルダのPDFでも資料フォルダに書かない(
    make_pdf, tmp_path, monkeypatch
):
    """PDF が資料フォルダの下のフォルダ（docs/drawings/）にあっても、資料フォルダ全体を守る。"""
    from massing_render.workdir import ENV_WORKDIR

    work = tmp_path / "work"
    monkeypatch.setenv(ENV_WORKDIR, str(work))
    path = make_pdf(lambda c: c.line(10, 20, 50, 20), name="A-21.pdf", folder="docs/drawings")
    docs = tmp_path / "docs"
    # intake の一覧が作業フォルダにあり、folder: で資料フォルダを指す
    (work / "office").mkdir(parents=True)
    (work / "office" / "documents.yaml").write_text(
        f'folder: "{docs.as_posix()}"\ndocuments: []\n', encoding="utf-8"
    )
    with pytest.raises(PdfReadError, match="資料"):
        read_pdf(path, out=docs / "out")
    # 一覧が資料フォルダの中にある（folder: なし）ときも、そのフォルダを守る
    (work / "office" / "documents.yaml").unlink()
    (docs / "documents.yaml").write_text("documents: []\n", encoding="utf-8")
    with pytest.raises(PdfReadError, match="資料"):
        read_pdf(path, out=docs / "out")
    # 資料フォルダの外ならよい
    assert read_pdf(path, out=tmp_path / "elsewhere").zoom.is_file()


@pytest.mark.parametrize("box", [(50, 20, 50.01, 120), (50, 20, 150, 20.5)])
def test_細すぎる範囲は分かる言葉で止める(make_pdf, tmp_path, box):
    """幅 0.01 mm の範囲で、pypdfium2 の英語のエラー（Crop exceeds page dimensions）が出ていた。"""
    path = make_pdf(lambda c: c.line(10, 20, 50, 20))
    with pytest.raises(PdfReadError, match="細すぎ"):
        read_pdf(path, box=box, out=tmp_path / "o")


def test_表と拡大画像を書く(make_pdf, tmp_path):
    def draw(c):
        c.line(50, 100, 120, 100)
        c.drawString(60, 102, "7,000")
        c.drawString(200, 10, "S=1/100")

    r = read_pdf(make_pdf(draw), box=(40, 80, 140, 120), out=tmp_path / "out")
    text = r.report.read_text(encoding="utf-8")
    assert "| H1 |" in text and "7,000" in text
    assert "| m |" in text or "[m]" in text
    img = read_rgb(r.zoom)
    assert img.shape[1] >= 1000  # 拡大している
    assert r.json.is_file()


# --- コマンド ---------------------------------------------------------------------------------


def test_コマンド_負の数の範囲も読める(make_pdf, tmp_path, capsys):
    from massing_render.cli import main

    path = make_pdf(lambda c: (c.line(10, 50, 60, 50), c.drawString(10, 10, "S=1/100")))
    code = main(["pdf", str(path), "--box", "-5,0,100,80", "--out", str(tmp_path / "o")])
    assert code == 0
    out = capsys.readouterr().out
    assert "H1" in out and "1/100" in out


def test_コマンド_斜めの線も出す(make_pdf, tmp_path, capsys):
    from massing_render.cli import main

    path = make_pdf(lambda c: (c.line(100, 20, 160, 60), c.drawString(10, 10, "S=1/100")))
    assert main(["pdf", str(path), "--out", str(tmp_path / "o")]) == 0
    out = capsys.readouterr().out
    assert "斜めの線 1 本" in out
    assert "D1 (100.00, 20.00)〜(160.00, 60.00) mm、長さ 7.211 m、角度 33.69 度" in out


def test_コマンド_読めないPDFは2(tmp_path, capsys):
    from massing_render.cli import main

    bad = tmp_path / "docs" / "bad.pdf"
    bad.parent.mkdir()
    bad.write_bytes(b"not a pdf")
    assert main(["pdf", str(bad), "--out", str(tmp_path / "o")]) == 2
    assert "読めません" in capsys.readouterr().err
