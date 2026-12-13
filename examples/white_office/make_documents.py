"""見本の資料フォルダ（架空の物件）を作る: 白模型の事務所の図面 PDF・建築計画概要・登記事項・打合せ記録。

intake・pdf・overlay（段階4）の見本。図面は架空で、site.yaml の値に合わせて reportlab で描く（ベクターの図面）。
実務の図面で起きる落とし穴をわざと入れてある:

- A-11 配置図 1/200: 庇のラインが破線（setDash）、塔屋の外形は短い線の並び（CAD の書き出しでよくある破線）
- A-21 南立面図 1/200: 90度回ったページ（/Rotate 90 で、中身を回して描く）。「RFL」などの高さの文字を枠で囲む
- A-22 東立面図 1/200
- A-31 断面図 1/200: 注記に別の縮尺（矩計詳細 S=1/50）がある
- B-11 建築計画概要、R-11 登記事項（土地）: 文字だけの PDF。どちらも「見本（架空の物件）」と書く
- M-11 打合せ記録（Markdown）

地図（MAP-11）は利用条件があるので見本に入れない。

    python examples/white_office/make_documents.py            # examples/white_office/documents/ に書く
"""

from __future__ import annotations

import argparse
from pathlib import Path

from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfgen import canvas

from massing_render.config.load import load_config
from massing_render.console import safe_output

HERE = Path(__file__).resolve().parent
MM = 72 / 25.4
FONT = "HeiseiKakuGo-W5"
A3 = (420, 297)  # 横 x 縦 [mm]
FICTION = "見本（架空の物件）"


def _canvas(path: Path, size=A3, rotation: int = 0) -> canvas.Canvas:
    path.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(path), pagesize=(size[0] * MM, size[1] * MM), invariant=1)
    c.setPageRotation(rotation)
    c.setTitle(f"{path.stem}（{FICTION}）")
    c.scale(MM, MM)
    c.setLineWidth(0.18)
    return c


def _text(c, x, y, s, size=3.0, anchor="left"):
    c.setFont(FONT, size)
    {"left": c.drawString, "center": c.drawCentredString, "right": c.drawRightString}[anchor](
        x, y, s
    )


def _boxed(c, x, y, s, size=2.5) -> float:
    """文字を枠で囲む（立面図の高さの記号。枠の線を高さの線と読み違えやすい）。枠の幅を返す。"""
    w = pdfmetrics.stringWidth(s, FONT, size)
    _text(c, x + 0.8, y + 0.8, s, size)
    c.rect(x, y, w + 1.6, size + 1.4)
    return w + 1.6


def _title_block(c, number: str, title: str, scale: str, size=A3):
    w, h = size
    x0, y0 = w - 130, 10
    c.setLineWidth(0.35)
    c.rect(x0, y0, 120, 28)
    c.line(x0, y0 + 14, x0 + 120, y0 + 14)
    c.line(x0 + 80, y0, x0 + 80, y0 + 28)
    c.setLineWidth(0.18)
    _text(c, x0 + 3, y0 + 18, f"白模型の事務所 新築工事（{FICTION}）", 3)
    _text(c, x0 + 3, y0 + 4, title, 5)
    _text(c, x0 + 83, y0 + 18, f"図面番号 {number}", 3)
    _text(c, x0 + 83, y0 + 4, f"S={scale}", 4)
    c.rect(8, 8, w - 16, h - 16)


def _dim_h(c, x0, x1, y, label):
    """横の寸法線（両端の短い縦線と、上の数字）。"""
    c.line(x0, y, x1, y)
    for x in (x0, x1):
        c.line(x, y - 1.2, x, y + 1.2)
    _text(c, (x0 + x1) / 2, y + 1, label, 2.5, "center")


def _dim_v(c, x, y0, y1, label):
    c.line(x, y0, x, y1)
    for y in (y0, y1):
        c.line(x - 1.2, y, x + 1.2, y)
    c.saveState()
    c.translate(x - 1, (y0 + y1) / 2)
    c.rotate(90)
    _text(c, 0, 0, label, 2.5, "center")
    c.restoreState()


def _mm(v: float) -> str:
    return f"{round(v * 1000):,}"


