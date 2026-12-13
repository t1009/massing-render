"""checkback の結果の型（書き込み・読み取りの結果）と、出力のファイル名。"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

OUT_PREFIX = "checkback_"
TABLE = "checkback.md"
MARKER = "checkback_manifest.json"
NUMBERED = "numbered.png"

CAUSES = (
    "考えられる原因: 書き込みが絵の大きな割合を占めている（大きな塗り・枠）／"
    "別の版の絵に書き込んでいる（書き出し直す前や後の絵）／"
    "切れた絵（一部だけを切り抜いた・写した）。"
    "書き出した名前つきパースの全体に、色のついたペンで書き込んでもらってください"
)


class CheckbackError(Exception):
    """読み取れない（どのカメラとも合わない・出力先が使えない・表を上書きできない）。"""


@dataclass
class Note:
    """取り出した書き込み1つ。座標は元の絵の画素。"""

    no: int
    #: "囲み" か "線"
    kind: str
    #: (x0, y0, x1, y1)。x1・y1 も含む
    box: tuple[int, int, int, int]
    #: 下の部品。色分けがなければ None
    parts: list[str] | None
    #: 下に部品がないとき、いちばん近い部品
    nearest: str | None = None
    position: str = ""
    #: 切り抜きのファイル名（出力先からの相対）
    crop: str = ""

    def parts_text(self) -> str:
        """表の「下の部品」の欄。"""
        if self.parts is None:
            return "引けない（色分けがない）"
        if self.parts:
            return "、".join(self.parts)
        return f"なし（近いのは {self.nearest}）" if self.nearest else "なし"


@dataclass
class CheckbackResult:
    """読み取りの結果。"""

    out: Path
    camera: str
    #: 合わせた元の絵（名前つきパースか本番の絵）
    reference: Path
    #: "伸ばし" か "特徴点"
    method: str
    #: 書き込みの画像 → 元の絵 の 2×3 の行列
    matrix: np.ndarray
    #: 合わせの差（元の絵が写っている所の画素のうち、違う画素の割合）
    score: float
    notes: list[Note] = field(default_factory=list)
    #: 注意
    messages: list[str] = field(default_factory=list)


def default_out(render: Path, image: Path) -> Path:
    """既定の出力先（書き出しフォルダの中の専用フォルダ）。"""
    return Path(render) / f"{OUT_PREFIX}{Path(image).stem}"
