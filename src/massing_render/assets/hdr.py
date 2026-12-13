"""空の画像（Radiance .hdr、正距円筒）を読み、太陽の位置を探す。読み書きは OpenCV。

空の画像の太陽を、資料の日時から計算した太陽の方位に回してそろえるために使う（光は太陽のライトで当て、
空の画像は写る空と映り込みだけ。ずれると、影と空の明るい側が食い違う）。

向きの決まり（Blender の正距円筒）: 横位置 u の真ん中（0.5）が +X、u が増えると時計回り（上から見て）。
つまり +X から反時計回りの角度は φ(u) = −(u − 0.5)·2π。思い込みで逆に回しやすいので、
Blender のテストで方位を変えて撮って確かめる（tests/test_blender.py）。
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

import massing_render.imaging  # noqa: F401  OpenCL を切る

Pixel = tuple[float, float, float]

#: 空の明るさの中央値を取るときの間引き（縦横とも）
_SAMPLE_STEP = 4


@dataclass(frozen=True)
class SunSpot:
    """空の画像の中の太陽。"""

    #: 横位置（0〜1、左端が 0）
    u: float
    #: 高さ [度]（画像の上端が 90）
    elevation_deg: float
    #: いちばん明るい画素の明るさ（RGB の最大）
    peak: float
    #: 上半分（空）の明るさの中央値（RGB の最大）。写る空の明るさをそろえ、太陽の円盤を消す目安
    sky_median: float = 0.0


def u_to_angle(u: float) -> float:
    """横位置 u を、+X から反時計回りの角度 [ラジアン] にする（Blender の正距円筒の決まり）。"""
    return -(u - 0.5) * 2 * math.pi


def angle_to_u(phi: float) -> float:
    """+X から反時計回りの角度を、横位置 u（0〜1）にする。"""
    return (0.5 - phi / (2 * math.pi)) % 1.0


def write_hdr(
    path: Path, width: int, height: int, pixel: Callable[[int, int], Pixel], *, rle: bool = True
) -> None:
    """.hdr を書く（テストの空の画像を作る）。pixel(x, y) が線形の RGB を返す。y=0 が上の行。"""
    img = np.array(
        [[pixel(x, y)[::-1] for x in range(width)] for y in range(height)], dtype=np.float32
    )
    mode = cv2.IMWRITE_HDR_COMPRESSION_RLE if rle else cv2.IMWRITE_HDR_COMPRESSION_NONE
    ok, buf = cv2.imencode(".hdr", img, [cv2.IMWRITE_HDR_COMPRESSION, mode])
    if not ok:
        raise ValueError(f".hdr を符号化できません: {path}")
    Path(path).write_bytes(buf.tobytes())


def read_hdr(path: Path) -> np.ndarray:
    """.hdr を読み、線形の RGB（高さ × 幅 × 3、float32）を返す。"""
    data = Path(path).read_bytes()
    if not (data.startswith(b"#?RADIANCE") or data.startswith(b"#?RGBE")):
        raise ValueError("Radiance の .hdr ではありません（先頭が #?RADIANCE でない）")
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_ANYDEPTH | cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f".hdr を読めません: {path}")
    return img[..., ::-1]


def find_sun(path: Path) -> SunSpot:
    """いちばん明るい画素を太陽とみなす。あわせて、空の明るさの中央値を測る。"""
    img = read_hdr(path)
    h, w = img.shape[:2]
    bright = img.max(axis=2)
    y, x = np.unravel_index(int(np.argmax(bright)), bright.shape)
    upper = bright[: h // 2 : _SAMPLE_STEP, ::_SAMPLE_STEP]
    return SunSpot(
        u=(x + 0.5) / w,
        elevation_deg=(0.5 - (y + 0.5) / h) * 180.0,
        peak=float(bright[y, x]),
        sky_median=float(np.median(upper)) if upper.size else 0.0,
    )
