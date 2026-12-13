"""PDF のページを、図面の向きの mm で扱う（pdfplumber で文字と線、pypdfium2 で絵）。

座標の決め:

- 道具の中の座標は「図面の向き」の mm。紙の左下が原点で、x が右、y が上（図面の座標と同じ向き）
- PDF のページには回転（/Rotate）がある。pdfplumber の座標は回転を当てた「表示の向き」（左上が原点、y が下、pt）
- 表示の向きでも図面が横倒しのことがある（スキャンや貼り込み）。文字の向きから、さらに回す角度（turn）を決める
- pypdfium2 は /Rotate のページで絵の大きさを入れ替えず、端が切れる（5.15 で確かめた）。回転を 0 にして描き、
  NumPy で回して表示の向きにそろえる

落とし穴: PDF のライブラリが読み込みのときに非推奨の警告を出すと、警告をエラーにしたテストでは拡張の初期化の途中で
落ちる。読み込むときだけ警告を止める。
"""

from __future__ import annotations

import math
import re
import warnings
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

with warnings.catch_warnings():
    warnings.simplefilter("ignore")
    import pdfplumber
    import pypdfium2 as pdfium

#: 1 pt の mm
PT = 25.4 / 72


class PdfError(Exception):
    """PDF を読めない。"""


def _rot(turn: int, w: float, h: float) -> np.ndarray:
    """大きさ (w, h) の絵（左上が原点、y が下）を時計回りに turn 度回す 3×3 の行列。"""
    return {
        0: np.array([[1, 0, 0], [0, 1, 0], [0, 0, 1]], float),
        90: np.array([[0, -1, h], [1, 0, 0], [0, 0, 1]], float),
        180: np.array([[-1, 0, w], [0, -1, h], [0, 0, 1]], float),
        270: np.array([[0, 1, 0], [-1, 0, w], [0, 0, 1]], float),
    }[turn % 360]


def _turned_size(turn: int, w: float, h: float) -> tuple[float, float]:
    return (h, w) if turn % 180 else (w, h)


@dataclass
class Word:
    """文字のかたまり。座標は図面の向きの mm。"""

    text: str
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def x(self) -> float:
        return (self.x0 + self.x1) / 2

    @property
    def y(self) -> float:
        return (self.y0 + self.y1) / 2


@dataclass
class Segment:
    """縦か横の線分。座標は図面の向きの mm。"""

    orient: str  # "h" か "v"
    pos: float  # 横なら y、縦なら x
    start: float
    end: float
    dashed: bool


