"""名前の決まり（spec「名前の決まり」）。

名前がぶつかると、名前つきパース・重ね図・指摘の表で部品を取り違えるので、条件ファイルを
読む段階で止める。問題は ``"@パス: 内容"`` の形の行で返す（読み込み側でまとめて出す）。
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from massing_render.naming import (
    DEFAULT_MATERIAL_PREFIX,
    OUTPUT_SUFFIXES,
    RESERVED_PART_NAMES,
    fold,
    is_suffixed,
)

if TYPE_CHECKING:
    from massing_render.config.model import Config


def _part_names(cfg: Config) -> list[tuple[str, str]]:
    """絵の上に出る部品の (パス, 名前) を全部集める。"""
    out: list[tuple[str, str]] = []
    for group in ("volumes", "surroundings", "roofs", "signs", "roads"):
        for i, item in enumerate(getattr(cfg, group)):
            if item.name is not None:
                out.append((f"{group}[{i}].name", item.name))
    return out


def name_problems(cfg: Config) -> list[str]:
    """名前の問題を ``"@パス: 内容"`` の行のリストで返す。問題がなければ空。"""
    problems: list[str] = []
    parts = _part_names(cfg)

    # 1. 道具が使う名前（予約名）と、予約名に接尾辞をつけた名前
    for path, name in parts:
        for reserved in sorted(RESERVED_PART_NAMES):
            if fold(name) == reserved:
                problems.append(f"@{path}: '{name}' は道具が使う名前（予約名）なので使えません")
            elif is_suffixed(reserved, name):
                problems.append(
                    f"@{path}: '{name}' は道具が使う名前（予約名）'{reserved}' に接尾辞がついた形で、"
                    f"道具の部品と取り違えるので使えません"
                )

    # 2. 同じ名前（大文字小文字は区別しない）
    seen: dict[str, tuple[str, str]] = {}
    for path, name in parts:
        key = fold(name)
        if key in seen:
            first_path, first_name = seen[key]
            problems.append(
                f"@{path}: 名前 '{name}' が {first_path} の '{first_name}' と重なっています"
                f"（大文字小文字は区別しません）"
            )
        else:
            seen[key] = (path, name)

    # 3. ある名前に、別の名前が接尾辞つきで重なる（tower と tower_roof）
    for path_a, a in parts:
        for path_b, b in parts:
            if path_a != path_b and is_suffixed(a, b):
                problems.append(
                    f"@{path_b}: 名前 '{b}' は {path_a} の '{a}' に接尾辞がついた形で、"
                    f"取り違えのもとになります。'{a}' を含まない名前にしてください"
                )

    # 4. カメラ: 大文字小文字だけ違う名前、出力の接尾辞で終わる名前
    cam_seen: dict[str, str] = {}
    for i, cam in enumerate(cfg.cameras):
        path = f"cameras[{i}].name"
        key = fold(cam.name)
        if key in cam_seen:
            problems.append(
                f"@{path}: カメラ名 '{cam.name}' が {cam_seen[key]} と重なっています"
                f"（Windows はファイル名の大文字小文字を区別しないので、絵が上書きされます）"
            )
        else:
            cam_seen[key] = path
        for suffix in OUTPUT_SUFFIXES:
            if key.endswith(suffix):
                problems.append(
                    f"@{path}: カメラ名 '{cam.name}' は出力の接尾辞 '{suffix}' で終わり、"
                    f"作業用の画像と紛れるので使えません"
                )
    # 5. 材料: 道具の既定の材料（mr_ で始まる）と紛れる名前
    for key in cfg.materials:
        if fold(key).startswith(fold(DEFAULT_MATERIAL_PREFIX)):
            problems.append(
                f"@materials.{key}: 材料の名前は '{DEFAULT_MATERIAL_PREFIX}' で始められません"
                f"（道具の既定の材料の名前と紛れるため）"
            )
    return problems
