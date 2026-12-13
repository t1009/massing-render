"""材料。条件ファイルの材料と道具の既定の材料を、Blender に渡す形にする。

- 色は sRGB の #RRGGBB で書き、ここで線形の色に直して渡す（Blender の色の入力は線形）
- 素材の質感は「材料の色を保ち、素材の明暗だけ使う」使い方を既定にし、強さ（texture_strength）を渡す
- 白模型は、建物を白、地面を灰色、ガラスを薄い青灰色にし、質感と凹凸を消す
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from massing_render.config.model import Config


def srgb_to_linear(hex_color: str) -> tuple[float, float, float]:
    """#RRGGBB（sRGB）を線形の色 (r, g, b)（0〜1）にする。"""
    h = hex_color.lstrip("#")
    out = []
    for k in range(3):
        c = int(h[2 * k : 2 * k + 2], 16) / 255
        out.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return (out[0], out[1], out[2])


@dataclass(frozen=True)
class MaterialSpec:
    """Blender に渡す材料。"""

    color: tuple[float, float, float]
    #: opaque（ふつう）か glass（ガラス）
    kind: str = "opaque"
    roughness: float = 0.7
    metallic: float = 0.0
    #: 素材集の質感の名前（段階2b で素材に結びつける）。なければ None
    texture: str | None = None
    texture_strength: float = 0.0
    bump: float = 0.0

    def to_dict(self) -> dict:
        """JSON にする。"""
        d = asdict(self)
        d["color"] = list(self.color)
        return d


def _m(hex_color: str, **kw: Any) -> MaterialSpec:
    return MaterialSpec(color=srgb_to_linear(hex_color), **kw)


#: 道具の既定の材料。継ぎ目・縞・型枠の線が入った素材は建物に使わない（資料にない割付に見える）。
DEFAULT_MATERIALS: dict[str, MaterialSpec] = {
    "mr_wall": _m("#E3E0D8", roughness=0.85),
    "mr_glass": _m("#7F95A0", kind="glass", roughness=0.05),
    "mr_frame": _m("#4A4D50", roughness=0.4, metallic=0.6),
    "mr_louver": _m("#6E6152", roughness=0.6),
    "mr_sign": _m("#F2F2F2", roughness=0.4),
    "mr_panel": _m("#B9B6AE", roughness=0.6),
    "mr_canopy": _m("#3C3D3F", roughness=0.45, metallic=0.5),
    "mr_coping": _m("#B5B5B2", roughness=0.35, metallic=0.6),
    "mr_roof": _m("#8E8C87", roughness=0.9),
    "mr_sign_board": _m("#F0F0F0", roughness=0.4),
    "mr_pole": _m("#8F918F", roughness=0.6),
    "mr_paving": _m("#4B4B4B", roughness=0.9, texture="asphalt", texture_strength=0.5, bump=0.3),
    "mr_asphalt": _m("#3A3A3A", roughness=0.9, texture="asphalt", texture_strength=0.5, bump=0.3),
    "mr_sidewalk": _m(
        "#A8A49C", roughness=0.85, texture="concrete", texture_strength=0.4, bump=0.2
    ),
    "mr_parking_line": _m("#EDEDED", roughness=0.7),
    "mr_surrounding": _m("#CFCBC3", roughness=0.85),
    "mr_ground": _m("#6F7A58", roughness=0.95, texture="grass", texture_strength=0.5, bump=0.3),
    "mr_car_0": _m("#E8E8E8", roughness=0.3, metallic=0.4),
    "mr_car_1": _m("#1E1F22", roughness=0.3, metallic=0.4),
    "mr_car_2": _m("#8C9096", roughness=0.3, metallic=0.6),
    "mr_car_3": _m("#7A1E22", roughness=0.3, metallic=0.4),
    "mr_car_4": _m("#24344F", roughness=0.3, metallic=0.4),
    "mr_car_5": _m("#5E6A5A", roughness=0.3, metallic=0.4),
    "mr_person": _m("#4D5560", roughness=0.8),
    "mr_trunk": _m("#5A4634", roughness=0.9),
    "mr_leaves": _m("#4F6B3A", roughness=0.9),
    "mr_lamp": _m("#DDDDDD", roughness=0.4),
}

#: 白模型の材料。
WHITE_MATERIALS: dict[str, MaterialSpec] = {
    "mr_white": _m("#F2F2F0", roughness=0.8),
    "mr_white_glass": _m("#B4C2CC", kind="glass", roughness=0.1),
    "mr_white_ground": _m("#A6A6A6", roughness=0.9),
    "mr_white_line": _m("#CFCFCF", roughness=0.9),
}

#: 白模型で、部品の大まかな分け（category）と役目（role）から材料を決める。
_WHITE_GROUND_CATEGORIES = {"ground", "site", "road"}


def white_material(category: str, role: str) -> str:
    """白模型の材料の名前。"""
    if role == "glass":
        return "mr_white_glass"
    if category == "parking":
        return "mr_white_line"
    if category in _WHITE_GROUND_CATEGORIES:
        return "mr_white_ground"
    return "mr_white"


def user_materials(cfg: Config) -> dict[str, MaterialSpec]:
    """条件ファイルの材料。ガラスの外装に使われる材料はガラスとして扱う。"""
    glass_names = {f.material for f in cfg.building.facades if f.kind == "glass" and f.material}
    out = {}
    for name, m in cfg.materials.items():
        is_glass = name in glass_names
        out[name] = MaterialSpec(
            color=srgb_to_linear(m.color),
            kind="glass" if is_glass else "opaque",
            roughness=0.05 if is_glass else 0.7,
            texture=m.texture,
            texture_strength=m.texture_strength if m.texture else 0.0,
            bump=m.bump,
        )
    return out
