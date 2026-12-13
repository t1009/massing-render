"""checkback の書き込みの取り出し: 色の差から書き込みを1つずつ取り、下の部品を色分けの絵から引く。"""

from __future__ import annotations

import logging
import math
from pathlib import Path

import cv2
import numpy as np

from massing_render.checkback.align import ColorBox, Fit, differs, lab
from massing_render.checkback.result import CAUSES, CheckbackError, Note
from massing_render.imaging import read_rgb
from massing_render.render.named import INVALID, MAX_INVALID, decode_ids, invalid_ratio
from massing_render.render.outputs import MANIFEST, read_manifest

log = logging.getLogger(__name__)

# --- 書き込みの取り出し ---
#: 書き込みの色の差で、明るさにかける重み（明るさだけの差を拾わない）
L_WEIGHT = 0.15
#: 書き込みとみなす色の差（OpenCV の 8 ビットの Lab。a・b はほぼ CIE の単位）
NOTE_DIFF = 25.0
#: 濃い線につながっていれば書き込みに入れる、薄い色の差（BUG-003: 薄くなった所で書き込みが割れた）
NOTE_WEAK = 15.0
#: 元の絵の近くの色の幅を取る半径の最小 [画素]（縮小・JPEG・位置合わせのずれの分）
BOX_RADIUS = 3
#: ごみとして消す書き込みの画素の数（元の絵の画素の数に対する割合）
MIN_NOTE_AREA = 1e-4
#: 近い線を1つの書き込みにまとめる距離 = 元の絵の幅 / これ
GROUP_DIVISOR = 40
#: 囲みとみなす、囲んだ中の広さ（線の画素の数に対する倍率）
ENCLOSED_RATIO = 0.8
#: 囲まれた部品とみなす、部品の見えている画素のうち囲んだ中にある割合
ENCLOSED_PART = 0.5
#: 囲まれた部品がないとき、囲んだ中の部品として出す、中の広さに対する割合
INSIDE_SHARE = 0.05
#: 線の下の部品として出す、線の画素の数に対する割合
UNDER_SHARE = 0.02

#: 書き込みが占めてよい割合の上限（大きな塗り・枠は合わない扱い）
MAX_NOTE_SHARE = 0.15
#: 書き込みで説明できない違いの割合の上限（別の版の絵）
MAX_RESIDUAL = 0.01

# --- 書き込みと下の部品 ------------------------------------------------------------------------


def _odd(n: int) -> int:
    return max(1, n) | 1


