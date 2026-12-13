"""判定の結果の型。"""

from __future__ import annotations

import enum
from dataclasses import dataclass


class Level(enum.IntEnum):
    """判定。数が大きいほど悪い。"""

    OK = 0
    WARN = 1
    NG = 2

    @property
    def label(self) -> str:
        """レポートに書く名前。"""
        return {Level.OK: "OK", Level.WARN: "要確認", Level.NG: "NG"}[self]


@dataclass(frozen=True)
class Finding:
    """判定の1行。"""

    #: spec「check」の項目番号（1〜13）。
    no: int
    #: 項目の名前。
    item: str
    level: Level
    message: str


def worst(findings: list[Finding]) -> Level:
    """いちばん悪い判定。行がなければ OK。"""
    return max((f.level for f in findings), default=Level.OK)
