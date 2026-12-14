"""pdf の書き出し: 目盛りと線の番号つきの拡大画像と、表（Markdown）。"""

from __future__ import annotations

import cv2
import numpy as np

from massing_render.pdf.doc import Page
from massing_render.pdf.lines import HATCH_COUNT, HATCH_PITCH
from massing_render.pdf.result import RULER, ZOOM, PdfResult

# --- 拡大画像 ------------------------------------------------------------------------------------


def _step(px_per_unit: float) -> float:
    """目盛りの間隔（画素で 80 以上になる、1・2・5 の倍数）。"""
    for k in range(-3, 6):
        for m in (1, 2, 5):
            step = m * 10**k
            if step * px_per_unit >= 80:
                return step
    return 10**6


def _fmt(v: float) -> str:
    return f"{v:.3f}".rstrip("0").rstrip(".") if abs(v) < 1000 else f"{v:.0f}"


def zoom_image(page: Page, r: PdfResult) -> np.ndarray:
    x0, y0, x1, y1 = r.box
    body = page.render(r.box, r.px_per_mm)
    h, w = body.shape[:2]
    img = np.full((h + RULER, w + RULER, 3), 255, np.uint8)
    img[RULER:, RULER:] = body
    # 目盛り。縮尺が決まればメートル、決まらなければ紙の mm
    unit = r.scale / 1000 if r.scale else 1.0
    step = _step(r.px_per_mm / unit)
    font, fs = cv2.FONT_HERSHEY_SIMPLEX, 0.42
    for axis in ("x", "y"):
        lo, hi = (x0, x1) if axis == "x" else (y0, y1)
        v = np.ceil(lo * unit / step) * step
        while v <= hi * unit + 1e-9:
            mm = v / unit
            px, py = r.to_pixel(mm, y1) if axis == "x" else r.to_pixel(x0, mm)
            if axis == "x":
                cv2.line(img, (px, RULER - 10), (px, RULER - 1), (0, 0, 0), 1)
                cv2.putText(img, _fmt(v), (px + 2, RULER - 14), font, fs, (0, 0, 0), 1, cv2.LINE_AA)
            else:
                cv2.line(img, (RULER - 10, py), (RULER - 1, py), (0, 0, 0), 1)
                cv2.putText(img, _fmt(v), (2, py - 3), font, fs, (0, 0, 0), 1, cv2.LINE_AA)
            v += step
    cv2.putText(img, "m" if r.scale else "mm", (4, 16), font, 0.5, (0, 0, 0), 1, cv2.LINE_AA)
    # 線の番号
    for ln in r.lines:
        mid = (ln.start + ln.end) / 2
        px, py = r.to_pixel(mid, ln.pos) if ln.orient == "h" else r.to_pixel(ln.pos, mid)
        color = (150, 150, 150) if ln.frame_of else (200, 0, 160) if ln.dashed else (0, 90, 220)
        cv2.putText(img, ln.no, (px + 3, py - 3), font, 0.5, color, 1, cv2.LINE_AA)
    for sl in r.slants:
        px, py = r.to_pixel((sl.x0 + sl.x1) / 2, (sl.y0 + sl.y1) / 2)
        color = (200, 0, 160) if sl.dashed else (0, 90, 220)
        cv2.putText(img, sl.no, (px + 3, py - 3), font, 0.5, color, 1, cv2.LINE_AA)
    for ht in r.hatches:
        px, py = r.to_pixel((ht.x0 + ht.x1) / 2, (ht.y0 + ht.y1) / 2)
        cv2.putText(img, ht.no, (px + 3, py - 3), font, 0.5, (150, 150, 150), 1, cv2.LINE_AA)
    return img


# --- 表 -------------------------------------------------------------------------------------------


