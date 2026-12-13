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
import math
import os
import re
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

import cv2
import numpy as np
from pdfplumber.utils import cluster_objects
from shapely import STRtree, unary_union
from shapely.geometry import LineString, Polygon
from shapely.geometry import box as shapely_box

from massing_render.fileio import write_text_atomic
from massing_render.imaging import write_rgb
from massing_render.pdf.doc import Page, PdfError, Segment, Slant, Word, find_scales
from massing_render.workdir import documents_folders, is_within, repository_root, workdir_root

log = logging.getLogger(__name__)

REPORT = "pdf.md"
JSON = "pdf.json"
ZOOM = "zoom.png"

#: 同じ高さ（位置）とみなす線のずれ [mm]
SAME_POS = 0.1
#: つながっているとみなす線のすき間 [mm]
JOIN_GAP = 0.2
#: 短い線の並びを破線とみなす: 1本の長さの上限・すき間の上限 [mm]・本数の下限
DASH_PIECE = 8.0
DASH_GAP = 4.0
DASH_COUNT = 3
#: 文字の枠とみなす: 線の長さのうち、文字の範囲（文字の高さだけ広げる）にかかる割合
FRAME_SHARE = 0.8
#: 拡大画像の長いほうの辺 [画素] と、拡大の上限 [画素/mm]
ZOOM_PIXELS = 2400
MAX_PX_PER_MM = 60.0
#: 範囲（--box）の辺の下限 [mm]。これより細い範囲には読む線も文字も入らない
MIN_BOX = 1.0
#: 目盛りの余白 [画素]
RULER = 56
#: ハッチングとみなす: 平行な線（向きの差 [度] まで）の、線と直角の向きの間隔の上限 [mm] と本数の下限
HATCH_ANGLE = 0.5
HATCH_PITCH = 3.0
HATCH_COUNT = 5

#: 数の候補: 符号（- − － + ±）と、カンマや小数点を含む数字の並び。前に数字・小数点・カンマがあれば数の途中
NUMBER_RE = re.compile(r"(?<![\d.,])([-+\u2212\uff0d\u00b1]?)(\d[\d,]*(?:\.\d+)?)")
#: カンマを使うなら3桁ずつ
GROUPED_RE = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
#: 階の名前（2FL・3F・5階）。この数は数として拾わない
FLOOR_RE = re.compile(r"\s*(?:F|FL|階)(?![A-Za-z])")


class PdfReadError(Exception):
    """読めない（PDF が壊れている・ページがない・出力先が使えない）。"""


@dataclass
class Line:
    """縦か横の線。座標は紙の mm。"""

    no: str
    orient: str
    pos: float
    start: float
    end: float
    dashed: bool = False
    #: 文字の枠の線かもしれないとき、その文字
    frame_of: str | None = None
    #: 塗った細い四角形の真ん中にした線なら、その幅 [mm]（太い線か、細い壁の塗り）。ふつうの線は 0
    width: float = 0.0

    @property
    def length(self) -> float:
        return self.end - self.start

    def pos_m(self, scale: int) -> float:
        return self.pos * scale / 1000

    def length_m(self, scale: int) -> float:
        return self.length * scale / 1000

    def kind(self) -> str:
        return "破線" if self.dashed else "実線"


@dataclass
class SlantLine:
    """斜めの線。座標は紙の mm。端は左から右の順。"""

    no: str
    x0: float
    y0: float
    x1: float
    y1: float
    dashed: bool = False

    @property
    def length(self) -> float:
        return math.hypot(self.x1 - self.x0, self.y1 - self.y0)

    @property
    def angle(self) -> float:
        """x の向きから左回りの角度 [度]（0 以上 180 未満）。"""
        return math.degrees(math.atan2(self.y1 - self.y0, self.x1 - self.x0)) % 180

    def length_m(self, scale: int) -> float:
        return self.length * scale / 1000

    def kind(self) -> str:
        return "破線" if self.dashed else "実線"


