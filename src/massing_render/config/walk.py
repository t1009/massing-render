"""条件ファイルの中の、根拠つきの値（Sourced）を全部たどる。

レポートの「全部の値の一覧」と、check の 8〜11（根拠・突き合わせ・資料一覧）がここを使う。
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from pydantic import BaseModel

from massing_render.config.sourced import Sourced


def _label(item: Any, index: int) -> str:
    # 名前のある部品は番号でなく名前で示す（レポートで読みやすいように）
    name = getattr(item, "name", None)
    return name if isinstance(name, str) and name else str(index)


def iter_sourced(model: BaseModel, prefix: str = "") -> Iterator[tuple[str, Sourced[Any]]]:
    """(パス, 値) を書いた順に返す。パスは ``building.height``、``volumes[tower].top`` の形。"""
    for field in type(model).model_fields:
        value = getattr(model, field)
        path = f"{prefix}.{field}" if prefix else field
        yield from _walk(value, path)


def _walk(value: Any, path: str) -> Iterator[tuple[str, Sourced[Any]]]:
    if isinstance(value, Sourced):
        yield path, value
    elif isinstance(value, BaseModel):
        yield from iter_sourced(value, path)
    elif isinstance(value, list):
        for i, item in enumerate(value):
            yield from _walk(item, f"{path}[{_label(item, i)}]")
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from _walk(item, f"{path}.{key}")
