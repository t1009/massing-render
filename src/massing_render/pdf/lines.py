"""pdf の線をまとめる: つながった線を1本に、短い線の並びを破線に、平行な短い線の並びをハッチングに、範囲で切る。

座標は紙の mm（図面の向きで、左下が原点、y が上）。
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence

import numpy as np
from pdfplumber.utils import cluster_objects
from shapely import STRtree, unary_union
from shapely.geometry import LineString
from shapely.geometry import box as shapely_box

from massing_render.pdf.doc import Segment, Slant

#: 同じ高さ（位置）とみなす線のずれ [mm]
SAME_POS = 0.1
#: つながっているとみなす線のすき間 [mm]
JOIN_GAP = 0.2
#: 短い線の並びを破線とみなす: 1本の長さの上限・すき間の上限 [mm]・本数の下限
DASH_PIECE = 8.0
DASH_GAP = 4.0
DASH_COUNT = 3
#: ハッチングとみなす: 平行な線（向きの差 [度] まで）の、線どうしの距離の上限 [mm] と本数の下限
HATCH_ANGLE = 0.5
HATCH_PITCH = 3.0
HATCH_COUNT = 8
#: ハッチングとみなす間隔のそろい方: 間隔の HATCH_EVEN_SHARE 以上が、真ん中の値の ±HATCH_EVEN に入る
HATCH_EVEN = 0.25
HATCH_EVEN_SHARE = 0.8
#: 同じ幅とみなす差 [mm]
SAME_WIDTH = 0.01


def _join(segs: list[Segment]) -> list[Segment]:
    """同じ位置の線のうち、つながった線を1本に。幅の違う線（細い線と太い線）はつながない（BUG-022）。"""
    out: list[Segment] = []
    for same in _cluster(segs, lambda s: s.width, SAME_WIDTH):
        joined: list[Segment] = []
        for s in sorted(same, key=lambda s: s.start):
            if joined and s.start <= joined[-1].end + JOIN_GAP:
                joined[-1].end = max(joined[-1].end, s.end)
            else:
                joined.append(Segment(s.orient, s.pos, s.start, s.end, s.dashed, s.width))
        out += joined
    return sorted(out, key=lambda s: s.start)


def _dash_runs(pieces: list[Segment]) -> list[Segment]:
    """短い線の並び（CAD が破線を線の並びで書き出したもの）を、1本の破線にまとめる。"""
    out: list[Segment] = []
    run: list[Segment] = []

    def flush() -> None:
        if len(run) >= DASH_COUNT:
            width = max(p.width for p in run)
            out.append(Segment(run[0].orient, run[0].pos, run[0].start, run[-1].end, True, width))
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


def merge_lines(segs: list[Segment]) -> list[Segment]:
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


def slant_angle(s: Slant) -> float:
    """x の向きから左回りの角度 [度]（0 以上 180 未満）。"""
    return math.degrees(math.atan2(s.y1 - s.y0, s.x1 - s.x0)) % 180


def merge_slants(slants: list[Slant]) -> list[Slant]:
    """同じ直線の上で、つながった斜めの線を1本に（CAD は1本の線を分けて書き出す）。

    向き（0.1 度まで）で分け、直線までの距離（SAME_POS まで）で分けてから、直線に沿ってつなぐ。
    破線かどうかと幅（太い線の書き出し）が違う線はつながない。
    """
    merged: list[Slant] = []
    for dashed in (False, True):
        same = [s for s in slants if s.dashed == dashed]
        for by_width in _cluster(same, lambda s: s.width, SAME_WIDTH):
            for by_angle in _cluster(by_width, slant_angle, 0.1):
                t = math.radians(float(np.mean([slant_angle(s) for s in by_angle])))
                u = (math.cos(t), math.sin(t))
                offset = {id(s): -s.x0 * u[1] + s.y0 * u[0] for s in by_angle}

                def by_offset(s: Slant, o: dict[int, float] = offset) -> float:
                    return o[id(s)]

                for line in _cluster(by_angle, by_offset, SAME_POS):
                    merged += _join_along(line, u, dashed, by_width[0].width)
    return merged


def _join_along(
    line: list[Slant], u: tuple[float, float], dashed: bool, width: float
) -> list[Slant]:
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
            out.append(_slant((a, b), dashed, width))
            a, b = c, d
    out.append(_slant((a, b), dashed, width))
    return out


def find_hatches(slants: list[Slant]) -> tuple[list[Slant], list[list[Slant]]]:
    """ハッチングを取り出す。返す値は（残りの斜めの線, ハッチングごとの線）。

    1. 実線で、向きが HATCH_ANGLE までそろった線を、HATCH_PITCH の半分ずつ太らせて重ね
       （shapely の unary_union）、つながった形ごとに分ける。線どうしの距離が HATCH_PITCH までならつながる。
       端も丸く太らせるので、薄い壁の短い線のように、線に沿った向きで重ならない並びもつながる（BUG-020）
    2. その中の線の本数（線と直角の向きの位置の数。開口で切れた線は1本と数える）が HATCH_COUNT 以上で、
       間隔がそろっているもの（hatch_offsets）だけをハッチングにする。屋根の断面の層のような、
       間隔のそろわない平行な線や、道路に沿う数本の線は、表に残す（BUG-018）
    """
    found: list[list[Slant]] = []
    for group in _cluster([s for s in slants if not s.dashed], slant_angle, HATCH_ANGLE):
        if len(group) < HATCH_COUNT:
            continue
        lines = [LineString([(s.x0, s.y0), (s.x1, s.y1)]) for s in group]
        merged = unary_union([ln.buffer(HATCH_PITCH / 2) for ln in lines])
        areas = list(getattr(merged, "geoms", [merged]))
        members: list[list[Slant]] = [[] for _ in areas]
        tree = STRtree(areas)
        for s, ln in zip(group, lines, strict=True):
            hit = tree.query(ln.interpolate(0.5, normalized=True), predicate="intersects")
            if len(hit):  # 重ねた形から落ちたごく短い線は、ハッチングにしない（BUG-021）
                members[int(hit[0])].append(s)
        found += [m for m in members if _is_hatch(m)]
    taken = {id(s) for h in found for s in h}
    return [s for s in slants if id(s) not in taken], found


def hatch_offsets(lines: list[Slant]) -> tuple[float, list[float]]:
    """平行な線の向き [度] と、線と直角の向きの位置 [mm] の並び（同じ直線の上の線は1つにまとめる）。"""
    angle = float(np.mean([slant_angle(s) for s in lines]))
    t = math.radians(angle)
    off = [-s.x0 * math.sin(t) + s.y0 * math.cos(t) for s in lines]
    return angle, sorted(float(np.mean(c)) for c in _cluster(off, float, SAME_POS))


def _is_hatch(lines: list[Slant]) -> bool:
    _, offsets = hatch_offsets(lines)
    if len(offsets) < HATCH_COUNT:
        return False
    gaps = np.diff(offsets)
    mid = float(np.median(gaps))
    even = np.abs(gaps - mid) <= HATCH_EVEN * mid
    return bool(mid > 0 and even.mean() >= HATCH_EVEN_SHARE)


def _slant(ends: Sequence[tuple[float, float]], dashed: bool, width: float = 0.0) -> Slant:
    (x0, y0), (x1, y1) = sorted(ends)
    return Slant(x0, y0, x1, y1, dashed, width)


def clip_slants(slants: list[Slant], box: tuple[float, float, float, float]) -> list[Slant]:
    """範囲の中の部分（shapely で切る）。"""
    area = shapely_box(*box)
    out = []
    for s in slants:
        part = LineString([(s.x0, s.y0), (s.x1, s.y1)]).intersection(area)
        if isinstance(part, LineString) and part.length > 1e-6:
            ends = [(float(p[0]), float(p[1])) for p in part.coords]
            out.append(_slant(ends, s.dashed, s.width))
    return out


def clip_lines(segs: list[Segment], box: tuple[float, float, float, float]) -> list[Segment]:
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
