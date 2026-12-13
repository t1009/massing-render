"""checkback の位置合わせ: 書き込みの画像を元の絵に合わせる（伸ばすか、SIFT の特徴点）。色の差もここ。"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field

import cv2
import numpy as np

log = logging.getLogger(__name__)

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
#: 特徴点の合わせで要る、合った点の数
MIN_INLIERS = 12

# --- 色の差 ------------------------------------------------------------------------------


def lab(img: np.ndarray) -> np.ndarray:
    return cv2.cvtColor(img, cv2.COLOR_RGB2LAB).astype(np.float32)


@dataclass
class ColorBox:
    """元の絵の各画素の近くの色の幅（Lab の最小と最大）。"""

    lo: np.ndarray
    hi: np.ndarray

    @classmethod
    def of(cls, lab: np.ndarray, radius: int) -> ColorBox:
        k = cv2.getStructuringElement(cv2.MORPH_RECT, (2 * radius + 1, 2 * radius + 1))
        return cls(cv2.erode(lab, k), cv2.dilate(lab, k))

    def outside(self, lab: np.ndarray, l_weight: float) -> np.ndarray:
        """色の幅から外れた分の大きさ（明るさに重みをかける）。"""
        d = np.maximum(lab - self.hi, 0) + np.maximum(self.lo - lab, 0)
        d[..., 0] *= l_weight
        return np.sqrt((d * d).sum(axis=2))


# --- 位置合わせ ----------------------------------------------------------------------------


@dataclass
class Fit:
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


def differs(warped: np.ndarray, box: ColorBox) -> np.ndarray:
    return box.outside(lab(warped), 1.0) > ALIGN_DIFF


def _measure(method: str, m: np.ndarray, img: np.ndarray, box: ColorBox) -> Fit:
    """行列 m で書き込みの画像を元の絵に合わせ、写っている所と合わせの差を測る。"""
    h, w = box.lo.shape[:2]
    warped, covered = _warp(img, m, (w, h))
    n = int(covered.sum())
    score = float((differs(warped, box) & covered).sum() / n) if n else 1.0
    return Fit(method, m, warped, covered, n / (w * h), score)


def _white_trim(img: np.ndarray) -> tuple[int, int, int, int] | None:
    """白い余白を除いた範囲 (x, y, 幅, 高さ)。"""
    pts = cv2.findNonZero((img.min(axis=2) < WHITE).astype(np.uint8))
    if pts is None:
        return None
    x, y, w, h = cv2.boundingRect(pts)
    return x, y, w, h


def _stretch(img: np.ndarray, box: ColorBox) -> Fit | None:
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


def _features(img: np.ndarray, ref: np.ndarray, box: ColorBox) -> Fit | None:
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


def fit_image(img: np.ndarray, ref: np.ndarray, box: ColorBox) -> Fit | None:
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
    s = (differs(stretch.warped, box) & common).sum() / n
    f = (differs(feat.warped, box) & common).sum() / n
    log.info("合わせの差（同じ所で）: 伸ばし %.1f%%、特徴点 %.1f%%", 100 * s, 100 * f)
    return feat if f < CLEARLY * s else stretch
