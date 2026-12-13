"""部品ごとの色分け（色の番号）。名前つきパースと checkback で、絵の画素から部品の名前を引くために使う。

- 色は 8bit の 6 段（0, 51, …, 255）に限る。3 色で 216 通り、黒（0）は背景（名前なし）で、部品は 215 まで
- 段のあいだは 51 あるので、JPEG や丸めで少しずれても近い段に戻せる。段から離れた色（縁のにじみ）は戻さない
- Blender には「段 / 255」を線形の色として渡し、表示変換なし（Raw）・縁のにじみなし・ディザなしで書き出す。
  どれかが欠けると色が戻らず名前が出ない（spec の落とし穴）
- 番号は、名前を書く部品（建物・外装・屋根・看板・周りの建物）を先に振る。色が足りなくなったら、
  後ろ（敷地・道路・添景）から名前なしにする
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

LEVELS = 6
STEP = 255 // (LEVELS - 1)
MAX_IDS = LEVELS**3 - 1
#: 段からのずれをどこまで許すか（段のあいだの半分より小さく）
TOLERANCE = 12

#: 名前つきパースで縁取りと名前を書く部品の分け（category）。この順に番号を振る
LABELED_CATEGORIES = ("building", "facade", "roof", "sign", "surrounding")
#: 番号を振らない分け（背景と同じ扱い）
UNNAMED_CATEGORIES = ("ground",)

#: 色分けの書き出しの設定（Blender に渡す）
ID_PASS = {"view_transform": "Raw", "filter_width": 0.01, "dither": 0.0, "samples": 1}


def id_rgb(i: int) -> tuple[int, int, int]:
    """番号 → 8bit の色。"""
    return ((i // LEVELS**2) % LEVELS * STEP, (i // LEVELS) % LEVELS * STEP, i % LEVELS * STEP)


def id_raw(i: int) -> tuple[float, float, float]:
    """番号 → Blender に渡す線形の色（0〜1）。表示変換なしで書き出すと id_rgb になる。"""
    r, g, b = id_rgb(i)
    return (r / 255, g / 255, b / 255)


def _level(c: int) -> int | None:
    k = round(c / STEP)
    return k if abs(c - k * STEP) <= TOLERANCE else None


def index_of_rgb(rgb: Iterable[int]) -> int | None:
    """8bit の色 → 番号。どれかの色が段から離れていれば None。"""
    out = 0
    for c in rgb:
        k = _level(int(c))
        if k is None:
            return None
        out = out * LEVELS + k
    return out


@dataclass
class IdTable:
    """番号の表。parts[i - 1] が番号 i の部品。"""

    parts: list[str] = field(default_factory=list)
    #: 色が足りず名前なしにした部品
    overflow: list[str] = field(default_factory=list)
    #: 部品 → 分け（category）
    categories: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_scene(cls, ids: Mapping[str, Any]) -> IdTable:
        """scene.json の ids から表を作る。"""
        parts = list(ids["parts"])
        return cls(parts, [], dict(zip(parts, ids["categories"], strict=True)))

    def index(self, part: str) -> int:
        """部品の番号。名前なしは 0。"""
        try:
            return self.parts.index(part) + 1
        except ValueError:
            return 0

    def name(self, i: int) -> str | None:
        """番号の部品。0 や表にない番号は None。"""
        return self.parts[i - 1] if 1 <= i <= len(self.parts) else None

    def note(self) -> str:
        """色が足りなかったときの注意。"""
        if not self.overflow:
            return ""
        shown = "・".join(self.overflow[:10]) + ("ほか" if len(self.overflow) > 10 else "")
        return (
            f"部品が色分けの色の数（{MAX_IDS}）を超えたので、{len(self.overflow)} 個を名前なしにしました"
            f"（{shown}）"
        )


def assign_ids(objects: Iterable[Mapping[str, Any]]) -> IdTable:
    """オブジェクトの並びから番号を振る。同じ part の物（窓枠とガラス）は同じ番号。"""
    order: dict[str, int] = {}
    categories: dict[str, str] = {}
    for k, o in enumerate(objects):
        if o["category"] in UNNAMED_CATEGORIES or o["part"] in order:
            continue
        cat = o["category"]
        rank = (
            LABELED_CATEGORIES.index(cat) if cat in LABELED_CATEGORIES else len(LABELED_CATEGORIES)
        )
        order[o["part"]] = rank * 100000 + k
        categories[o["part"]] = cat
    ranked = sorted(order, key=order.__getitem__)
    return IdTable(ranked[:MAX_IDS], ranked[MAX_IDS:], categories)