class Page:
    """1ページ。図面の向き（turn）を決めてから、文字・線・絵を図面の向きの mm で出す。"""

    def __init__(self, path: Path, number: int):
        self.path = Path(path)
        self.number = number
        try:
            self._plumber = pdfplumber.open(self.path)
            self._pdfium = pdfium.PdfDocument(str(self.path))
        except Exception as e:  # 壊れた PDF はライブラリごとに違う例外を出す
            self.close()
            raise PdfError(f"PDF を読めません: {self.path}（{e}）") from e
        self.count = len(self._plumber.pages)
        if not 1 <= number <= self.count:
            self.close()
            raise PdfError(
                f"{self.path.name} は {self.count} ページです（{number} ページはありません）"
            )
        self._p = self._plumber.pages[number - 1]
        self.rotation = int(self._p.rotation or 0) % 360
        # pdfplumber の座標と bbox は、もう /Rotate を当てた表示の向き。
        # pypdfium2 で描くときは回していない紙（_raw）に戻す
        x0, top0, x1, bottom0 = self._p.bbox
        self._origin = (x0, top0)
        self.display = (x1 - x0, bottom0 - top0)
        self._raw = _turned_size(self.rotation, *self.display)
        self.turn = 0

    def close(self) -> None:
        for attr in ("_plumber", "_pdfium"):
            obj = getattr(self, attr, None)
            if obj is not None:
                obj.close()

    def __enter__(self) -> Page:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # --- 向き ---------------------------------------------------------------------------

    @property
    def size(self) -> tuple[float, float]:
        """図面の向きの紙の大きさ [mm]。"""
        w, h = _turned_size(self.turn, *self.display)
        return w * PT, h * PT

    def _view(self) -> np.ndarray:
        """表示の向き（pt、y が下）→ 図面の向き（pt、y が下）。"""
        return _rot(self.turn, *self.display)

    def to_mm(self, x: float, top: float) -> tuple[float, float]:
        """表示の向きの pt → 図面の向きの mm（y が上）。"""
        vx, vt, _ = self._view() @ (x - self._origin[0], top - self._origin[1], 1.0)
        return vx * PT, self.size[1] - vt * PT

    def text_turn(self) -> int:
        """文字が読める向きにするため、表示の向きから時計回りに回す角度（文字の多数決）。"""
        votes: Counter[int] = Counter()
        for ch in self._p.chars:
            if not ch.get("text", "").strip():
                continue
            # pdfplumber の文字の行列は、ページの回転を当てた表示の向き（y が上）
            a, b = ch["matrix"][0], ch["matrix"][1]
            vx, vy = a, -b
            angle = math.degrees(math.atan2(vy, vx))  # 読む向き。0 = 右、90 = 下
            votes[round(-angle / 90) % 4 * 90] += 1
        return votes.most_common(1)[0][0] if votes else 0

    # --- 文字と線 ----------------------------------------------------------------------------

    def words(self) -> list[Word]:
        out = []
        for w in self._p.extract_words(keep_blank_chars=False, use_text_flow=False):
            pts = [self.to_mm(x, t) for x in (w["x0"], w["x1"]) for t in (w["top"], w["bottom"])]
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            out.append(Word(w["text"], min(xs), min(ys), max(xs), max(ys)))
        return out

    def text_lines(self) -> list[str]:
        """行ごとの文字（縮尺を探す）。横書きの行と、文字のかたまり。"""
        lines = [t["text"] for t in self._p.extract_text_lines(strip=True)]
        return lines + [w.text for w in self.words()]

    def segments(self) -> list[Segment]:
        out = []
        for e in self._p.edges:
            a = self.to_mm(e["x0"], e["top"])
            b = self.to_mm(e["x1"], e["bottom"])
            dashed = _is_dashed(e.get("dash"))
            if abs(a[1] - b[1]) < 0.05:
                out.append(
                    Segment("h", (a[1] + b[1]) / 2, min(a[0], b[0]), max(a[0], b[0]), dashed)
                )
            elif abs(a[0] - b[0]) < 0.05:
                out.append(
                    Segment("v", (a[0] + b[0]) / 2, min(a[1], b[1]), max(a[1], b[1]), dashed)
                )
        return out

    def rects(self) -> list[tuple[float, float, float, float]]:
        """四角形 (x0, y0, x1, y1) [mm]。文字の枠を、どの文字の枠か決めるのに使う。"""
        out = []
        for r in self._p.rects:
            pts = [self.to_mm(x, t) for x in (r["x0"], r["x1"]) for t in (r["top"], r["bottom"])]
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            out.append((min(xs), min(ys), max(xs), max(ys)))
        return out

    def has_images(self) -> bool:
        return bool(self._p.images)

    # --- 絵 --------------------------------------------------------------------------------

    def render(self, box: tuple[float, float, float, float], px_per_mm: float) -> np.ndarray:
        """図面の向きの範囲 (x0, y0, x1, y1) [mm] を描いた RGB の絵（上が y1）。"""
        x0, y0, x1, y1 = box
        h_view = self.size[1]
        # 図面の向きの mm（y が上）→ 図面の向きの pt（y が下）→ 回していない紙の pt（y が下）
        corners = [(x / PT, (h_view - y) / PT) for x in (x0, x1) for y in (y0, y1)]
        total = _rot(self.turn, *self.display) @ _rot(self.rotation, *self._raw)
        inv = np.linalg.inv(total)
        raw = [inv @ (cx, cy, 1.0) for cx, cy in corners]
        rx0, rx1 = min(p[0] for p in raw), max(p[0] for p in raw)
        rt0, rt1 = min(p[1] for p in raw), max(p[1] for p in raw)
        w, h = self._raw
        page = self._pdfium[self.number - 1]
        page.set_rotation(0)
        scale = px_per_mm * PT
        crop = (max(0.0, rx0), max(0.0, h - rt1), max(0.0, w - rx1), max(0.0, rt0))
        img = page.render(scale=scale, crop=crop).to_numpy()[..., :3]
        turns = (self.rotation + self.turn) // 90 % 4
        return np.ascontiguousarray(np.rot90(img, k=-turns))


def _is_dashed(dash: Any) -> bool:
    """pdfplumber の dash（(模様, 位相) か None）が破線か。"""
    if not dash:
        return False
    pattern = dash[0] if isinstance(dash, (list, tuple)) and dash else None
    return bool(pattern) and any(float(v) > 0 for v in pattern)


# --- 縮尺 ------------------------------------------------------------------------------------

#: 図面によくある縮尺の分母
COMMON_SCALES = (
    1,
    2,
    5,
    10,
    20,
    25,
    30,
    50,
    60,
    100,
    150,
    200,
    250,
    300,
    400,
    500,
    600,
    1000,
    1200,
    1500,
    2000,
    2500,
    3000,
    5000,
)
#: 「S=1/100」「1:200」「縮尺 1／50」。日付（2026/1/20）の途中は数字か / が前にあるので拾わない
SCALE_RE = re.compile(r"(?<![\d/／.])1\s*[/:：／]\s*(\d{1,4})(?![\d/／.])")


def find_scales(texts: list[str]) -> list[int]:
    """文字から縮尺の分母を探す（出てきた順、重なりなし）。"""
    found: list[int] = []
    for t in texts:
        for m in SCALE_RE.finditer(t):
            n = int(m.group(1))
            if n in COMMON_SCALES and n != 1 and n not in found:
                found.append(n)
    return found


def parse_scale(text: str) -> int:
    """「100」「1/100」「1:100」→ 100。読めなければ ValueError。"""
    m = re.fullmatch(r"\s*(?:1\s*[/:：／]\s*)?(\d{1,5})\s*", text)
    if not m or int(m.group(1)) < 2:
        raise ValueError(f"縮尺は 100 か 1/100 の形で書いてください: {text}")
    return int(m.group(1))
