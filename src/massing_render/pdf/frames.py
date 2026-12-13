"""pdf の、文字を囲む枠の線を見分ける（枠の線を屋上の高さと読み違えないため）。"""

from __future__ import annotations

from collections.abc import Sequence

from shapely import STRtree
from shapely.geometry import Polygon
from shapely.geometry import box as shapely_box

from massing_render.pdf.doc import Segment, Word
from massing_render.pdf.lines import JOIN_GAP, SAME_POS

#: 文字の枠とみなす: 線の長さのうち、文字の範囲（文字の高さだけ広げる）にかかる割合
FRAME_SHARE = 0.8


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
