"""pdf の結果の型（線・斜めの線・ハッチング・文字・ページの結果）。座標は紙の mm。"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

REPORT = "pdf.md"
JSON = "pdf.json"
ZOOM = "zoom.png"
#: 目盛りの余白 [画素]
RULER = 56


@dataclass
class Line:
    """縦か横の線。座標は紙の mm。"""

    no: str
    orient: str
    pos: float
    start: float
    end: float
    dashed: bool = False
    #: 文字の枠の線かもしれないとき、その文字
    frame_of: str | None = None
    #: 塗った細い四角形の真ん中にした線なら、その幅 [mm]（太い線か、細い壁の塗り）。ふつうの線は 0
    width: float = 0.0

    @property
    def length(self) -> float:
        return self.end - self.start

    def pos_m(self, scale: int) -> float:
        return self.pos * scale / 1000

    def length_m(self, scale: int) -> float:
        return self.length * scale / 1000

    def kind(self) -> str:
        return "破線" if self.dashed else "実線"


@dataclass
class SlantLine:
    """斜めの線。座標は紙の mm。端は左から右の順。"""

    no: str
    x0: float
    y0: float
    x1: float
    y1: float
    dashed: bool = False
    #: 塗った細い平行四辺形（太い斜めの線の書き出し）の真ん中にした線なら、その幅 [mm]。ふつうの線は 0
    width: float = 0.0

    @property
    def length(self) -> float:
        return math.hypot(self.x1 - self.x0, self.y1 - self.y0)

    @property
    def angle(self) -> float:
        """x の向きから左回りの角度 [度]（0 以上 180 未満）。"""
        return math.degrees(math.atan2(self.y1 - self.y0, self.x1 - self.x0)) % 180

    def length_m(self, scale: int) -> float:
        return self.length * scale / 1000

    def kind(self) -> str:
        return "破線" if self.dashed else "実線"


@dataclass
class Hatch:
    """ハッチング（短い平行な斜めの線の並び）。斜めの線の表には入れず、1つにまとめる。座標は紙の mm。"""

    no: str
    #: 線の向き [度]（x の向きから左回り、0 以上 180 未満）
    angle: float
    count: int
    #: 線と直角の向きの間隔（真ん中の値）[mm]
    pitch: float
    x0: float
    y0: float
    x1: float
    y1: float
    #: まとめた線の端 (x0, y0, x1, y1) [mm]。表には出さず、JSON に残す
    lines: list[tuple[float, float, float, float]] = field(default_factory=list, repr=False)


@dataclass
class TextItem:
    """文字。座標は紙の mm（x0 は左端、x・y は真ん中）。"""

    text: str
    x0: float
    x: float
    y: float
    number: float | None


@dataclass
class PdfResult:
    path: Path
    page: int
    pages: int
    size: tuple[float, float]
    box: tuple[float, float, float, float]
    #: 表示の向きから時計回りに回した角度
    turned: int
    scale: int | None
    scales_found: list[int]
    lines: list[Line]
    words: list[TextItem]
    messages: list[str]
    out: Path
    zoom: Path
    report: Path
    json: Path
    #: 拡大画像の 1 mm の画素の数
    px_per_mm: float = 0.0
    files: list[Path] = field(default_factory=list)
    slants: list[SlantLine] = field(default_factory=list)
    hatches: list[Hatch] = field(default_factory=list)

    def to_pixel(self, x: float, y: float) -> tuple[int, int]:
        """紙の mm → 拡大画像の画素。"""
        x0, _, _, y1 = self.box
        return (
            round(RULER + (x - x0) * self.px_per_mm),
            round(RULER + (y1 - y) * self.px_per_mm),
        )