def _poly(c, pts, close=True):
    p = c.beginPath()
    p.moveTo(*pts[0])
    for q in pts[1:]:
        p.lineTo(*q)
    if close:
        p.close()
    c.drawPath(p, stroke=1, fill=0)


def _broken(c, pts, piece=1.5, gap=1.0):
    """短い線の並びで破線を描く（CAD の書き出しでよくある形）。"""
    for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1], strict=True):
        length = ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5
        t = 0.0
        while t < length:
            e = min(length, t + piece)
            c.line(
                ax + (bx - ax) * t / length,
                ay + (by - ay) * t / length,
                ax + (bx - ax) * e / length,
                ay + (by - ay) * e / length,
            )
            t += piece + gap


# --- 図面 --------------------------------------------------------------------------------------


def site_plan(cfg, path: Path) -> None:
    """A-11 配置図 1/200。敷地の左下（原点）を紙の (70, 80) mm に置く。"""
    s = 1000 / 200  # 1 m = 5 mm
    ox, oy = 70, 80

    def p(x, y):
        return ox + x * s, oy + y * s

    c = _canvas(path)
    site = cfg.site.outline.value
    c.setLineWidth(0.35)
    _poly(c, [p(*q) for q in site])
    c.setLineWidth(0.18)
    bld = cfg.building.outline.value
    c.setLineWidth(0.5)
    _poly(c, [p(*q) for q in bld])
    c.setLineWidth(0.18)
    for v in cfg.volumes:
        pts = [p(*q) for q in v.outline.value]
        if v.kind == "canopy":
            c.setDash(2, 1)  # 庇のライン（破線）
            _poly(c, pts)
            c.setDash()
            _text(c, pts[0][0], pts[0][1] - 4, "庇（破線）", 2.5)
        else:
            _broken(c, pts)  # 塔屋（屋上の上の形を破線で）
            _text(c, pts[0][0] + 1, pts[0][1] + 1, "塔屋", 2.5)
    for road in cfg.roads:
        _poly(c, [p(*q) for q in road.outline.value])
    _text(c, *p(18, -9), "前面道路 幅員 10.0m", 3, "center")
    _text(c, *p(18, -2), "歩道 3.0m", 2.5, "center")
    _text(c, *p(18, 15), "計画建物（5階建て）", 3, "center")
    # 寸法
    _dim_h(c, *[p(0, 0)[0], p(36, 0)[0]], p(0, 33)[1], _mm(36))
    _dim_v(c, p(-3, 0)[0], p(0, 0)[1], p(0, 30)[1], _mm(30))
    _dim_h(c, p(4, 0)[0], p(32, 0)[0], p(0, 27)[1], _mm(28))
    _dim_v(c, p(34, 0)[0], p(0, 6)[1], p(0, 24)[1], _mm(18))
    _dim_h(c, p(0, 0)[0], p(4, 0)[0], p(0, 3)[1], _mm(4))
    _dim_v(c, p(2, 0)[0], p(0, 0)[1], p(0, 6)[1], _mm(6))
    # 方位（真北は上）
    nx, ny = 330, 230
    _poly(c, [(nx, ny + 12), (nx - 4, ny), (nx + 4, ny)])
    _text(c, nx, ny + 14, "N", 4, "center")
    # 敷地求積表
    tx, ty = 250, 230
    _text(c, tx, ty + 10, "敷地求積表", 3.5)
    _text(c, tx, ty + 4, "36.000 × 30.000 = 1,080.00㎡", 3)
    _text(c, tx, ty - 2, "敷地面積 1,080.00㎡", 3)
    _title_block(c, "A-11", "配置図", "1/200")
    c.showPage()
    c.save()


