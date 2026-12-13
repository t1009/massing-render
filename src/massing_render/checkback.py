"""checkback（指摘の読み取り）: 名前つきパースに手書きで書き込んで返された画像から、書き込みを1つずつ取り出し、
下の部品を表にする。

流れ:

1. どのカメラの絵かを決める。カメラごとに、元の絵（名前つきパース、なければ本番の絵）へ書き込みの画像を合わせ、
   差の少ないカメラを採る。合わせ方は、縦横比が同じなら伸ばし（白い余白は切り落とす）。伸ばして差が多いときだけ
   特徴点（SIFT と、回転・等倍の拡大縮小・平行移動だけの cv2.estimateAffinePartial2D）でも合わせ、
   差がはっきり少ないほうを採る。比べるのは、どちらも元の絵が写っている所だけ（縁を決め打ちで消さない）
2. 書き込みを色の差で取る。Lab で明るさの重みを下げ、元の絵の近くの色の幅（最小・最大の箱）から外れた分を差にする。
   縮めて戻したぼやけや JPEG のにじみは近くの色を混ぜた色なので箱に入り、色のついたペンの線は箱から外れる
3. 近い線を1つの書き込みにまとめ（線を太らせて連結成分を取る。形を削る処理は細い文字の線を途切れさせるので使わない）、
   ごみは画素の数で消す
4. 下の部品を、書き出しのときの色分けの絵から引く。囲んだ書き込みは囲んだ中の部品、中に部品がなければ線の下の部品、
   線の下にもなければ「なし（近いのは〜）」
5. 切り抜き、番号を振った全体の絵、表（番号・下の部品・位置・指摘・どうする）を書く。指摘とどうするは空けておく
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from massing_render.fileio import write_text_atomic
from massing_render.imaging import read_rgb, write_rgb
from massing_render.naming import fold
from massing_render.render.named import INVALID, MAX_INVALID, decode_ids, invalid_ratio
from massing_render.render.outputs import MANIFEST, main_images, read_manifest
from massing_render.workdir import is_within, repository_root

log = logging.getLogger(__name__)

OUT_PREFIX = "checkback_"
TABLE = "checkback.md"
MARKER = "checkback_manifest.json"
NUMBERED = "numbered.png"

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

# --- 位置合わせ ---
#: 合わせの差として数える画素の差（明るさも含めた Lab）
ALIGN_DIFF = 40.0
#: 伸ばしで合わせる縦横比の違いの上限
ASPECT_TOL = 0.02
#: 白い余白とみなす明るさ（どの色も これ以上）
WHITE = 235
#: 伸ばしの差がこれ以下なら特徴点を試さない
STRETCH_GOOD = 0.05
#: 差が相手の これ倍 以下なら「はっきり少ない」
CLEARLY = 0.6
#: 近いとみなす差の比（指定のカメラとほかのカメラ）
CLOSE = 0.85
#: 合ったとみなす差の割合の上限
MATCH_MAX = 0.15
#: 元の絵のうち写っている割合の下限（切れた絵を合わない扱いにする）
MIN_COVER = 0.9
#: 書き込みが占めてよい割合の上限（大きな塗り・枠は合わない扱い）
MAX_NOTE_SHARE = 0.15
#: 書き込みで説明できない違いの割合の上限（別の版の絵）
MAX_RESIDUAL = 0.01
#: 特徴点の合わせで要る、合った点の数
MIN_INLIERS = 12

CAUSES = (
    "考えられる原因: 書き込みが絵の大きな割合を占めている（大きな塗り・枠）／"
    "別の版の絵に書き込んでいる（書き出し直す前や後の絵）／"
    "切れた絵（一部だけを切り抜いた・写した）。"
    "書き出した名前つきパースの全体に、色のついたペンで書き込んでもらってください"
)


class CheckbackError(Exception):
    """読み取れない（どのカメラとも合わない・出力先が使えない・表を上書きできない）。"""


@dataclass
class Note:
    """取り出した書き込み1つ。座標は元の絵の画素。"""

    no: int
    #: "囲み" か "線"
    kind: str
    #: (x0, y0, x1, y1)。x1・y1 も含む
    box: tuple[int, int, int, int]
    #: 下の部品。色分けがなければ None
    parts: list[str] | None
    #: 下に部品がないとき、いちばん近い部品
    nearest: str | None = None
    position: str = ""
    #: 切り抜きのファイル名（出力先からの相対）
    crop: str = ""

    def parts_text(self) -> str:
        """表の「下の部品」の欄。"""
        if self.parts is None:
            return "引けない（色分けがない）"
        if self.parts:
            return "、".join(self.parts)
        return f"なし（近いのは {self.nearest}）" if self.nearest else "なし"


@dataclass
class CheckbackResult:
    """読み取りの結果。"""

    out: Path
    camera: str
    #: 合わせた元の絵（名前つきパースか本番の絵）
    reference: Path
    #: "伸ばし" か "特徴点"
    method: str
    #: 書き込みの画像 → 元の絵 の 2×3 の行列
    matrix: np.ndarray
    #: 合わせの差（元の絵が写っている所の画素のうち、違う画素の割合）
    score: float
    notes: list[Note] = field(default_factory=list)
    #: 注意
    messages: list[str] = field(default_factory=list)


def default_out(render: Path, image: Path) -> Path:
    """既定の出力先（書き出しフォルダの中の専用フォルダ）。"""
    return Path(render) / f"{OUT_PREFIX}{Path(image).stem}"


# --- 色の差 ------------------------------------------------------------------------------


def _lab(img: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(img, cv2.COLOR_RGB2LAB).astype(np.float32)


@dataclass
class _Box:
    """元の絵の各画素の近くの色の幅（Lab の最小と最大）。"""

    lo: np.ndarray
    hi: np.ndarray

    @classmethod
    def of(cls, lab: np.ndarray, radius: int) -> _Box:
        k = cv2.getStructuringElement(cv2.MORPH_RECT, (2 * radius + 1, 2 * radius + 1))
        return cls(cv2.erode(lab, k), cv2.dilate(lab, k))

    def outside(self, lab: np.ndarray, l_weight: float) -> np.ndarray:
        """色の幅から外れた分の大きさ（明るさに重みをかける）。"""
        d = np.maximum(lab - self.hi, 0) + np.maximum(self.lo - lab, 0)
        d[..., 0] *= l_weight
        return np.sqrt((d * d).sum(axis=2))


# --- 位置合わせ ----------------------------------------------------------------------------


@dataclass
class _Fit:
    """合わせの結果。作るのは _measure だけ（合わせた絵と、写っている所が必ずある）。"""

    method: str
    matrix: np.ndarray
    warped: np.ndarray = field(repr=False)
    covered: np.ndarray = field(repr=False)
    #: 元の絵のうち、書き込みの画像が写っている所の割合
    cover: float
    #: 写っている所のうち、合わせの差がある画素の割合
    score: float

    @property
    def rank(self) -> float:
        """カメラを比べる差。切れた絵（写っている所が少ない）は合わない扱い。"""
        return self.score if self.cover >= MIN_COVER else 1.0


def _warp(img: np.ndarray, m: np.ndarray, size: tuple[int, int]) -> tuple[np.ndarray, np.ndarray]:
    """書き込みの画像を元の絵の画素へ移す。(移した絵, 写っている所)。"""
    w, h = size
    warped = cv2.warpAffine(img, m, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    ones = np.full(img.shape[:2], 255, np.uint8)
    covered = cv2.warpAffine(ones, m, (w, h), flags=cv2.INTER_NEAREST, borderValue=0) > 0
    return warped, covered


def _differs(warped: np.ndarray, box: _Box) -> np.ndarray:
    return box.outside(_lab(warped), 1.0) > ALIGN_DIFF


def _measure(method: str, m: np.ndarray, img: np.ndarray, box: _Box) -> _Fit:
    """行列 m で書き込みの画像を元の絵に合わせ、写っている所と合わせの差を測る。"""
    h, w = box.lo.shape[:2]
    warped, covered = _warp(img, m, (w, h))
    n = int(covered.sum())
    score = float((_differs(warped, box) & covered).sum() / n) if n else 1.0
    return _Fit(method, m, warped, covered, n / (w * h), score)


def _white_trim(img: np.ndarray) -> tuple[int, int, int, int] | None:
    """白い余白を除いた範囲 (x, y, 幅, 高さ)。"""
    pts = cv2.findNonZero((img.min(axis=2) < WHITE).astype(np.uint8))
    if pts is None:
        return None
    x, y, w, h = cv2.boundingRect(pts)
    return x, y, w, h


def _stretch(img: np.ndarray, box: _Box) -> _Fit | None:
    """縦横比が同じなら伸ばして合わせる。白い余白を切り落とした範囲も試す。"""
    h, w = box.lo.shape[:2]
    rects = [(0, 0, img.shape[1], img.shape[0])]
    trimmed = _white_trim(img)
    if trimmed is not None and trimmed != rects[0]:
        rects.append(trimmed)
    best = None
    for x, y, rw, rh in rects:
        if rw < 2 or rh < 2 or abs((rw / rh) / (w / h) - 1) > ASPECT_TOL:
            continue
        sx, sy = w / rw, h / rh
        m = np.array([[sx, 0, -x * sx], [0, sy, -y * sy]], np.float64)
        fit = _measure("伸ばし", m, img, box)
        if best is None or fit.score < best.score:
            best = fit
    return best


def _gray(img: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)


def _features(img: np.ndarray, ref: np.ndarray, box: _Box) -> _Fit | None:
    """特徴点で、回転・等倍の拡大縮小・平行移動だけの合わせ（射影変換は使わない）。"""
    sift = cv2.SIFT.create()
    ka, da = sift.detectAndCompute(_gray(img), None)
    kr, dr = sift.detectAndCompute(_gray(ref), None)
    if da is None or dr is None or len(ka) < MIN_INLIERS or len(kr) < MIN_INLIERS:
        return None
    pairs = cv2.BFMatcher(cv2.NORM_L2).knnMatch(da, dr, k=2)
    good = [p[0] for p in pairs if len(p) == 2 and p[0].distance < 0.75 * p[1].distance]
    if len(good) < MIN_INLIERS:
        return None
    src = np.array([ka[g.queryIdx].pt for g in good], np.float32)
    dst = np.array([kr[g.trainIdx].pt for g in good], np.float32)
    m, inliers = cv2.estimateAffinePartial2D(
        src, dst, method=cv2.RANSAC, ransacReprojThreshold=3.0, maxIters=5000, confidence=0.995
    )
    if m is None or int(inliers.sum()) < MIN_INLIERS:
        return None
    scale = math.hypot(m[0, 0], m[1, 0])
    if not 0.05 < scale < 20:
        return None
    return _measure("特徴点", m, img, box)


def _align(img: np.ndarray, ref: np.ndarray, box: _Box) -> _Fit | None:
    """伸ばしで合わせ、差が多いときだけ特徴点でも合わせて、差がはっきり少ないほうを採る。"""
    stretch = _stretch(img, box)
    if stretch is not None and stretch.score <= STRETCH_GOOD:
        return stretch
    feat = _features(img, ref, box)
    if stretch is None or feat is None:
        return stretch or feat
    # どちらも元の絵が写っている所だけで、同じ条件で比べる
    common = stretch.covered & feat.covered
    n = int(common.sum())
    if n == 0:
        return stretch
    s = (_differs(stretch.warped, box) & common).sum() / n
    f = (_differs(feat.warped, box) & common).sum() / n
    log.info("合わせの差（同じ所で）: 伸ばし %.1f%%、特徴点 %.1f%%", 100 * s, 100 * f)
    return feat if f < CLEARLY * s else stretch


# --- カメラ ------------------------------------------------------------------------------


@dataclass
class _Camera:
    name: str
    main: Path
    named: Path | None

    def references(self) -> list[Path]:
        """書き込みの元になったかもしれない絵（名前つきパースを先に）。"""
        return [p for p in (self.named, self.main) if p is not None]


def _cameras(render: Path) -> list[_Camera]:
    images = main_images(render)
    manifest = read_manifest(render)
    names = manifest.cameras if manifest else [p.stem for p in images.values()]
    cams = []
    for name in names:
        main = images.get(fold(name))
        if main is None:
            continue
        named = main.with_name(f"{main.stem}_named.png")
        cams.append(_Camera(main.stem, main, named if named.is_file() else None))
    return cams


def _scores(fits: dict[str, tuple[Path, _Fit | None]]) -> str:
    return "、".join(
        f"{c} 差 {f.rank:.0%}" if f else f"{c} 合わせられない" for c, (_, f) in fits.items()
    )


def _choose(
    fits: dict[str, tuple[Path, _Fit | None]], camera: str | None, image: Path
) -> tuple[str, Path, _Fit, list[str]]:
    """どのカメラの絵かを決める。決められなければ CheckbackError。"""
    ranked = sorted(
        ((c, ref, f) for c, (ref, f) in fits.items() if f is not None), key=lambda t: t[2].rank
    )
    names = ", ".join(fits)
    if camera is not None:
        key = fold(camera)
        chosen = next((t for t in ranked if fold(t[0]) == key), None)
        if not any(fold(c) == key for c in fits):
            raise CheckbackError(f"カメラ {camera} がありません（カメラ: {names}）")
        others = [t for t in ranked if fold(t[0]) != key]
        best_other = others[0] if others else None
        mine = chosen[2].rank if chosen else 1.0
        if best_other and best_other[2].rank <= MATCH_MAX and best_other[2].rank < CLEARLY * mine:
            raise CheckbackError(
                f"指定のカメラ {camera} より、{best_other[0]} のほうがはっきり合います（{_scores(fits)}）。"
                "カメラの指定を確かめてください"
            )
        if chosen is None or mine > MATCH_MAX:
            raise CheckbackError(
                f"{image.name} が、指定のカメラ {camera} の絵と合いません（{_scores(fits)}）。{CAUSES}"
            )
        msgs = []
        if best_other and best_other[2].rank < mine / CLOSE:
            msgs.append(
                f"指定のカメラ {chosen[0]} とほかのカメラ {best_other[0]} の合い方が近いです"
                f"（{_scores(fits)}）。取り違えていないか、番号つきの絵で確かめてください"
            )
        return chosen[0], chosen[1], chosen[2], msgs
    if not ranked or ranked[0][2].rank > MATCH_MAX:
        raise CheckbackError(
            f"{image.name} が、どのカメラの絵とも合いません（カメラ: {names}。{_scores(fits)}）。{CAUSES}"
        )
    if len(ranked) > 1 and ranked[0][2].rank >= CLEARLY * ranked[1][2].rank:
        raise CheckbackError(
            f"どのカメラの絵か決められません（{_scores(fits)}）。--camera でカメラを指定してください。"
            f"{CAUSES}"
        )
    return ranked[0][0], ranked[0][1], ranked[0][2], []


# --- 書き込みと下の部品 ------------------------------------------------------------------------


def _odd(n: int) -> int:
    return max(1, n) | 1


def _note_mask(fit: _Fit, ref_lab: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """書き込みの画素。元の絵の拡大の分だけ、近くの色の幅を広げる。

    差が NOTE_DIFF を超える画素と、それにつながる NOTE_WEAK を超える画素（ヒステリシスのしきい値）。
    縁取りに重なった所や JPEG で薄くなった所で、線が途切れないようにする。(書き込みの画素, 濃い画素) を返す。
    """
    scale = math.sqrt(abs(np.linalg.det(fit.matrix[:, :2])))
    box = _Box.of(ref_lab, max(BOX_RADIUS, math.ceil(1.5 * scale)))
    d = box.outside(_lab(fit.warped), L_WEIGHT)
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


def _notes(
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


def _ids(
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


def _check_fit(fit: _Fit, mask: np.ndarray, box: _Box, ref_path: Path) -> None:
    """合ったように見えても、書き込みが大きすぎる・書き込みでない違いが多いなら止める。"""
    n = int(fit.covered.sum())
    share = int(mask.sum()) / n
    if share > MAX_NOTE_SHARE:
        raise CheckbackError(
            f"書き込みが絵の大きな割合（{share:.0%}）を占めていて、下の部品を引けません。{CAUSES}"
        )
    residual = int((_differs(fit.warped, box) & fit.covered & ~_near(mask).astype(bool)).sum()) / n
    log.info(
        "書き込みの割合 %.2f%%、書き込みで説明できない違い %.2f%%", 100 * share, 100 * residual
    )
    if residual > MAX_RESIDUAL:
        raise CheckbackError(
            f"{ref_path.name} と、書き込みでない所の違いが多い（{residual:.1%}）です。"
            f"別の版の絵に書き込んでいるかもしれません。{CAUSES}"
        )


# --- 書き出し --------------------------------------------------------------------------------


def _crop(img: np.ndarray, box: tuple[int, int, int, int]) -> np.ndarray:
    h, w = img.shape[:2]
    x0, y0, x1, y1 = box
    pad = max(16, (x1 - x0) // 4, (y1 - y0) // 4)
    return img[max(0, y0 - pad) : min(h, y1 + pad + 1), max(0, x0 - pad) : min(w, x1 + pad + 1)]


NUMBER_COLOR = (230, 0, 160)


def _numbered(img: np.ndarray, notes: list[Note]) -> np.ndarray:
    """書き込みごとに枠と番号を書いた全体の絵。"""
    out = np.ascontiguousarray(img.copy())
    h, w = out.shape[:2]
    thick = max(1, w // 640)
    scale = max(0.5, w / 1280)
    for n in notes:
        x0, y0, x1, y1 = n.box
        cv2.rectangle(out, (x0 - 3, y0 - 3), (x1 + 3, y1 + 3), NUMBER_COLOR, thick)
        text = str(n.no)
        (tw, th), base = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, scale, thick + 1)
        tx = min(max(0, x0 - 3), w - tw - 6)
        ty = y0 - 6 if y0 - 6 - th - base >= 0 else min(h - base - 3, y1 + th + 6)
        cv2.rectangle(out, (tx, ty - th - 3), (tx + tw + 6, ty + base), NUMBER_COLOR, -1)
        cv2.putText(
            out,
            text,
            (tx + 3, ty),
            cv2.FONT_HERSHEY_SIMPLEX,
            scale,
            (255, 255, 255),
            thick + 1,
            cv2.LINE_AA,
        )
    return out


def _table(result: CheckbackResult, image: Path) -> str:
    lines = [
        "# 指摘の読み取り（checkback）",
        "",
        f"- 書き込みの画像: {image.name}",
        f"- カメラ: {result.camera}（{result.reference.name} に{result.method}で合わせた。差 {result.score:.1%}）",
        f"- 番号つきの絵: [{NUMBERED}]({NUMBERED})",
    ]
    lines += [f"- 注意: {m}" for m in result.messages]
    lines += [
        "",
        "指摘とどうするは、切り抜き（番号のリンク）を見て書いてください。",
        "",
        "| 番号 | 下の部品 | 位置 | 指摘 | どうする |",
        "| --- | --- | --- | --- | --- |",
    ]
    lines += [
        f"| [{n.no}]({n.crop}) | {n.parts_text()} | {n.position} |  |  |" for n in result.notes
    ]
    return "\n".join(lines) + "\n"


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _read_marker(out: Path) -> dict:
    try:
        data = json.loads((out / MARKER).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(out: Path, result: CheckbackResult, image: Path, aligned: np.ndarray) -> None:
    """切り抜き・番号つきの絵・表を書き、前に書いて今回書かないものを片付ける。"""
    prev = _read_marker(out)
    table_path = out / TABLE
    if table_path.is_file() and _digest(table_path.read_text(encoding="utf-8")) != prev.get(
        "table"
    ):
        raise CheckbackError(
            f"表（{table_path}）に書き込んだ内容があるので上書きしません。"
            "表を移すか、--out で別の出力先を指定してください"
        )
    out.mkdir(parents=True, exist_ok=True)
    old = [str(n) for n in prev.get("files", [])]
    made: list[str] = []
    table = _table(result, image)
    try:
        for n in result.notes:
            write_rgb(out / n.crop, _crop(aligned, n.box))
            made.append(n.crop)
        write_rgb(out / NUMBERED, _numbered(aligned, result.notes))
        made.append(NUMBERED)
        write_text_atomic(table_path, table)
        made.append(TABLE)
    except BaseException:
        kept = [n for n in old if n not in made and (out / n).is_file()]
        _save_marker(out, made + kept, prev.get("table"))
        raise
    for name in old:
        if fold(name) not in {fold(m) for m in made} and (out / name).is_file():
            (out / name).unlink()
            log.info("前に書いて今回書かない %s を片付けました", name)
    _save_marker(out, made, _digest(table))


def _save_marker(out: Path, files: list[str], table: str | None) -> None:
    write_text_atomic(
        out / MARKER, json.dumps({"files": files, "table": table}, ensure_ascii=False, indent=1)
    )


# --- 入口 --------------------------------------------------------------------------------------


def _same(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _check_out(out: Path, render: Path, image: Path) -> None:
    repo = repository_root()
    if repo is not None and is_within(out, repo):
        raise CheckbackError(f"出力先 {out} がリポジトリの中です")
    if _same(out, render):
        raise CheckbackError(
            f"出力先 {out} が書き出しフォルダ自身です。既定の {OUT_PREFIX}<画像の名前>/ のような"
            "専用のフォルダにしてください"
        )
    # 元の絵のフォルダ（資料フォルダ）には書かない。書き出しフォルダの中に置かれた画像なら、その中の専用フォルダはよい
    folder = image.parent
    if _same(out, folder) or (not (folder / MANIFEST).is_file() and is_within(out, folder)):
        raise CheckbackError(
            f"出力先 {out} が元の絵（{image.name}）と同じ場所です。資料フォルダには書きません"
        )


def checkback(
    render: Path, image: Path, *, camera: str | None = None, out: Path | None = None
) -> CheckbackResult:
    """書き込みの画像を読み、書き込みと下の部品を表にする。"""
    render, image = Path(render), Path(image)
    if image.suffix.lower() == ".pdf":
        raise CheckbackError(
            "PDF のページはまだ読めません（図面の PDF を読む段階4で、PDF の読み方と一緒に作ります）。"
            "ページを PNG か JPEG に書き出して渡してください"
        )
    out = Path(out) if out is not None else default_out(render, image)
    _check_out(out, render, image)
    if not render.is_dir():
        raise CheckbackError(f"書き出しフォルダ {render} がありません")
    cams = _cameras(render)
    if not cams:
        raise CheckbackError(f"書き出しフォルダ {render} にカメラの絵がありません")
    try:
        img = read_rgb(image)
    except (OSError, ValueError) as e:
        raise CheckbackError(f"書き込みの画像を読めません: {image}（{e}）") from e

    fits: dict[str, tuple[Path, _Fit | None]] = {}
    labs: dict[Path, np.ndarray] = {}
    for cam in cams:
        best: tuple[Path, _Fit | None] = (cam.references()[0], None)
        for ref_path in cam.references():
            ref = read_rgb(ref_path)
            labs[ref_path] = _lab(ref)
            fit = _align(img, ref, _Box.of(labs[ref_path], BOX_RADIUS))
            log.info(
                "%s: %s",
                ref_path.name,
                fit and f"{fit.method} 差 {fit.score:.1%} 写り {fit.cover:.0%}",
            )
            if fit is not None and (best[1] is None or fit.rank < best[1].rank):
                best = (ref_path, fit)
            if fit is not None and fit.rank <= STRETCH_GOOD:
                break
        fits[cam.name] = best
    name, ref_path, fit, messages = _choose(fits, camera, image)
    log.info("カメラ %s（%s、%s で合わせた）", name, ref_path.name, fit.method)

    mask, strong = _note_mask(fit, labs[ref_path])
    _check_fit(fit, mask, _Box.of(labs[ref_path], BOX_RADIUS), ref_path)
    idx, parts, why = _ids(render, name, mask.shape)
    if why:
        messages.append(why)
    notes = _notes(mask, strong, idx, parts)
    for n in notes:
        n.crop = f"note_{n.no:02d}.png"
    if not notes:
        messages.append(
            "書き込みを1か所も取れませんでした。暗い面に黒、明るい面に白のペンは、色の差がないので取れません。"
            "色のついたペン（赤など）で書いてもらってください"
        )
    result = CheckbackResult(
        out, name, ref_path, fit.method, fit.matrix, fit.score, notes, messages
    )
    _write(out, result, image, fit.warped)
    return result
