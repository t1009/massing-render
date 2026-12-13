"""Blender に渡す scene.json を組み立てる。

形・カメラ・太陽・灯りの計算はすべてここまでで済ませ、Blender 側は置くだけにする（docs/adr/0003）。
形式は docs/scene-json.md。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from massing_render.config.model import Config
from massing_render.fileio import write_text_atomic
from massing_render.geometry.camera import SENSOR_WIDTH, CameraSpec, build_cameras
from massing_render.geometry.entourage import place_entourage
from massing_render.geometry.parts import Part, build_parts
from massing_render.render.ids import ID_PASS, LEVELS, assign_ids, id_raw
from massing_render.scene.lights import build_lighting
from massing_render.scene.materials import (
    DEFAULT_MATERIALS,
    WHITE_MATERIALS,
    MaterialSpec,
    user_materials,
    white_material,
)

SCENE_SCHEMA = "massing-render/scene"
SCENE_VERSION = 1

#: 地面の色むらや素材の凹凸を消し始める距離・消し終わる距離 [m]。遠くで斜めにつぶれると
#: 水面の波のように見えるため。建物はこの範囲より手前に置く
FADE_START = 150.0
FADE_END = 400.0

#: 面取りの幅 [m]。厚みのない板に見えないよう、建物の角を少し落とす
BEVEL = {"building": 0.01, "roof": 0.005, "facade": 0.003, "sign": 0.005}

#: 小数の桁（JSON を小さく、毎回同じにする）
DIGITS = 6


def _round(v: Any) -> Any:
    if isinstance(v, float):
        r = round(v, DIGITS)
        return 0.0 if r == 0 else r
    if isinstance(v, list | tuple):
        return [_round(x) for x in v]
    if isinstance(v, dict):
        return {k: _round(x) for k, x in v.items()}
    return v


def _camera(c: CameraSpec) -> dict[str, Any]:
    return {
        "name": c.name,
        "kind": c.kind,
        "type": c.projection,
        "location": c.location,
        "rotation_euler": c.rotation_euler,
        "direction": c.direction,
        "lens_mm": c.lens_mm,
        "sensor_width_mm": SENSOR_WIDTH,
        "sensor_fit": "HORIZONTAL",
        "shift_x": c.shift_x,
        "shift_y": c.shift_y,
        "ortho_scale": c.ortho_scale,
        "resolution": list(c.resolution),
        "clip_start": 0.1,
        "clip_end": 5000.0,
        "hidden_categories": list(c.hidden_categories),
    }


def _object(
    p: Part, material: str, spec: MaterialSpec, emission: dict[str, Any] | None
) -> dict[str, Any]:
    emission = dict(emission or {})
    if emission.get("emission") and emission["emission"]["color"] is None:
        # 色の決まっていない光（看板）は、材料の色で光る
        emission["emission"] = {**emission["emission"], "color": spec.color}
    return {
        "name": p.name,
        "part": p.part,
        "category": p.category,
        "role": p.role,
        "material": material,
        "bevel": BEVEL.get(p.category, 0.0) if p.role not in ("glass",) else 0.0,
        "emission": emission.get("emission"),
        "emission_gradient": emission.get("emission_gradient"),
        "vertices": p.mesh.vertices,
        "faces": [list(f) for f in p.mesh.faces],
    }


def build_scene(cfg: Config) -> dict[str, Any]:
    """条件ファイルから scene.json の中身（辞書）を作る。"""
    notes: list[str] = []
    parts = build_parts(cfg)
    ent = place_entourage(cfg)
    all_parts = parts + ent.parts
    cameras = build_cameras(cfg, parts)
    for c in cameras:
        notes.extend(c.notes)
        if c.projection == "PERSP" and c.subject_distance > FADE_START:
            notes.append(
                f"カメラ {c.name} から建物まで {c.subject_distance:.0f} m で、地面の質感を消し始める "
                f"{FADE_START:g} m より遠いです。建物の足元の地面がのっぺりします"
            )
    lighting = build_lighting(cfg, all_parts, ent.streetlights)
    notes.extend(lighting.notes)

    white = cfg.look == "white_model"
    materials: dict[str, MaterialSpec] = {}
    objects = []
    users = user_materials(cfg)
    for p in all_parts:
        name = white_material(p.category, p.role) if white else p.material
        if name not in materials:
            if white:
                materials[name] = WHITE_MATERIALS[name]
            elif name in users:
                materials[name] = users[name]
            else:
                materials[name] = DEFAULT_MATERIALS[name]
        objects.append(
            _object(p, name, materials[name], None if white else lighting.emissions.get(p.name))
        )

    table = assign_ids(objects)
    for o in objects:
        o["id"] = table.index(o["part"])
        o["id_color"] = id_raw(o["id"])
    if table.overflow:
        notes.append(table.note())

    scene = {
        "schema": SCENE_SCHEMA,
        "version": SCENE_VERSION,
        "name": cfg.name,
        "look": cfg.look,
        "render": {"engine": "CYCLES", "width": cfg.render.width, "samples": cfg.render.samples},
        "world": lighting.world,
        "ground": {"fade_start": FADE_START, "fade_end": FADE_END},
        "materials": {k: m.to_dict() for k, m in materials.items()},
        "objects": objects,
        "lights": lighting.lights,
        "cameras": [_camera(c) for c in cameras],
        "ids": {
            "levels": LEVELS,
            "parts": table.parts,
            "categories": [table.categories[p] for p in table.parts],
            "pass": dict(ID_PASS),
        },
        "notes": notes,
    }
    return _round(scene)


def write_scene(scene: dict[str, Any], path: Path) -> None:
    """scene.json を書く（一時ファイルに書いて置き換える）。"""
    write_text_atomic(path, json.dumps(scene, ensure_ascii=False, separators=(",", ":")))