def _elevation(c, cfg, x0, gl, s, span, facades_edge, depth_label):
    """立面図の中身（表示の向きで描く）。span = (図面の左の世界座標, 右)、x0 は紙の左。"""
    b = cfg.building
    height = b.height.value
    parapet = next(r.parapet_top.value for r in cfg.roofs if r.on == "body")
    left, right = span

    def X(u):
        return x0 + (u - left) * s

    def Z(z):
        return gl + z * s

    c.setLineWidth(0.5)
    c.line(X(left) - 20, Z(0), X(right) + 20, Z(0))  # GL
    _text(c, X(left) - 20, Z(0) + 1, "GL±0", 2.5)
    c.rect(X(left), Z(0), (right - left) * s, parapet * s)  # 本体（パラペットまで）
    c.setLineWidth(0.18)
    c.line(X(left), Z(height), X(right), Z(height))  # 軒（屋上の床）
    for f in b.facades:
        if f.edge != facades_edge:
            continue
        a0, a1 = f.along.value
        z0, z1 = f.z.value
        c.rect(X(left + a0), Z(z0), (a1 - a0) * s, (z1 - z0) * s)
        if f.panes:
            for k in range(1, f.panes):
                u = left + a0 + (a1 - a0) * k / f.panes
                c.line(X(u), Z(z0), X(u), Z(z1))
    # 高さの記号（文字を枠で囲む）
    lx = X(right) + 6
    for z, label in ((parapet, "パラペット天端"), (height, "RFL")):
        c.line(X(right), Z(z), lx + 30, Z(z))
        bw = _boxed(c, lx, Z(z) + 0.6, label)
        _text(c, lx + bw + 2, Z(z) + 0.8, f"+{_mm(z)}", 2.5)
    _dim_v(c, X(left) - 8, Z(0), Z(height), _mm(height))
    _dim_h(c, X(left), X(right), Z(0) - 8, _mm(right - left))
    _text(c, X(left), Z(0) - 16, depth_label, 2.5)


def south_elevation(cfg, path: Path) -> None:
    """A-21 南立面図 1/200。紙は縦（297 x 420）で /Rotate 90、中身を回して描く（表示は横長の A3）。

    reportlab の pagesize は表示の大きさで、回転があると MediaBox を縦横入れ替えて書く。
    描く座標は MediaBox（縦の紙）なので、表示の (X, Y) を紙の (297 - Y, X) に回して描く。
    """
    c = _canvas(path, size=A3, rotation=90)
    c.translate(A3[1], 0)
    c.rotate(90)  # ここから表示の向き（420 x 297）で描く
    s = 1000 / 200
    _elevation(c, cfg, 90, 70, s, (4, 32), 0, "南面（道路側）")
    ph = next(v for v in cfg.volumes if v.kind == "penthouse")
    roof = next(r for r in cfg.roofs if r.on == ph.name)
    xs = [q[0] for q in ph.outline.value]
    c.rect(
        90 + (min(xs) - 4) * s,
        70 + ph.bottom.value * s,
        (max(xs) - min(xs)) * s,
        (roof.parapet_top.value - ph.bottom.value) * s,
    )
    lx = 90 + 28 * s + 6
    z = roof.parapet_top.value
    c.line(90 + (max(xs) - 4) * s, 70 + z * s, lx + 30, 70 + z * s)
    bw = _boxed(c, lx, 70 + z * s + 0.6, "最高高さ")
    _text(c, lx + bw + 2, 70 + z * s + 0.8, f"+{_mm(z)}", 2.5)
    can = next(v for v in cfg.volumes if v.kind == "canopy")
    cx = [q[0] for q in can.outline.value]
    c.rect(
        90 + (min(cx) - 4) * s,
        70 + can.bottom.value * s,
        (max(cx) - min(cx)) * s,
        (can.top.value - can.bottom.value) * s,
        fill=0,
    )
    _text(c, 90 + (min(cx) - 4) * s, 70 + can.top.value * s + 1, "庇", 2.5)
    _title_block(c, "A-21", "南立面図", "1/200")
    c.showPage()
    c.save()


def east_elevation(cfg, path: Path) -> None:
    """A-22 東立面図 1/200。横は世界座標の y（南が左）。"""
    c = _canvas(path)
    _elevation(c, cfg, 120, 70, 1000 / 200, (6, 24), 1, "東面")
    _title_block(c, "A-22", "東立面図", "1/200")
    c.showPage()
    c.save()


