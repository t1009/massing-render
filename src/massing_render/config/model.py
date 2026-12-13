"""条件ファイルの型（spec「書く項目」）。

座標はメートルで、図面の座標をそのまま使う（x が右、y が上）。
資料から拾う値は ``Sourced[...]``（値と根拠）で受ける。見せ方のための値（カメラ・光・見た目）は
資料の値ではないので、ふつうの値で受ける。

型の中で決めきれない検査（辺の番号が外形にあるか、名前がぶつからないか、など）は、
``"@パス: 内容"`` の形の行にまとめて ValueError で出す。読み込み側（load.py）がパスを組み立てて
1行ずつ見せる。
"""

from __future__ import annotations

import datetime as dt
import math
import re
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from massing_render.config.names import name_problems
from massing_render.config.sourced import Sourced
from massing_render.geometry.polygon import Point, clean_ring, edge_length, inset, is_simple

# --- 小さな型 -----------------------------------------------------------------

NAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]*$"
#: 部品・カメラ・物件の名前。半角英数字と _ -（先頭は英数字）。
Name = Annotated[str, StringConstraints(pattern=NAME_PATTERN)]

Point3 = tuple[float, float, float]
NonNeg = Annotated[float, Field(ge=0)]
Positive = Annotated[float, Field(gt=0)]
PosInt = Annotated[int, Field(gt=0)]
NonNegInt = Annotated[int, Field(ge=0)]


#: 同じ点とみなす距離 [m]
SAME_POINT = 1e-6


def _ring(points: list[Point]) -> list[Point]:
    pts = clean_ring(points)
    if len(pts) < 3:
        raise ValueError(f"外形は3点以上で書いてください（{len(pts)}点しかありません）")
    for i, p in enumerate(pts):
        q = pts[(i + 1) % len(pts)]
        if math.dist(p, q) < SAME_POINT:
            # 黙って落とすと辺の番号（front_edge・road_edges）がずれるので、止める
            raise ValueError(
                f"外形に同じ点が続いています（{i + 1}番目と{(i + 1) % len(pts) + 1}番目: "
                f"[{p[0]:g}, {p[1]:g}]）。重なった点を1つ消してください（辺の番号が変わります）"
            )
    if not is_simple(pts):
        raise ValueError(
            "外形の辺どうしが交差しているか、面積がありません。点の順番を確かめてください"
        )
    return pts


#: 外形の点の並び（3点以上、辺が交差しない）。最後に最初の点が繰り返されていれば落とす。
Ring = Annotated[list[Point], AfterValidator(_ring)]


def _range(r: tuple[float, float]) -> tuple[float, float]:
    if not r[0] < r[1]:
        raise ValueError(
            f"範囲は [始まり, 終わり] の順で、始まり < 終わり にしてください（{list(r)}）"
        )
    return r


#: [始まり, 終わり] の範囲（メートル）。
Range = Annotated[tuple[float, float], AfterValidator(_range)]


def _coverage(v: float) -> float:
    if not 0 < v <= 1:
        raise ValueError(f"建ぺい率は割合で書いてください（60% なら 0.6）。入力: {v}")
    return v


def _floor_area_ratio(v: float) -> float:
    if not 0 < v <= 20:
        raise ValueError(f"容積率は割合で書いてください（200% なら 2.0）。入力: {v}")
    return v


_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _color(v: str) -> str:
    if not _COLOR.match(v):
        raise ValueError(f"色は #RRGGBB の形で書いてください（例 #D8D4CC）。入力: {v!r}")
    return v.upper()


def _aware(v: dt.datetime) -> dt.datetime:
    if v.tzinfo is None or v.utcoffset() is None:
        raise ValueError(
            "日時にはタイムゾーンを書いてください（例 2026-06-21 14:00:00+09:00）。"
            "太陽の位置は世界時で計算するため"
        )
    return v


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


def _edge_problem(path: str, index: int, n_edges: int, what: str) -> str | None:
    if index >= n_edges:
        return (
            f"@{path}: 辺の番号 {index} は{what}にありません（{n_edges} 辺なので 0〜{n_edges - 1}）"
        )
    return None


# --- 敷地・法令 ---------------------------------------------------------------