@dataclass
class Hatch:
    """ハッチング（短い平行な斜めの線の並び）。斜めの線の表には入れず、1つにまとめる。座標は紙の mm。"""

    no: str
    #: 線の向き [度]（x の向きから左回り、0 以上 180 未満）
    angle: float
    count: int
    #: 線と直角の向きの間隔（真ん中の値）[mm]
    pitch: float
    x0: float
    y0: float
    x1: float
    y1: float


@dataclass
class TextItem:
    """文字。座標は紙の mm（x0 は左端、x・y は真ん中）。"""

    text: str
    x0: float
    x: float
    y: float
    number: float | None


@dataclass
class PdfResult:
    path: Path
    page: int
    pages: int
    size: tuple[float, float]
    box: tuple[float, float, float, float]
    #: 表示の向きから時計回りに回した角度
    turned: int
    scale: int | None
    scales_found: list[int]
    lines: list[Line]
    words: list[TextItem]
    messages: list[str]
    out: Path
    zoom: Path
    report: Path
    json: Path
    #: 拡大画像の 1 mm の画素の数
    px_per_mm: float = 0.0
    files: list[Path] = field(default_factory=list)
    slants: list[SlantLine] = field(default_factory=list)
    hatches: list[Hatch] = field(default_factory=list)

    def to_pixel(self, x: float, y: float) -> tuple[int, int]:
        """紙の mm → 拡大画像の画素。"""
        x0, _, _, y1 = self.box
        return (
            round(RULER + (x - x0) * self.px_per_mm),
            round(RULER + (y1 - y) * self.px_per_mm),
        )


def default_out(path: Path, page: int) -> Path:
    """既定の出力先（作業フォルダの ``pdf/<ファイル名>_<8桁>_p<ページ>/``）。

    8桁は PDF の絶対パスの SHA-1 の頭。別の物件の同じ名前の図面（どちらも A-21.pdf）を同じ所に書かず、
    同じ図面なら読み直すたびに同じ所に書く（ADR 0010 の 30）。
    """
    path = Path(path)
    key = os.path.normcase(os.path.abspath(path.expanduser().resolve()))
    digest = hashlib.sha1(key.encode("utf-8"), usedforsecurity=False).hexdigest()[:8]
    return workdir_root() / "pdf" / f"{path.stem}_{digest}_p{page}"


# --- 線をまとめる ----------------------------------------------------------------------------


def _join(segs: list[Segment]) -> list[Segment]:
    """同じ位置の線のうち、つながった線を1本に。"""
    out: list[Segment] = []
    for s in sorted(segs, key=lambda s: s.start):
        if out and s.start <= out[-1].end + JOIN_GAP:
            out[-1].end = max(out[-1].end, s.end)
            out[-1].width = max(out[-1].width, s.width)
        else:
            out.append(Segment(s.orient, s.pos, s.start, s.end, s.dashed, s.width))
    return out


def _dash_runs(pieces: list[Segment]) -> list[Segment]:
    """短い線の並び（CAD が破線を線の並びで書き出したもの）を、1本の破線にまとめる。"""
    out: list[Segment] = []
    run: list[Segment] = []

    def flush() -> None:
        if len(run) >= DASH_COUNT:
            out.append(Segment(run[0].orient, run[0].pos, run[0].start, run[-1].end, True))
        else:
            out.extend(run)
        run.clear()

    for p in pieces:
        short = p.end - p.start <= DASH_PIECE
        if short and run and p.start - run[-1].end <= DASH_GAP:
            run.append(p)
            continue
        flush()
        if short:
            run.append(p)
        else:
            out.append(p)
    flush()
    return out


def _cluster[T](items: list[T], key: Callable[[T], float], tolerance: float) -> list[list[T]]:
    """値の近いものをまとめる（pdfplumber の cluster_objects。型の宣言が辞書向けなので、ここで包む）。"""
    return cluster_objects(items, key, tolerance)  # type: ignore[type-var]