def section(cfg, path: Path) -> None:
    """A-31 断面図 1/200。注記に矩計詳細の別の縮尺（S=1/50）がある。"""
    c = _canvas(path)
    s = 1000 / 200
    x0, gl = 100, 60
    b = cfg.building
    width = 18
    parapet = next(r.parapet_top.value for r in cfg.roofs if r.on == "body")
    c.setLineWidth(0.5)
    c.line(x0 - 20, gl, x0 + width * s + 60, gl)
    c.rect(x0, gl, width * s, parapet * s)
    c.setLineWidth(0.18)
    floor_h = 3.9
    for k in range(b.floors.value):
        z = k * floor_h
        c.line(x0, gl + z * s, x0 + width * s, gl + z * s)
        _text(c, x0 + width * s + 4, gl + z * s + 0.8, f"{k + 1}FL +{_mm(z)}", 2.5)
    h = b.height.value
    c.line(x0, gl + h * s, x0 + width * s, gl + h * s)
    _boxed(c, x0 + width * s + 4, gl + h * s + 0.6, "RFL")
    _text(c, x0 + width * s + 16, gl + h * s + 0.8, f"+{_mm(h)}（最高の軒）", 2.5)
    _text(c, x0 + width * s + 4, gl + parapet * s + 0.8, f"パラペット天端 +{_mm(parapet)}", 2.5)
    ph = next(v for v in cfg.volumes if v.kind == "penthouse")
    roof = next(r for r in cfg.roofs if r.on == ph.name)
    ys = [q[1] for q in ph.outline.value]
    c.rect(
        x0 + (min(ys) - 6) * s,
        gl + ph.bottom.value * s,
        (max(ys) - min(ys)) * s,
        (roof.parapet_top.value - ph.bottom.value) * s,
    )
    _text(
        c,
        x0 + (min(ys) - 6) * s,
        gl + roof.parapet_top.value * s + 1,
        f"塔屋 パラペット天端 +{_mm(roof.parapet_top.value)}",
        2.5,
    )
    _dim_v(c, x0 - 8, gl, gl + h * s, _mm(h))
    _text(c, 40, 250, "注記: 外壁まわりは矩計詳細 S=1/50（A-41）による", 3)
    _title_block(c, "A-31", "断面図", "1/200")
    c.showPage()
    c.save()


def text_pdf(path: Path, number: str, title: str, lines: list[str]) -> None:
    c = _canvas(path, size=(210, 297))
    _text(c, 20, 270, title, 6)
    _text(c, 20, 262, f"{number}　{FICTION}。実在の土地・建物・人とは関係ありません", 3)
    for k, ln in enumerate(lines):
        _text(c, 25, 245 - 9 * k, ln, 4)
    c.showPage()
    c.save()


MINUTES = """# 打合せ記録 2026-12-02（基本計画）

見本（架空の物件）。

- 出席: 施主の担当、設計の担当、パースの担当（いずれも架空）
- 見せ方: 色・素材はまだ決めないので白模型で。目の高さ（道路の向かい側）と鳥瞰
- 2〜5階の窓の高さは仮。実施設計で決める（M-11 を根拠にするときは仮置きにする）
- 夜のパースは今回は不要
- 周りの建物は地図の目安でよい（仮置き）
"""


def main() -> None:
    safe_output()
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--out", type=Path, default=HERE / "documents")
    a = p.parse_args()
    pdfmetrics.registerFont(UnicodeCIDFont(FONT))
    cfg = load_config(HERE / "site.yaml").config
    out = a.out
    site_plan(cfg, out / "drawings" / "A-11.pdf")
    south_elevation(cfg, out / "drawings" / "A-21.pdf")
    east_elevation(cfg, out / "drawings" / "A-22.pdf")
    section(cfg, out / "drawings" / "A-31.pdf")
    text_pdf(
        out / "B-11.pdf",
        "B-11",
        "建築計画概要",
        [
            "建物の名前　白模型の事務所",
            "敷地面積　1,080.00㎡",
            "建ぺい率の上限　80%",
            "容積率の上限　400%",
            "高さの制限　31m",
            "階数　地上5階",
        ],
    )
    text_pdf(
        out / "R-11.pdf",
        "R-11",
        "登記事項（土地）全部事項の写し",
        [
            "所在　架空市 見本町 一丁目（架空）",
            "地目　宅地",
            "地積　1078.52㎡",
        ],
    )
    (out / "M-11.md").write_text(MINUTES, encoding="utf-8", newline="\n")
    print(f"見本の資料フォルダ: {out}")


if __name__ == "__main__":
    main()
