"""光（昼の太陽、夜の灯り）と空。

昼は、資料の日時と緯度経度から計算した太陽で照らす。空の画像（HDRI）はカメラに写る空と映り込みだけに使い、
照らさない。空の画像の太陽の円盤も消す（太陽はライトで当てる）。

夜は日没後の青い時間の空にする。空を真っ暗にしてガラスを一様に光らせると、建物が黒い塊で
ガラスが白い板に見えるので、次を置く（どれも見せ方の飾りで、白模型では点けない）。

- ガラスは上ほど明るく（emission_gradient）
- 看板を光らせる（emission）
- 庇の天井にダウンライト
- ガラスのすぐ外にこぼれ明かり
- 電柱に街灯
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from shapely.geometry import MultiPoint, Point

from massing_render.config.model import Config
from massing_render.geometry.orient import Vec3, look_euler, normalize
from massing_render.geometry.parts import Part, edge_frame
from massing_render.geometry.sun import sun_direction, sun_position
from massing_render.scene.materials import srgb_to_linear

#: 太陽の強さ（Blender の Sun の strength、W/m²）と、光源の見かけの大きさ [度]（影のぼけ）
SUN_STRENGTH = 4.0
SUN_ANGLE = 0.53
SUN_COLOR = "#FFF6EA"
#: light がないときの太陽（真北から時計回りの方位、高さ）[度]
DEFAULT_SUN = (200.0, 45.0)

#: 夜の灯りの色
WARM = "#FFD9A8"
#: ガラスの光り方（下と上の強さ）
GLASS_EMISSION = (0.4, 2.0)
#: 看板の光る強さ
SIGN_EMISSION = 4.0
#: 庇のダウンライト: 間隔・縁からの距離 [m]、強さ [W]、広がり [度]
DOWNLIGHT_SPACING = 2.0
DOWNLIGHT_INSET = 0.6
DOWNLIGHT_POWER = 40.0
DOWNLIGHT_SPOT = 100.0
#: こぼれ明かり: ガラスの外への距離 [m]、強さ [W/m²]
SPILL_OFFSET = 0.6
SPILL_POWER_PER_M2 = 25.0
#: 街灯の強さ [W]
STREETLIGHT_POWER = 150.0

#: 空の色（夜の青い時間）
NIGHT_ZENITH = "#14213D"
NIGHT_HORIZON = "#5E7398"
#: 昼の空のグラデーション（空の画像がないとき）。白模型は色を抑える
DAY_ZENITH = "#5B86C0"
DAY_HORIZON = "#D5E0EA"
WHITE_ZENITH = "#C9D3DC"
WHITE_HORIZON = "#F4F5F6"
#: 昼に影を真っ黒にしない、一様な弱い光（空の画像で照らさない代わり）。色と強さ
AMBIENT_COLOR = "#B4C6DD"
AMBIENT_STRENGTH = 0.45
WHITE_AMBIENT_COLOR = "#E6EAEE"
WHITE_AMBIENT_STRENGTH = 0.55


@dataclass
class Lighting:
    """光と空。"""

    lights: list[dict[str, Any]] = field(default_factory=list)
    world: dict[str, Any] = field(default_factory=dict)
    #: オブジェクトの名前 → 光り方（emission / emission_gradient）
    emissions: dict[str, dict[str, Any]] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def _sun(cfg: Config, out: Lighting) -> None:
    north = cfg.site.north.value if cfg.site.north is not None else 0.0
    if cfg.light is None:
        az, el = DEFAULT_SUN
        out.notes.append(
            f"光（light）がないので、太陽を方位 {az:g}°・高さ {el:g}° に置きました。"
            f"影の向きを資料に合わせるには light に日時と緯度経度を書いてください"
        )
    else:
        pos = sun_position(cfg.light.when, cfg.light.latitude, cfg.light.longitude)
        az, el = pos.azimuth, pos.elevation
        if el <= 0:
            out.notes.append(
                f"{cfg.light.when.isoformat()} は太陽が地平線の下（高さ {el:.1f}°）なので、"
                f"太陽を置きません。夜にするなら light.mode を night にしてください"
            )
            return
    to_sun = sun_direction(az, el, north)
    direction = (-to_sun[0], -to_sun[1], -to_sun[2])
    out.lights.append(
        {
            "name": "sun",
            "type": "SUN",
            "direction": direction,
            "rotation_euler": look_euler(direction),
            "strength": SUN_STRENGTH,
            "angle_deg": SUN_ANGLE,
            "color": srgb_to_linear(SUN_COLOR),
            "azimuth_deg": az,
            "elevation_deg": el,
        }
    )


def _grid(part: Part) -> list[Vec3]:
    """庇の下面に、間隔ごとに並べたダウンライトの位置（世界の軸にそろえた格子）。"""
    xy = [(v[0], v[1]) for v in part.mesh.vertices]
    bottom = min(v[2] for v in part.mesh.vertices)
    hull = MultiPoint(xy).convex_hull
    x0, y0, x1, y1 = hull.bounds

    def axis(a: float, b: float) -> list[float]:
        n = max(1, int(math.floor((b - a - 2 * DOWNLIGHT_INSET) / DOWNLIGHT_SPACING + 1e-9)) + 1)
        c = (a + b) / 2
        return [c + (k - (n - 1) / 2) * DOWNLIGHT_SPACING for k in range(n)]

    inner = hull.buffer(-DOWNLIGHT_INSET / 2)
    return [
        (x, y, bottom - 0.02)
        for x in axis(x0, x1)
        for y in axis(y0, y1)
        if inner.contains(Point(x, y))
    ]


def _night(cfg: Config, parts: list[Part], streetlights: list[Vec3], out: Lighting) -> None:
    warm = srgb_to_linear(WARM)
    for p in parts:
        if p.role == "glass":
            zs = [v[2] for v in p.mesh.vertices]
            out.emissions[p.name] = {
                "emission_gradient": {
                    "z0": min(zs),
                    "z1": max(zs),
                    "bottom": GLASS_EMISSION[0],
                    "top": GLASS_EMISSION[1],
                    "color": warm,
                }
            }
        elif p.role in ("sign", "sign_board"):
            # 色は材料の色（None）。白で光らせると看板の色が消える（BUG-002）
            out.emissions[p.name] = {"emission": {"strength": SIGN_EMISSION, "color": None}}
        elif p.role == "streetlight":
            out.emissions[p.name] = {"emission": {"strength": SIGN_EMISSION, "color": warm}}

    k = 0
    for p in parts:
        if p.role != "canopy":
            continue
        for loc in _grid(p):
            k += 1
            out.lights.append(
                {
                    "name": f"downlight_{k:03d}",
                    "type": "SPOT",
                    "location": loc,
                    "direction": (0.0, 0.0, -1.0),
                    "rotation_euler": look_euler((0.0, 0.0, -1.0)),
                    "power_w": DOWNLIGHT_POWER,
                    "spot_size_deg": DOWNLIGHT_SPOT,
                    "color": warm,
                }
            )

    ring = cfg.building.outline.value
    for i, f in enumerate(cfg.building.facades):
        if f.kind != "glass":
            continue
        fr = edge_frame(ring, f.edge)
        a, b = f.along.value
        z0, z1 = f.z.value
        loc = fr.at((a + b) / 2, SPILL_OFFSET, z0 + (z1 - z0) * 0.6)
        direction = normalize((fr.n[0], fr.n[1], -1.0))
        size = (b - a, (z1 - z0) * 0.6)
        out.lights.append(
            {
                "name": f"spill_{i}",
                "type": "AREA",
                "location": loc,
                "direction": direction,
                "rotation_euler": look_euler(direction),
                "size": size,
                "power_w": SPILL_POWER_PER_M2 * size[0] * size[1],
                "color": warm,
            }
        )

    for k, loc in enumerate(streetlights, start=1):
        out.lights.append(
            {
                "name": f"streetlight_{k:02d}_light",
                "type": "POINT",
                "location": loc,
                "power_w": STREETLIGHT_POWER,
                "color": warm,
            }
        )


def build_lighting(cfg: Config, parts: list[Part], streetlights: list[Vec3]) -> Lighting:
    """光と空を決める。"""
    out = Lighting()
    night = cfg.light is not None and cfg.light.mode == "night"
    if night and cfg.look == "white_model":
        out.notes.append("白模型では夜の光を点けないので、昼で書き出します")
        night = False
    if night:
        out.world = {
            "mode": "night",
            "zenith": srgb_to_linear(NIGHT_ZENITH),
            "horizon": srgb_to_linear(NIGHT_HORIZON),
            "strength": 1.0,
        }
        _night(cfg, parts, streetlights, out)
    else:
        white = cfg.look == "white_model"
        out.world = {
            "mode": "day",
            "hdri": None if white else "sky",
            "strength": 1.0,
            # 空の画像（なければグラデーション）は写る空と映り込みだけ。照らすのは太陽のライトと、
            # 影を真っ黒にしない一様な弱い光（ambient）
            "sky_lights_scene": False,
            "sun_disc": False,
            "zenith": srgb_to_linear(WHITE_ZENITH if white else DAY_ZENITH),
            "horizon": srgb_to_linear(WHITE_HORIZON if white else DAY_HORIZON),
            "ambient": {
                "color": srgb_to_linear(WHITE_AMBIENT_COLOR if white else AMBIENT_COLOR),
                "strength": WHITE_AMBIENT_STRENGTH if white else AMBIENT_STRENGTH,
            },
        }
        _sun(cfg, out)
    return out