def report_text(r: PdfResult, scale_note: str) -> str:
    x0, y0, x1, y1 = r.box
    lines = [
        "# 図面の読み取り（pdf）",
        "",
        f"- ファイル: {r.path.name}（{r.page} ページ / 全 {r.pages} ページ）",
        f"- 紙: {r.size[0]:.1f} x {r.size[1]:.1f} mm（図面の向き。左下が原点、y が上）"
        + (f"。表示の向きから時計回りに {r.turned} 度回した" if r.turned else ""),
        f"- 範囲: x {x0:.1f}〜{x1:.1f} mm、y {y0:.1f}〜{y1:.1f} mm",
        f"- 縮尺: {scale_note}",
        f"- 拡大画像: [{ZOOM}]({ZOOM})（線の番号つき。青は実線、紫は破線、灰色は文字の枠かもしれない線とハッチング）",
    ]
    lines += [f"- 注意: {m}" for m in r.messages]
    s = r.scale
    head = "| 番号 | 向き | 位置 [mm] | 始め [mm] | 終わり [mm] | 長さ [mm] |"
    rule = "| --- | --- | ---: | ---: | ---: | ---: |"
    if s:
        head += " 位置 [m] | 始め [m] | 終わり [m] | 長さ [m] |"
        rule += " ---: | ---: | ---: | ---: |"
    head += " 種類 | 注 |"
    rule += " --- | --- |"
    lines += ["", "## 線", "", head, rule]
    for ln in r.lines:
        row = (
            f"| {ln.no} | {'横' if ln.orient == 'h' else '縦'} | {ln.pos:.2f} | {ln.start:.2f} |"
            f" {ln.end:.2f} | {ln.length:.2f} |"
        )
        if s:
            row += (
                f" {ln.pos_m(s):.3f} | {ln.start * s / 1000:.3f} | {ln.end * s / 1000:.3f} |"
                f" {ln.length_m(s):.3f} |"
            )
        note = f"文字「{ln.frame_of}」の枠の線かもしれない" if ln.frame_of else ""
        if ln.width:
            note = (
                f"塗りの四角形（幅 {ln.width:.2f} mm）の真ん中。太い線ならこの位置、"
                f"細い壁の塗りなら両側の面は ±{ln.width / 2:.2f} mm" + (f"。{note}" if note else "")
            )
        if ln.dashed:
            note = "破線（庇・上の階の出などのライン。見落とさない）" + (
                f"。{note}" if note else ""
            )
        row += f" {ln.kind()} | {note} |"
        lines.append(row)
    if r.slants:
        head = "| 番号 | 始め x [mm] | 始め y [mm] | 終わり x [mm] | 終わり y [mm] | 長さ [mm] | 角度 [度] |"
        rule = "| --- | ---: | ---: | ---: | ---: | ---: | ---: |"
        if s:
            head += " 始め x [m] | 始め y [m] | 終わり x [m] | 終わり y [m] | 長さ [m] |"
            rule += " ---: | ---: | ---: | ---: | ---: |"
        head += " 種類 |"
        rule += " --- |"
        lines += ["", "## 斜めの線", "", "角度は x の向きから左回り。", "", head, rule]
        for sl in r.slants:
            row = (
                f"| {sl.no} | {sl.x0:.2f} | {sl.y0:.2f} | {sl.x1:.2f} | {sl.y1:.2f} |"
                f" {sl.length:.2f} | {sl.angle:.2f} |"
            )
            if s:
                row += "".join(f" {v * s / 1000:.3f} |" for v in (sl.x0, sl.y0, sl.x1, sl.y1))
                row += f" {sl.length_m(s):.3f} |"
            thick = f"（塗りの平行四辺形 幅 {sl.width:.2f} mm の真ん中）" if sl.width else ""
            row += f" {sl.kind()}{thick} |"
            lines.append(row)
    if r.hatches:
        lines += [
            "",
            "## ハッチング",
            "",
            f"間隔のそろった平行な線の並び（線どうしの距離 {HATCH_PITCH:g} mm まで・{HATCH_COUNT} 本以上）を"
            "1つにまとめ、斜めの線の表には入れていません。断面の壁・地面などの塗りの模様のほか、"
            "斜めに置いた階段の段のような、規則正しく並んだ線も入ります（線ごとの座標は pdf.json の hatches の lines）。",
            "",
            "| 番号 | 角度 [度] | 本数 | 間隔 [mm] | 範囲 x [mm] | 範囲 y [mm] |",
            "| --- | ---: | ---: | ---: | --- | --- |",
        ]
        lines += [
            f"| {h.no} | {h.angle:.2f} | {h.count} | {h.pitch:.2f} |"
            f" {h.x0:.2f}〜{h.x1:.2f} | {h.y0:.2f}〜{h.y1:.2f} |"
            for h in r.hatches
        ]
    head = "| 文字 | x [mm] | y [mm] |" + (" x [m] | y [m] |" if s else "") + " 数 |"
    rule = "| --- | ---: | ---: |" + (" ---: | ---: |" if s else "") + " ---: |"
    lines += ["", "## 文字", "", head, rule]
    for w in r.words:
        row = f"| {w.text.replace('|', '｜')} | {w.x:.2f} | {w.y:.2f} |"
        if s:
            row += f" {w.x * s / 1000:.3f} | {w.y * s / 1000:.3f} |"
        row += f" {'' if w.number is None else w.number} |"
        lines.append(row)
    return "\n".join(lines) + "\n"
