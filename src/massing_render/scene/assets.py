"""scene.json に、取り置いた素材の画像と空の画像を結びつける。

build_scene は通信もファイルも見ない（速いテストのため）。素材はその後でここで結びつける。

空の画像の向き: Blender の Mapping（POINT）で z 軸まわりに r 回すと、世界の向き d の空は、画像の
R(r)·d の向きの画素になる。画像の太陽（φ_画像）を世界の太陽の向き（φ_太陽）に見せるには
R(r)·φ_太陽 = φ_画像、つまり r = φ_画像 − φ_太陽。符号を取り違えやすいので、Blender のテストで
方位を変えて撮って確かめる（tests/test_blender.py）。
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import asdict
from typing import Any

from massing_render.assets.hdr import u_to_angle
from massing_render.assets.polyhaven import Assets

#: 写る空の明るさ（中央値）をこの値にそろえる。日なたの白い壁（太陽 4 W/m² で約 1）と釣り合う
SKY_TARGET = 1.0
#: 空の中央値のこの倍で切る。空の画像の太陽の円盤を消す（太陽はライトで当てる）
SUN_CLAMP = 6.0


def wanted_assets(scene: dict[str, Any]) -> tuple[set[str], bool]:
    """scene が使う質感の名前と、空の画像を使うかどうか。"""
    textures = {m["texture"] for m in scene["materials"].values() if m.get("texture")}
    world = scene["world"]
    return textures, world.get("mode") == "day" and world.get("hdri") == "sky"


def hdri_rotation(sun_u: float, to_sun: Sequence[float]) -> float:
    """空の画像を z 軸まわりに回す角度 [ラジアン]（−π〜π）。画像の太陽を、計算した太陽の方位にそろえる。"""
    phi_sun = math.atan2(to_sun[1], to_sun[0])
    r = u_to_angle(sun_u) - phi_sun
    return math.atan2(math.sin(r), math.cos(r))


def attach_assets(scene: dict[str, Any], assets: Assets) -> None:
    """scene（build_scene の結果）に素材の画像と空の画像を書き足す。"""
    for m in scene["materials"].values():
        files = assets.textures.get(m.get("texture") or "")
        m["texture_files"] = (
            None
            if files is None
            else {
                "color": str(files.color),
                "height": str(files.height) if files.height else None,
                "size_m": files.size_m,
            }
        )

    world = scene["world"]
    if world.get("mode") == "day" and world.get("hdri") == "sky":
        sky = assets.sky
        sun = next((lt for lt in scene["lights"] if lt["type"] == "SUN"), None)
        if sky is None:
            world["hdri_file"] = None
        else:
            world["hdri_file"] = str(sky.path)
            to_sun = [-c for c in sun["direction"]] if sun else None
            world["hdri_rotation_z"] = hdri_rotation(sky.sun.u, to_sun) if to_sun else 0.0
            median = sky.sun.sky_median if sky.sun.sky_median > 0 else 1.0
            world["hdri_strength"] = SKY_TARGET / median
            world["hdri_clamp"] = SUN_CLAMP * median
    scene["assets"] = [{**asdict(c), "authors": list(c.authors)} for c in assets.credits]
    scene["notes"] = [*scene["notes"], *assets.notes]
