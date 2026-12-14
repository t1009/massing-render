"""pdf（図面から寸法を読む）: 指定した範囲の拡大画像（目盛りつき）と、範囲の中の文字・縦横の線の位置を出す。

- CAD から出したベクターの図面なら、線の位置は PDF の線の座標から取る（画像の目分量にしない）。
  拡大画像には線の番号を書き、表の線と絵の線を見分けられるようにする
- 縮尺が図面から1つに決まれば、位置と長さをメートルに直す。2つ以上（注記に別の縮尺）なら決めず、
  メートルの列を出さない。表題欄の縮尺を確かめて --scale で指定させる
- 横の線には文字を囲む枠の線も混ざる。線のかかる範囲が文字と重なる線に印を付ける
  （枠の線を屋上の高さと読み違えた例がある）
- 破線（庇・上の階の出のライン）は、破線の模様でも、短い線の並びでも、1本の破線として出す。
  見落とすと屋根を通り芯の大きさで小さく作る
- ページの回転（/Rotate）と、横倒しの図面（文字の向き）に対応する

座標は紙の mm（図面の向きで、左下が原点、y が上）。メートルは「紙の mm × 縮尺の分母 / 1000」で、
原点は紙の左下のまま（図面の原点に合わせるのは overlay）。
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
from dataclasses import asdict
from pathlib import Path

import numpy as np

from massing_render.fileio import write_text_atomic
from massing_render.imaging import write_rgb
from massing_render.pdf.doc import Page, PdfError, Slant, find_scales
from massing_render.pdf.frames import frames_of
from massing_render.pdf.lines import (
    clip_lines,
    clip_slants,
    find_hatches,
    hatch_offsets,
    merge_lines,
    merge_slants,
)
from massing_render.pdf.output import report_text, zoom_image
from massing_render.pdf.result import (
    JSON,
    REPORT,
    ZOOM,
    Hatch,
    Line,
    PdfResult,
    SlantLine,
    TextItem,
)
from massing_render.workdir import documents_folders, is_within, repository_root, workdir_root

__all__ = [
    "Hatch",
    "Line",
    "PdfReadError",
    "PdfResult",
    "SlantLine",
    "TextItem",
    "default_out",
    "read_pdf",
]

log = logging.getLogger(__name__)


#: 拡大画像の長いほうの辺 [画素] と、拡大の上限 [画素/mm]
ZOOM_PIXELS = 2400
MAX_PX_PER_MM = 60.0
#: 範囲（--box）の辺の下限 [mm]。これより細い範囲には読む線も文字も入らない
MIN_BOX = 1.0

#: 数の候補: 符号（- − － + ±）と、カンマや小数点を含む数字の並び。前に数字・小数点・カンマがあれば数の途中
NUMBER_RE = re.compile(r"(?<![\d.,])([-+\u2212\uff0d\u00b1]?)(\d[\d,]*(?:\.\d+)?)")
#: カンマを使うなら3桁ずつ
GROUPED_RE = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
#: 階の名前（2FL・3F・5階）。この数は数として拾わない
FLOOR_RE = re.compile(r"\s*(?:F|FL|階)(?![A-Za-z])")


class PdfReadError(Exception):
    """読めない（PDF が壊れている・ページがない・出力先が使えない）。"""


def default_out(path: Path, page: int) -> Path:
    """既定の出力先（作業フォルダの ``pdf/<ファイル名>_<8桁>_p<ページ>/``）。

    8桁は PDF の絶対パスの SHA-1 の頭。別の物件の同じ名前の図面（どちらも A-21.pdf）を同じ所に書かず、
    同じ図面なら読み直すたびに同じ所に書く（ADR 0010 の 30）。
    """
    path = Path(path)
    key = os.path.normcase(os.path.abspath(path.expanduser().resolve()))
    digest = hashlib.sha1(key.encode("utf-8"), usedforsecurity=False).hexdigest()[:8]
    return workdir_root() / "pdf" / f"{path.stem}_{digest}_p{page}"


def _hatch(no: str, lines: list[Slant]) -> Hatch:
    """ハッチングの行。本数と間隔は、線と直角の向きの位置で数える（開口で切れた線は1本。BUG-023）。"""
    angle, offsets = hatch_offsets(lines)
    xs = [x for s in lines for x in (s.x0, s.x1)]
    ys = [y for s in lines for y in (s.y0, s.y1)]
    pitch = float(np.median(np.diff(offsets)))
    ends = [(s.x0, s.y0, s.x1, s.y1) for s in lines]
    return Hatch(no, angle, len(offsets), pitch, min(xs), min(ys), max(xs), max(ys), ends)


def _number(text: str, scales: set[str]) -> float | None:
    """文字の数（寸法・高さ）。最初の、階の名前でない数。符号も読む（GL-1,500 → -1500、2FL+3,500 → 3500）。

    カンマが3桁ずつでない数（12,3456）は、読み違えないよう拾わない（BUG-010）。
    """
    if text in scales:
        return None
    for m in NUMBER_RE.finditer(text):
        sign, digits = m.groups()
        if FLOOR_RE.match(text, m.end()):
            continue  # 2FL・3F の 2・3
        if not GROUPED_RE.fullmatch(digits):
            return None
        v = float(digits.replace(",", ""))
        if sign in ("-", "\u2212", "\uff0d"):
            v = -v
        return int(v) if v.is_integer() else v
    return None


# --- 入口 ------------------------------------------------------------------------------------------


def _check_out(out: Path, path: Path) -> None:
    repo = repository_root()
    if repo is not None and is_within(out, repo):
        raise PdfReadError(f"出力先 {out} がリポジトリの中です")
    for folder in documents_folders(path):
        if is_within(out, folder):
            raise PdfReadError(
                f"出力先 {out} が資料のフォルダ（{folder}）の中です。資料のフォルダには書きません"
            )


def read_pdf(
    path: Path,
    page: int = 1,
    *,
    box: tuple[float, float, float, float] | None = None,
    scale: int | None = None,
    rotate: int | None = None,
    out: Path | None = None,
) -> PdfResult:
    """図面の1ページを読み、拡大画像・表（Markdown）・JSON を書く。"""
    path = Path(path)
    out = Path(out) if out is not None else default_out(path, page)
    _check_out(out, path)
    try:
        with Page(path, page) as pg:
            return _read(pg, box, scale, rotate, out)
    except PdfError as e:
        raise PdfReadError(str(e)) from e


def _read(
    pg: Page,
    box: tuple[float, float, float, float] | None,
    scale: int | None,
    rotate: int | None,
    out: Path,
) -> PdfResult:
    messages: list[str] = []
    if rotate is None:
        pg.turn = pg.text_turn()
        if pg.turn:
            messages.append(
                f"文字の向きから、図面が横倒しなので時計回りに {pg.turn} 度回して読みました。"
                "違うときは --rotate で指定してください"
            )
    else:
        pg.turn = rotate % 360
    size = pg.size
    if box is None:
        box = (0.0, 0.0, size[0], size[1])
    x0, y0, x1, y1 = box
    box = (
        max(0.0, min(x0, x1)),
        max(0.0, min(y0, y1)),
        min(size[0], max(x0, x1)),
        min(size[1], max(y0, y1)),
    )
    if box[2] - box[0] <= 0 or box[3] - box[1] <= 0:
        raise PdfReadError(
            f"範囲 {x0}, {y0}, {x1}, {y1} が紙（{size[0]:.0f} x {size[1]:.0f} mm）にかかりません"
        )
    if min(box[2] - box[0], box[3] - box[1]) < MIN_BOX:
        raise PdfReadError(
            f"範囲 {x0}, {y0}, {x1}, {y1} が細すぎます（紙にかかる所が "
            f"{box[2] - box[0]:.2f} x {box[3] - box[1]:.2f} mm）。幅も高さも {MIN_BOX:g} mm 以上にしてください"
        )

    # 縮尺は範囲でなくページ全体の文字から探す（表題欄は範囲の外にあることが多い）
    found = find_scales(pg.text_lines())
    if scale is not None:
        if found and scale not in found:
            messages.append(
                f"指定の縮尺 1/{scale} は図面にありません（図面の縮尺: "
                + "、".join(f"1/{n}" for n in found)
                + "）。表題欄を確かめてください"
            )
        scale_note = f"1/{scale}（指定）"
    elif len(found) == 1:
        scale = found[0]
        scale_note = f"1/{scale}（図面の文字から）"
    elif found:
        messages.append(
            "縮尺が2つ以上あります（" + "、".join(f"1/{n}" for n in found) + "）。注記の別の縮尺と"
            "取り違えないよう、決めずにメートルの列を出しません。表題欄の縮尺を確かめて --scale で指定してください"
        )
        scale_note = "決めていない（" + "、".join(f"1/{n}" for n in found) + "）"
    else:
        messages.append("図面に縮尺が見つかりません。メートルに直すには --scale で指定してください")
        scale_note = "決めていない（見つからない）"

    all_words = pg.words()
    rects = pg.rects()
    segs = merge_lines(pg.segments())
    all_slants = merge_slants(pg.slants())
    if not segs and not all_slants:
        messages.append(
            "ベクターの線がありません（スキャンの図面）。拡大画像の目盛りで読んだ値は目分量なので、"
            "根拠に「目分量」と書いて仮置きにしてください"
            if pg.has_images()
            else "このページに線がありません"
        )
    elif not all_words:
        messages.append(
            "このページに文字がありません。文字が線や塗りの形になった図面かもしれません"
            "（縮尺・寸法の文字は読めないので、縮尺は --scale で指定し、寸法は拡大画像で確かめてください）"
        )
    inside = clip_lines(segs, box)
    inside.sort(key=lambda s: (s.orient, -s.pos if s.orient == "h" else s.pos, s.start))
    frames = frames_of(inside, all_words, rects)
    lines, nh, nv = [], 0, 0
    for s, frame in zip(inside, frames, strict=True):
        if s.orient == "h":
            nh += 1
            no = f"H{nh}"
        else:
            nv += 1
            no = f"V{nv}"
        lines.append(Line(no, s.orient, s.pos, s.start, s.end, s.dashed, frame, s.width))
    rest, hatched = find_hatches(clip_slants(all_slants, box))
    slants = [
        SlantLine(f"D{i}", s.x0, s.y0, s.x1, s.y1, s.dashed, s.width)
        for i, s in enumerate(sorted(rest, key=lambda s: (-max(s.y0, s.y1), s.x0)), 1)
    ]
    hatches = [
        _hatch(f"HT{i}", h)
        for i, h in enumerate(
            sorted(hatched, key=lambda h: (-max(max(s.y0, s.y1) for s in h), min(s.x0 for s in h))),
            1,
        )
    ]
    scale_words = {w.text for w in all_words if find_scales([w.text])}
    words = [
        TextItem(w.text, w.x0, w.x, w.y, _number(w.text, scale_words))
        for w in all_words
        if box[0] <= w.x <= box[2] and box[1] <= w.y <= box[3]
    ]
    words.sort(key=lambda w: (-w.y, w.x))

    longest = max(box[2] - box[0], box[3] - box[1])
    out.mkdir(parents=True, exist_ok=True)
    r = PdfResult(
        path=pg.path,
        page=pg.number,
        pages=pg.count,
        size=size,
        box=box,
        turned=pg.turn,
        scale=scale,
        scales_found=found,
        lines=lines,
        words=words,
        messages=messages,
        out=out,
        zoom=out / ZOOM,
        report=out / REPORT,
        json=out / JSON,
        px_per_mm=min(MAX_PX_PER_MM, ZOOM_PIXELS / longest),
        slants=slants,
        hatches=hatches,
    )
    write_rgb(r.zoom, zoom_image(pg, r))
    write_text_atomic(r.report, report_text(r, scale_note))
    data = {
        "file": str(r.path),
        "page": r.page,
        "size_mm": list(r.size),
        "box_mm": list(r.box),
        "turned": r.turned,
        "scale": r.scale,
        "scales_found": r.scales_found,
        "lines": [asdict(ln) for ln in r.lines],
        "slants": [{**asdict(ln), "length": ln.length, "angle": ln.angle} for ln in r.slants],
        "hatches": [asdict(h) for h in r.hatches],
        "words": [asdict(w) for w in r.words],
        "messages": r.messages,
    }
    write_text_atomic(r.json, json.dumps(data, ensure_ascii=False, indent=1))
    r.files = [r.zoom, r.report, r.json]
    log.info(
        "%s %d ページ: 線 %d 本（斜め %d 本）、ハッチング %d か所、文字 %d 個",
        r.path.name,
        r.page,
        len(lines) + len(slants),
        len(slants),
        len(hatches),
        len(words),
    )
    return r