class Site(_Base):
    """敷地。"""

    outline: Sourced[Ring]
    #: 登記の面積 [m²]。図形の面積と突き合わせる。
    registered_area: Sourced[Positive] | None = None
    #: 資料（建築概要など）の敷地面積 [m²]。あれば建ぺい率・容積率に使う。
    area: Sourced[Positive] | None = None
    #: 図形の面積と登記の面積の差の許容（登記の面積に対する割合）。
    area_tolerance: float = Field(default=0.01, ge=0, le=1)
    #: 道路に面した辺の番号。
    road_edges: list[Annotated[int, Field(ge=0)]] = []
    #: 真北の向き。図面の上（+y）から時計回りの度。
    north: Sourced[float] | None = None

    @model_validator(mode="after")
    def _check_edges(self) -> Site:
        n = len(self.outline.value)
        problems = [
            p
            for i, e in enumerate(self.road_edges)
            if (p := _edge_problem(f"road_edges[{i}]", e, n, "敷地の外形"))
        ]
        if problems:
            raise ValueError("\n".join(problems))
        return self


class Law(_Base):
    """法令の上限。"""

    #: 建ぺい率の上限（割合。60% なら 0.6）。
    coverage_max: Sourced[Annotated[float, AfterValidator(_coverage)]]
    #: 容積率の上限（割合。200% なら 2.0）。
    floor_area_ratio_max: Sourced[Annotated[float, AfterValidator(_floor_area_ratio)]]
    #: 高さの制限 [m]。
    height_max: Sourced[Positive] | None = None


# --- 建物・外装 ---------------------------------------------------------------

FacadeKind = Literal["glass", "canopy", "louver", "sign", "panel"]

#: 外装の壁から外への出の既定 [m]。ガラスは窓枠・方立の出。
FACADE_DEFAULT_DEPTH: dict[str, float] = {
    "glass": 0.08,
    "canopy": 1.0,
    "louver": 0.15,
    "sign": 0.12,
    "panel": 0.03,
}


class Facade(_Base):
    """外装。本体の外形の辺に沿って貼る。"""

    #: 本体の外形の辺の番号。
    edge: int = Field(ge=0)
    #: 辺の始点からの範囲 [m]。
    along: Sourced[Range]
    #: 地面からの高さの範囲 [m]。
    z: Sourced[Range]
    kind: FacadeKind
    #: ガラスを方立で割る枚数。
    panes: int | None = Field(default=None, ge=1)
    #: 壁から外への出 [m]。書かなければ種類ごとの既定（FACADE_DEFAULT_DEPTH）。
    depth: Sourced[Positive] | None = None
    #: ルーバーの羽の間隔 [m]。
    pitch: float | None = Field(default=None, gt=0)
    material: str | None = None

    @model_validator(mode="after")
    def _kind_specific(self) -> Facade:
        problems = []
        if self.panes is not None and self.kind != "glass":
            problems.append("@panes: 方立で割る枚数はガラス（kind: glass）にだけ書けます")
        if self.pitch is not None and self.kind != "louver":
            problems.append("@pitch: 羽の間隔はルーバー（kind: louver）にだけ書けます")
        if problems:
            raise ValueError("\n".join(problems))
        return self

    @property
    def projection(self) -> float:
        """壁から外への出 [m]。"""
        return self.depth.value if self.depth is not None else FACADE_DEFAULT_DEPTH[self.kind]


class Building(_Base):
    """建物の本体。"""

    outline: Sourced[Ring]
    #: 地面から本体の天端までの高さ [m]。
    height: Sourced[Positive]
    floors: Sourced[PosInt]
    #: 正面の辺の番号。
    front_edge: int = Field(ge=0)
    #: 資料の延床面積 [m²]。なければ容積率は 建築面積 × 階数 で推定する。
    floor_area: Sourced[Positive] | None = None
    #: 資料の建築面積 [m²]。計算した建築面積と突き合わせる。
    building_area: Sourced[Positive] | None = None
    material: str | None = None
    facades: list[Facade] = []

    @model_validator(mode="after")
    def _check_edges(self) -> Building:
        pts = self.outline.value
        n = len(pts)
        problems = []
        if p := _edge_problem("front_edge", self.front_edge, n, "本体の外形"):
            problems.append(p)
        for i, f in enumerate(self.facades):
            if p := _edge_problem(f"facades[{i}].edge", f.edge, n, "本体の外形"):
                problems.append(p)
                continue
            length = edge_length(pts, f.edge)
            lo, hi = f.along.value
            if lo < -1e-9 or hi > length + 1e-9:
                problems.append(
                    f"@facades[{i}].along: 範囲 {[lo, hi]} が辺 {f.edge} の長さ "
                    f"{length:g} m を超えています（0〜{length:g}）"
                )
        if problems:
            raise ValueError("\n".join(problems))
        return self