def _merge(segs: list[Segment]) -> list[Segment]:
    merged: list[Segment] = []
    for orient in ("h", "v"):
        same = [s for s in segs if s.orient == orient]
        for group in _cluster(same, lambda s: s.pos, SAME_POS):
            pos = float(np.mean([s.pos for s in group]))
            for s in group:
                s.pos = pos
            solid = _dash_runs(_join([s for s in group if not s.dashed]))
            dashed = _join([s for s in group if s.dashed])
            merged += sorted(solid + dashed, key=lambda s: s.start)
    return merged


def _angle(s: Slant) -> float:
    """x の向きから左回りの角度 [度]（0 以上 180 未満）。"""
    return math.degrees(math.atan2(s.y1 - s.y0, s.x1 - s.x0)) % 180


def _merge_slants(slants: list[Slant]) -> list[Slant]:
    """同じ直線の上で、つながった斜めの線を1本に（CAD は1本の線を分けて書き出す）。

    向き（0.1 度まで）で分け、直線までの距離（SAME_POS まで）で分けてから、直線に沿ってつなぐ。
    """
    merged: list[Slant] = []
    for dashed in (False, True):
        same = [s for s in slants if s.dashed == dashed]
        for by_angle in _cluster(same, _angle, 0.1):
            t = math.radians(float(np.mean([_angle(s) for s in by_angle])))
            u = (math.cos(t), math.sin(t))
            offset = {id(s): -s.x0 * u[1] + s.y0 * u[0] for s in by_angle}

            def by_offset(s: Slant, o: dict[int, float] = offset) -> float:
                return o[id(s)]

            for line in _cluster(by_angle, by_offset, SAME_POS):
                merged += _join_along(line, u, dashed)
    return merged


def _join_along(line: list[Slant], u: tuple[float, float], dashed: bool) -> list[Slant]:
    """1本の直線の上の線を、直線に沿った位置で並べ、すき間が JOIN_GAP までならつなぐ。"""

    def along(p: tuple[float, float]) -> float:
        return p[0] * u[0] + p[1] * u[1]

    spans = sorted(
        (sorted([(s.x0, s.y0), (s.x1, s.y1)], key=along) for s in line),
        key=lambda ab: along(ab[0]),
    )
    out: list[Slant] = []
    a, b = spans[0]
    for c, d in spans[1:]:
        if along(c) <= along(b) + JOIN_GAP:
            if along(d) > along(b):
                b = d
        else:
            out.append(_slant((a, b), dashed))
            a, b = c, d
    out.append(_slant((a, b), dashed))
    return out


def _hatches(slants: list[Slant]) -> tuple[list[Slant], list[list[Slant]]]:
    """ハッチングを取り出す。返す値は（残りの斜めの線, ハッチングごとの線）。

    実線で、向きが HATCH_ANGLE までそろった線を、両側に HATCH_PITCH の半分ずつ太らせて（端は伸ばさない）
    重ね（shapely の unary_union）、つながった形ごとに HATCH_COUNT 本以上あればハッチングとする。
    線と直角の向きに HATCH_PITCH まで近く、線に沿った向きで重なる線どうしがつながる。
    同じ向きのハッチングでも、離れた2つの壁は別になる。
    """
    found: list[list[Slant]] = []
    for group in _cluster([s for s in slants if not s.dashed], _angle, HATCH_ANGLE):
        if len(group) < HATCH_COUNT:
            continue
        lines = [LineString([(s.x0, s.y0), (s.x1, s.y1)]) for s in group]
        merged = unary_union([ln.buffer(HATCH_PITCH / 2, cap_style="flat") for ln in lines])
        areas = list(getattr(merged, "geoms", [merged]))
        members: list[list[Slant]] = [[] for _ in areas]
        tree = STRtree(areas)
        for s, ln in zip(group, lines, strict=True):
            mid = ln.interpolate(0.5, normalized=True)
            members[int(tree.query(mid, predicate="intersects")[0])].append(s)
        found += [m for m in members if len(m) >= HATCH_COUNT]
    taken = {id(s) for h in found for s in h}
    return [s for s in slants if id(s) not in taken], found


