"""画像の読み書き（OpenCV）。spec「環境の落とし穴」の手当てをここにまとめる。

- OpenCV の imread・imwrite は日本語を含むパスを読めないことがある。バイト列で読み書きし、
  cv2.imdecode・cv2.imencode で復号・符号化する
- 画像処理の GPU 経路（OpenCL）で落ちることがあるので切る
- 道具の中の絵は RGB の uint8（高さ × 幅 × 3）の NumPy 配列で扱う（OpenCV の並びは BGR）
"""

from __future__ import annotations

import os
from pathlib import Path

import cv2
import numpy as np

cv2.ocl.setUseOpenCL(False)


def read_rgb(path: Path) -> np.ndarray:
    """画像を RGB の uint8 で読む。読めなければ ValueError。"""
    data = np.frombuffer(Path(path).read_bytes(), np.uint8)
    try:
        # 空のファイルは None でなく cv2.error になる（BUG-009）
        img = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
    except cv2.error:
        img = None
    if img is None:
        raise ValueError(f"画像として読めません: {path}")
    return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)


def write_rgb(path: Path, img: np.ndarray) -> None:
    """RGB の uint8 を、拡張子の形式で書く（一時ファイルに書いて置き換える）。"""
    path = Path(path)
    ok, buf = cv2.imencode(path.suffix, cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
    if not ok:
        raise ValueError(f"画像を符号化できません: {path}")
    _replace(path, buf.tobytes())


def write_gray(path: Path, img: np.ndarray) -> None:
    """1 色（uint8）の画像を書く。"""
    path = Path(path)
    ok, buf = cv2.imencode(path.suffix, img)
    if not ok:
        raise ValueError(f"画像を符号化できません: {path}")
    _replace(path, buf.tobytes())


def _replace(path: Path, data: bytes) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)