# --- 立体・屋根・看板 ---------------------------------------------------------

VolumeKind = Literal["box", "upper_floor", "penthouse", "canopy", "piloti_roof", "annex"]


class Volume(_Base):
    """本体の外形と高さで表せない形を足す箱（2階・塔屋・庇・ピロティの屋根・別棟）。"""

    name: Name
    kind: VolumeKind = "box"
    #: 外形。inset とどちらか一方を書く。
    outline: Sourced[Ring] | None = None
    #: 本体の外形を内側に縮める距離 [m]。outline とどちらか一方を書く。
    inset: Sourced[Positive] | None = None
    bottom: Sourced[NonNeg]
    top: Sourced[Positive]
    material: str | None = None
    #: 外周の壁の厚さ [m]。書くと外周の壁だけの箱（中が空く）になる。
    shell: float | None = Field(default=None, gt=0)
    #: 建築面積に入れるか。書かなければ、庇（canopy）は入れず、ほかは入れる。
    in_building_area: bool | None = None
    #: 本体の外形の外に出る理由。
    reason: str | None = None

    @model_validator(mode="after")
    def _check(self) -> Volume:
        problems = []
        if (self.outline is None) == (self.inset is None):
            problems.append(
                "@: outline（外形）と inset（本体を縮める距離）のどちらか一方を書いてください"
            )
        if self.bottom.value >= self.top.value:
            problems.append(f"@: 下端 {self.bottom.value:g} m が上端 {self.top.value:g} m 以上です")
        if problems:
            raise ValueError("\n".join(problems))
        return self

    @property
    def counts_in_building_area(self) -> bool:
        """建築面積に入れるなら True。"""
        if self.in_building_area is not None:
            return self.in_building_area
        return self.kind != "canopy"


class RoofSlope(_Base):
    """勾配屋根の勾配。起点の辺から、反対側へ向かって高さが変わる。"""

    #: 起点の辺の番号（屋根を載せる部品の外形の辺）。
    edge: int = Field(ge=0)
    #: 起点の辺での高さ [m]。
    start: Sourced[NonNeg]
    #: 起点の辺からいちばん遠い所での高さ [m]。
    end: Sourced[NonNeg]


class Roof(_Base):
    """パラペットで囲った屋根。"""

    name: Name
    #: どの部品の上か。本体なら body、立体ならその名前。
    on: str
    #: パラペットの天端 [m]。
    parapet_top: Sourced[Positive]
    slope: RoofSlope | None = None


class PoleSign(_Base):
    """ポール看板。"""

    name: Name
    position: Sourced[Point]
    #: 地面から天端までの高さ [m]。
    height: Sourced[Positive]
    #: 板の幅と高さ [m]。
    board: Sourced[tuple[Positive, Positive]]

    @model_validator(mode="after")
    def _board_below_top(self) -> PoleSign:
        if self.board.value[1] >= self.height.value:
            raise ValueError(
                f"@board: 板の高さ {self.board.value[1]:g} m が看板の高さ "
                f"{self.height.value:g} m 以上です（板はポールの上に載せる）"
            )
        return self


# --- 駐車場・道路・周り -------------------------------------------------------


class ParkingRow(_Base):
    """駐車区画の列。"""

    #: 列の端の角。
    origin: Sourced[Point]
    #: 列が並ぶ向き（+x から反時計回りの度）。区画は並ぶ向きの左側へ伸びる。
    angle: float = 0.0
    count: Sourced[NonNegInt]
    width: Sourced[Positive]
    depth: Sourced[Positive]


