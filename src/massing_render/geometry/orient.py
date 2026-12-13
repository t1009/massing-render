"""Blender のオブジェクトの向き（オイラー角）を計算する。

Blender のカメラ・太陽・スポットライトは、ローカルの -Z の向きを見る（照らす）。
Blender 側で向きを計算しないよう、ここで XYZ のオイラー角まで出して渡す。
"""

from __future__ import annotations

import math

Vec3 = tuple[float, float, float]


def look_euler(direction: Vec3) -> Vec3:
    """ローカル -Z が direction を向き、ローカル +X が水平のままになるオイラー角（XYZ、ラジアン）。

    rx = 90° + 見上げる角、rz = 水平の向き - 90°。ry は 0 なので、カメラの左右は傾かず、
    水平に構えたカメラ（rx = 90°）では建物の縦の線がまっすぐ立つ。
    """
    dx, dy, dz = direction
    h = math.hypot(dx, dy)
    if h == 0 and dz == 0:
        raise ValueError("向きが 0 です")
    rx = math.pi / 2 + math.atan2(dz, h)
    rz = math.atan2(dy, dx) - math.pi / 2 if h > 0 else 0.0
    return (rx, 0.0, rz)


def normalize(v: Vec3) -> Vec3:
    """単位ベクトルにする。"""
    n = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2)
    if n == 0:
        raise ValueError("長さ 0 のベクトルは向きを持ちません")
    return (v[0] / n, v[1] / n, v[2] / n)
