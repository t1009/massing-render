"""pdf（図面から寸法を読む）のテスト。spec「pdf」の各項目と落とし穴を、架空の図面を reportlab で作って確かめる。

座標は紙の mm（表示の向きで、左下が原点、y が上）。正解は描いた座標から手で決める。
"""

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
    assert default_out(path, 1) == tmp_path / "work" / "pdf" / "A-21_p1"
    r = read_pdf(path)
    assert r.zoom.parent == tmp_path / "work" / "pdf" / "A-21_p1"
    with pytest.raises(PdfReadError, match="資料"):
        read_pdf(path, out=path.parent / "out")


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


def test_コマンド_読めないPDFは2(tmp_path, capsys):
    from massing_render.cli import main

    bad = tmp_path / "docs" / "bad.pdf"
    bad.parent.mkdir()
    bad.write_bytes(b"not a pdf")
    assert main(["pdf", str(bad), "--out", str(tmp_path / "o")]) == 2
    assert "読めません" in capsys.readouterr().err