class Parking(_Base):
    """駐車場。"""

    rows: list[ParkingRow] = []
    #: 資料の台数。区画から数えた台数と突き合わせる。
    count: Sourced[NonNegInt] | None = None


class Road(_Base):
    """道路・歩道。"""

    name: Name | None = None
    kind: Literal["road", "sidewalk"] = "road"
    outline: Sourced[Ring]
    #: 歩道の段差 [m]。
    step: Sourced[NonNeg] | None = None


class Surrounding(_Base):
    """敷地の外の建物（見せ方のための飾り）。地図や航空写真から取ったときは仮置きにする。"""

    name: Name
    outline: Sourced[Ring]
    height: Sourced[Positive]


# --- 見せ方（段階2で細かくする） ---------------------------------------------


#: 素材集の質感の名前（assets/catalog.py の TEXTURES と同じ。テストで突き合わせる）。
#: 板・タイル・れんがのような継ぎ目や縞の入る素材は、資料にない割付に見えるので入れない
TextureName = Literal["asphalt", "concrete", "grass", "plaster"]


class Material(_Base):
    """材料。"""

    color: Annotated[str, AfterValidator(_color)]
    #: 素材集の質感の名前。
    texture: TextureName | None = None
    #: 素材の明暗の強さ（0〜1）。材料の色を保ち、素材の明暗だけ使う。
    texture_strength: float = Field(default=0.5, ge=0, le=1)
    #: 凹凸の強さ。
    bump: float = Field(default=0.0, ge=0)


CameraKind = Literal["eye", "aerial", "front_ortho", "free"]


class Camera(_Base):
    """カメラ。書かない項目は、形から決める（geometry/camera.py）。"""

    name: Name
    #: 目の高さ・鳥瞰・正面の平行投影・自由。
    kind: CameraKind
    #: 横縦の比（1.0〜3.0）。
    aspect: float = Field(default=1.6, ge=1.0, le=3.0)
    #: レンズの焦点距離 [mm]（35mm 判）。目の高さは書かなければ建物が入るように決める。
    lens_mm: float | None = Field(default=None, gt=0)
    #: 目の高さ: 正面の辺からの距離 [m]。書かなければ道路の反対側。
    #: 鳥瞰: 注視点からの距離 [m]。書かなければ敷地全体が入るように決める。
    distance: float | None = Field(default=None, gt=0)
    #: 目の高さ: 正面の辺に沿って横へずらす量 [m]（辺の向きが正）。
    offset: float = 0.0
    #: 目の高さ: 水平線を画面の下から何割の所に置くか。建物の頂部が入らなければ下げる。
    horizon: float = Field(default=1 / 3, gt=0, lt=1)
    #: 鳥瞰: 正面（道路側）から反時計回りに何度回った所から見るか。
    azimuth: float = 30.0
    #: 鳥瞰: 見下ろす角度 [度]。
    elevation: float = Field(default=35.0, gt=0, lt=90)
    #: 自由のカメラの位置と注視点 [m]。
    position: Point3 | None = None
    target: Point3 | None = None

    @model_validator(mode="after")
    def _free_needs_position(self) -> Camera:
        if self.kind == "free" and (self.position is None or self.target is None):
            raise ValueError("@: 自由のカメラ（kind: free）には position と target が要ります")
        return self


class Light(_Base):
    """光。日時と緯度経度から太陽の位置を計算する（段階2）。"""

    #: 日時。タイムゾーンが要る（2026-06-21 14:00:00+09:00）。
    when: Annotated[dt.datetime, AfterValidator(_aware)]
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    mode: Literal["day", "night"] = "day"


class Entourage(_Base):
    """添景（車・人・木・電柱）。資料の値ではないので根拠は要らない。"""

    #: 駐車区画のうち車を置く割合（0〜1）。
    cars: float = Field(default=0.6, ge=0, le=1)
    #: 車を置く区画と色を選ぶ乱数の種。同じ種なら毎回同じ並びになる。
    seed: int = 1
    #: 人の位置。
    people: list[Point] = []
    #: 木の位置。
    trees: list[Point] = []
    #: 道路に面した辺に沿って電柱を立てるか。夜は電柱に街灯を付ける。
    utility_poles: bool = True
    #: 電柱の間隔 [m]。
    pole_spacing: float = Field(default=30.0, gt=0)