def _hatch(no: str, lines: list[Slant]) -> Hatch:
    angle = float(np.mean([_angle(s) for s in lines]))
    t = math.radians(angle)
    off = sorted(-s.x0 * math.sin(t) + s.y0 * math.cos(t) for s in lines)
    xs = [x for s in lines for x in (s.x0, s.x1)]
    ys = [y for s in lines for y in (s.y0, s.y1)]
    return Hatch(
        no, angle, len(lines), float(np.median(np.diff(off))), min(xs), min(ys), max(xs), max(ys)
    )


def _slant(ends: Sequence[tuple[float, float]], dashed: bool) -> Slant:
    (x0, y0), (x1, y1) = sorted(ends)
    return Slant(x0, y0, x1, y1, dashed)


def _clip_slants(slants: list[Slant], box: tuple[float, float, float, float]) -> list[Slant]:
    """範囲の中の部分（shapely で切る）。"""
    area = shapely_box(*box)
    out = []
    for s in slants:
        part = LineString([(s.x0, s.y0), (s.x1, s.y1)]).intersection(area)
        if isinstance(part, LineString) and part.length > 1e-6:
            out.append(_slant([(float(p[0]), float(p[1])) for p in part.coords], s.dashed))
    return out


def _clip(segs: list[Segment], box: tuple[float, float, float, float]) -> list[Segment]:
    x0, y0, x1, y1 = box
    out = []
    for s in segs:
        lo, hi, (a, b) = (y0, y1, (x0, x1)) if s.orient == "h" else (x0, x1, (y0, y1))
        if not lo - 1e-6 <= s.pos <= hi + 1e-6:
            continue
        start, end = max(s.start, a), min(s.end, b)
        if end - start > 1e-6:
            out.append(Segment(s.orient, s.pos, start, end, s.dashed, s.width))
    return out


def frames_of(
    segs: Sequence[Segment],
    words: Sequence[Word],
    rects: Sequence[tuple[float, float, float, float]] = (),
) -> list[str | None]:
    """線ごとに、文字を囲む枠の線らしければその文字（なければ None）。

    1. 線を辺に持つ四角形のうち、文字をぴったり囲むもの（はみ出しが文字の高さの2倍まで）が
       あれば、いちばん小さい四角形の中の文字。並んだ枠の辺が隣の文字に近くても取り違えない
    2. 四角形でなければ（線をばらばらに引いた枠）、線にいちばん近い文字

    文字と四角形は shapely の STRtree（空間の索引）に入れ、線の近くの候補だけを確かめる。
    線ごとに全部を見ると O(線×文字) で、文字の多い図面で何十秒もかかるため（ADR 0010 の 31）。
    候補は元の並びの順に見るので、同じ近さなら前の文字を取る（全部を見たときと同じ答え）。
    """
    finder = _Frames(words, rects)
    return [finder.find(s) for s in segs]


def _text_height(w: Word) -> float:
    """文字の高さ（縦書きでも小さいほうの辺）。"""
    return min(w.x1 - w.x0, w.y1 - w.y0)


def _box_of(x0: float, y0: float, x1: float, y1: float, pad: float = 0.0) -> Polygon:
    return shapely_box(x0 - pad, y0 - pad, x1 + pad, y1 + pad)