def note_mask(fit: Fit, ref_lab: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """書き込みの画素。元の絵の拡大の分だけ、近くの色の幅を広げる。

    差が NOTE_DIFF を超える画素と、それにつながる NOTE_WEAK を超える画素（ヒステリシスのしきい値）。
    縁取りに重なった所や JPEG で薄くなった所で、線が途切れないようにする。(書き込みの画素, 濃い画素) を返す。
    """
    scale = math.sqrt(abs(np.linalg.det(fit.matrix[:, :2])))
    box = ColorBox.of(ref_lab, max(BOX_RADIUS, math.ceil(1.5 * scale)))
    d = box.outside(lab(fit.warped), L_WEIGHT)
    d[~fit.covered] = 0
    n, labels = cv2.connectedComponents((d > NOTE_WEAK).astype(np.uint8), connectivity=8)
    keep = np.zeros(n, bool)
    keep[np.unique(labels[d > NOTE_DIFF])] = True
    keep[0] = False
    return keep[labels], d > NOTE_DIFF


def _near(mask: np.ndarray) -> np.ndarray:
    """書き込みの線を、まとめる距離の分だけ太らせる。"""
    gap = _odd(mask.shape[1] // GROUP_DIVISOR)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (gap, gap))
    return cv2.dilate(mask.astype(np.uint8), kernel)


def _groups(mask: np.ndarray, strong: np.ndarray) -> list[np.ndarray]:
    """近い線を1つの書き込みにまとめ、ごみを（濃い）画素の数で消す。上から並べる。"""
    h, w = mask.shape
    n, labels = cv2.connectedComponents(_near(mask), connectivity=8)
    min_px = max(8, round(MIN_NOTE_AREA * w * h))
    found = []
    for i in range(1, n):
        pix = mask & (labels == i)
        count = int((pix & strong).sum())
        if count >= min_px:
            ys, xs = np.nonzero(pix)
            found.append((ys.min(), xs.min(), pix))
        elif count:
            log.info("小さな差 %d 画素をごみとして消しました", count)
    return [p for _, _, p in sorted(found, key=lambda t: (t[0], t[1]))]


def _inside(stroke: np.ndarray) -> np.ndarray:
    """線で囲まれた所（線の切れ目は少し閉じる）。"""
    m = stroke.astype(np.uint8) * 255
    k = _odd(stroke.shape[1] // 160)
    closed = cv2.morphologyEx(
        m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    )
    filled = cv2.copyMakeBorder(closed, 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0)
    cv2.floodFill(filled, None, (0, 0), 255)
    return filled[1:-1, 1:-1] == 0


def _part_counts(idx: np.ndarray, where: np.ndarray) -> np.ndarray:
    counts = np.bincount(idx[where], minlength=256)
    counts[0] = counts[INVALID] = 0
    return counts


def _ranked(counts: np.ndarray, total: int, share: float, parts: list[str]) -> list[str]:
    order = [int(i) for i in np.argsort(-counts, kind="stable") if counts[i] > 0]
    return [parts[i - 1] for i in order if counts[i] >= max(3, share * total) and i <= len(parts)]


def _enclosed(counts: np.ndarray, visible: np.ndarray, parts: list[str]) -> list[str]:
    """囲んだ中に、見えている画素の半分以上が入る部品（囲まれた割合の大きい順）。"""
    ratio = np.where(visible > 0, counts / np.maximum(visible, 1), 0.0)
    order = [int(i) for i in np.argsort(-ratio, kind="stable")]
    return [
        parts[i - 1]
        for i in order
        if 1 <= i <= len(parts) and counts[i] >= 3 and ratio[i] >= ENCLOSED_PART
    ]


def _nearest(idx: np.ndarray, stroke: np.ndarray, parts: list[str]) -> str | None:
    """線にいちばん近い部品（距離変換で、いちばん近い部品の画素を引く）。"""
    labelled = (idx > 0) & (idx != INVALID) & (idx <= len(parts))
    if not labelled.any():
        return None
    dist, lab = cv2.distanceTransformWithLabels(
        (~labelled).astype(np.uint8), cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL
    )
    lut = np.zeros(int(lab.max()) + 1, np.int32)
    lut[lab[labelled]] = idx[labelled]
    ys, xs = np.nonzero(stroke)
    k = int(np.argmin(dist[ys, xs]))
    return parts[lut[lab[ys[k], xs[k]]] - 1]


def _position(box: tuple[int, int, int, int], w: int, h: int) -> str:
    cx, cy = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
    hz = "左" if cx < w / 3 else "右" if cx >= 2 * w / 3 else ""
    vt = "上" if cy < h / 3 else "下" if cy >= 2 * h / 3 else ""
    return f"{(hz + vt) or '中央'}（x {cx}, y {cy}）"


def find_notes(
    mask: np.ndarray, strong: np.ndarray, idx: np.ndarray | None, parts: list[str] | None
) -> list[Note]:
    h, w = mask.shape
    visible = _part_counts(idx, np.ones_like(mask)) if idx is not None else None
    notes = []
    for no, stroke in enumerate(_groups(mask, strong), start=1):
        ys, xs = np.nonzero(stroke)
        box = (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max()))
        inside = _inside(stroke) & ~stroke
        enclosed = int(inside.sum()) >= ENCLOSED_RATIO * int(stroke.sum())
        note = Note(no, "囲み" if enclosed else "線", box, None, position=_position(box, w, h))
        if idx is not None and parts is not None and visible is not None:
            found = []
            if enclosed:
                counts = _part_counts(idx, inside)
                found = _enclosed(counts, visible, parts) or _ranked(
                    counts, int(inside.sum()), INSIDE_SHARE, parts
                )
            if not found:
                found = _ranked(_part_counts(idx, stroke), int(stroke.sum()), UNDER_SHARE, parts)
            note.parts = found
            if not found:
                note.nearest = _nearest(idx, stroke, parts)
        notes.append(note)
    return notes


def part_ids(
    render: Path, camera: str, shape: tuple[int, int]
) -> tuple[np.ndarray | None, list[str] | None, str | None]:
    """色分けの絵と部品の名前。引けなければ (None, None, 注意)。"""
    path = render / f"{camera}_ids.png"
    manifest = read_manifest(render)
    if not path.is_file():
        return (
            None,
            None,
            f"色分けの絵（{path.name}）がない版なので、下の部品を引けません。表にもそう書きます",
        )
    if manifest is None:
        return (
            None,
            None,
            f"書き出しの記録（{MANIFEST}）がないので、色分けの番号から部品の名前を引けません",
        )
    idx = decode_ids(read_rgb(path))
    if idx.shape != shape:
        return None, None, f"色分けの絵（{path.name}）の大きさが絵と違うので、下の部品を引けません"
    bad = invalid_ratio(idx)
    if bad > MAX_INVALID:
        return (
            None,
            None,
            f"色分けの絵（{path.name}）の色が戻らない（{bad:.1%}）ので、下の部品を引けません",
        )
    return idx, manifest.parts, None


def check_fit(fit: Fit, mask: np.ndarray, box: ColorBox, ref_path: Path) -> None:
    """合ったように見えても、書き込みが大きすぎる・書き込みでない違いが多いなら止める。"""
    n = int(fit.covered.sum())
    share = int(mask.sum()) / n
    if share > MAX_NOTE_SHARE:
        raise CheckbackError(
            f"書き込みが絵の大きな割合（{share:.0%}）を占めていて、下の部品を引けません。{CAUSES}"
        )
    residual = int((differs(fit.warped, box) & fit.covered & ~_near(mask).astype(bool)).sum()) / n
    log.info(
        "書き込みの割合 %.2f%%、書き込みで説明できない違い %.2f%%", 100 * share, 100 * residual
    )
    if residual > MAX_RESIDUAL:
        raise CheckbackError(
            f"{ref_path.name} と、書き込みでない所の違いが多い（{residual:.1%}）です。"
            f"別の版の絵に書き込んでいるかもしれません。{CAUSES}"
        )