class RenderSettings(_Base):
    """書き出しの設定。"""

    #: 画像の横の画素数。縦はカメラの横縦の比から決める。
    width: int = Field(default=1920, ge=320, le=8192)
    #: レンダリングのサンプル数。
    samples: int = Field(default=64, ge=1, le=4096)


# --- 全体 ---------------------------------------------------------------------


class Config(_Base):
    """条件ファイル全体。"""

    #: 物件の名前（半角英数字）。出力フォルダの名前にも使う。
    name: Name
    description: str = ""
    site: Site
    law: Law
    building: Building
    volumes: list[Volume] = []
    roofs: list[Roof] = []
    signs: list[PoleSign] = []
    parking: Parking | None = None
    roads: list[Road] = []
    surroundings: list[Surrounding] = []
    materials: dict[Name, Material] = {}
    cameras: list[Camera] = []
    light: Light | None = None
    #: ふつう（normal）か白模型（white_model）か。
    look: Literal["normal", "white_model"] = "normal"
    entourage: Entourage = Entourage()
    render: RenderSettings = RenderSettings()
    #: 資料一覧のファイル（条件ファイルからの相対パス）。
    documents: str | None = None
    #: 重ね図に使う図面（段階4で型にする）。
    drawings: list[dict[str, Any]] = []
    #: 地面の写真（段階5で型にする）。
    aerial: dict[str, Any] | None = None

    @model_validator(mode="after")
    def _check_references(self) -> Config:
        problems: list[str] = []
        problems += self._roof_problems()
        problems += self._material_problems()
        problems += name_problems(self)
        if problems:
            raise ValueError("\n".join(problems))
        return self

    def volume(self, name: str) -> Volume | None:
        """名前で立体を引く（完全一致）。"""
        return next((v for v in self.volumes if v.name == name), None)

    def volume_outline(self, v: Volume) -> list[Point]:
        """立体の外形。inset なら本体の外形を縮めて作る。"""
        if v.outline is not None:
            return v.outline.value
        assert v.inset is not None
        return inset(self.building.outline.value, v.inset.value)

    def base_top(self, part: str) -> float | None:
        """屋根を載せる部品（body か立体の名前）の天端 [m]。なければ None。"""
        if part == "body":
            return self.building.height.value
        v = self.volume(part)
        return v.top.value if v is not None else None

    def _roof_problems(self) -> list[str]:
        problems = []
        for i, roof in enumerate(self.roofs):
            top = self.base_top(roof.on)
            if top is not None and roof.parapet_top.value < top:
                problems.append(
                    f"@roofs[{i}].parapet_top: パラペット天端 {roof.parapet_top.value:g} m が "
                    f"'{roof.on}' の天端 {top:g} m より低いです"
                )
            if roof.on == "body":
                outline: list[Point] = self.building.outline.value
            elif (v := self.volume(roof.on)) is not None:
                try:
                    outline = self.volume_outline(v)
                except ValueError as e:
                    problems.append(f"@roofs[{i}].on: '{roof.on}' の外形を作れません（{e}）")
                    continue
            else:
                names = ", ".join(["body", *(v.name for v in self.volumes)])
                problems.append(
                    f"@roofs[{i}].on: '{roof.on}' という部品はありません（使える名前: {names}）"
                )
                continue
            if roof.slope is not None and (
                p := _edge_problem(
                    f"roofs[{i}].slope.edge", roof.slope.edge, len(outline), f"'{roof.on}' の外形"
                )
            ):
                problems.append(p)
        return problems

    def _material_problems(self) -> list[str]:
        refs: list[tuple[str, str | None]] = [("building.material", self.building.material)]
        refs += [
            (f"building.facades[{i}].material", f.material)
            for i, f in enumerate(self.building.facades)
        ]
        refs += [(f"volumes[{i}].material", v.material) for i, v in enumerate(self.volumes)]
        problems = []
        for path, ref in refs:
            if ref is not None and ref not in self.materials:
                known = ", ".join(self.materials) or "（materials に何もありません）"
                problems.append(
                    f"@{path}: 材料 '{ref}' が materials にありません（あるもの: {known}）"
                )
        return problems