class _Frames:
    """枠の文字を探す。文字と四角形の索引を1回だけ作る。"""

    def __init__(
        self, words: Sequence[Word], rects: Sequence[tuple[float, float, float, float]]
    ) -> None:
        self.words = list(words)
        self.rects = list(rects)
        self.word_tree = STRtree([_box_of(w.x0, w.y0, w.x1, w.y1) for w in self.words])
        self.rect_tree = STRtree([_box_of(*r) for r in self.rects])
        #: 文字の高さのいちばん大きいもの。線から文字を探す範囲（文字の高さまで）に使う
        self.max_th = max((_text_height(w) for w in self.words), default=0.0)

    def _near(self, tree: STRtree, area: Polygon) -> list[int]:
        """area と外接する箱が重なるものの番号（元の並びの順）。"""
        return sorted(int(i) for i in tree.query(area))

    def find(self, s: Segment) -> str | None:
        return self._by_rect(s) or self._by_line(s)

    def _seg_box(self, s: Segment, pad: float) -> Polygon:
        if s.orient == "h":
            return _box_of(s.start, s.pos, s.end, s.pos, pad)
        return _box_of(s.pos, s.start, s.pos, s.end, pad)

    def _by_rect(self, s: Segment) -> str | None:
        best: tuple[float, str] | None = None
        # 辺に乗る四角形は、線を SAME_POS・JOIN_GAP だけ広げた箱と必ず重なる
        for ri in self._near(self.rect_tree, self._seg_box(s, max(SAME_POS, JOIN_GAP))):
            rx0, ry0, rx1, ry1 = self.rects[ri]
            if s.orient == "h":
                on_edge = min(abs(s.pos - ry0), abs(s.pos - ry1)) <= SAME_POS
                lo, hi = rx0, rx1
            else:
                on_edge = min(abs(s.pos - rx0), abs(s.pos - rx1)) <= SAME_POS
                lo, hi = ry0, ry1
            if not on_edge or s.start < lo - JOIN_GAP or s.end > hi + JOIN_GAP:
                continue
            if s.end - s.start < FRAME_SHARE * (hi - lo):
                continue
            area = (rx1 - rx0) * (ry1 - ry0)
            # ぴったり囲まれる文字は、四角形を SAME_POS だけ広げた箱の中にある
            for wi in self._near(self.word_tree, _box_of(rx0, ry0, rx1, ry1, SAME_POS)):
                w = self.words[wi]
                m = 2 * _text_height(w)
                tight = (
                    -SAME_POS <= w.x0 - rx0 <= m
                    and -SAME_POS <= rx1 - w.x1 <= m
                    and -SAME_POS <= w.y0 - ry0 <= m
                    and -SAME_POS <= ry1 - w.y1 <= m
                )
                if tight and (best is None or area < best[0]):
                    best = (area, w.text)
        return best[1] if best else None

    def _by_line(self, s: Segment) -> str | None:
        best: tuple[float, str] | None = None
        # 拾う文字は線から文字の高さ以内にあるので、線をいちばん高い文字の分だけ広げた箱と重なる
        for wi in self._near(self.word_tree, self._seg_box(s, self.max_th)):
            w = self.words[wi]
            th = _text_height(w)
            if s.orient == "h":
                a, b = w.y0, w.y1
                lo, hi = w.x0 - th, w.x1 + th
            else:
                a, b = w.x0, w.x1
                lo, hi = w.y0 - th, w.y1 + th
            gap = max(a - s.pos, s.pos - b, 0.0)  # 線から文字までの距離（文字の中なら 0）
            overlap = min(s.end, hi) - max(s.start, lo)
            fits = gap <= th and overlap >= FRAME_SHARE * (s.end - s.start)
            if fits and (best is None or gap < best[0]):
                best = (gap, w.text)
        return best[1] if best else None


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


def _zoom_image(page: Page, r: PdfResult) -> np.ndarray:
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


def _report(r: PdfResult, scale_note: str) -> str:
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
            row += f" {sl.kind()} |"
            lines.append(row)
    if r.hatches:
        lines += [
            "",
            "## ハッチング",
            "",
            f"平行な短い線の並び（間隔 {HATCH_PITCH:g} mm まで・{HATCH_COUNT} 本以上）を1つにまとめ、"
            "斜めの線の表には入れていません。断面の壁・地面などの塗りの模様です。",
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
    segs = _merge(pg.segments())
    all_slants = _merge_slants(pg.slants())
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
    inside = _clip(segs, box)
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
    rest, hatched = _hatches(_clip_slants(all_slants, box))
    slants = [
        SlantLine(f"D{i}", s.x0, s.y0, s.x1, s.y1, s.dashed)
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
    write_rgb(r.zoom, _zoom_image(pg, r))
    write_text_atomic(r.report, _report(r, scale_note))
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
