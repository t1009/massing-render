"""カメラの位置・向き・レンズを決める（spec「カメラ」）。

| 種類 | 決め方 |
| --- | --- |
| 目の高さ（eye） | 正面の辺の真ん中から外へ、道路の反対側の高さ 1.5 m。水平に構え、レンズのずらし（シフト）で水平線を画面の下から 1/3 に置く。建物の頂部（塔屋を含む）が入らなければ、さらに上へずらす |
| 鳥瞰（aerial） | 正面（道路側）から反時計回りに azimuth 度、見下ろす角 elevation 度。敷地全体と建物が入るいちばん近い距離 |
| 正面の平行投影（front_ortho） | 正面の辺に垂直に、平行投影。建物の幅と高さが入る大きさ |
| 自由（free） | 位置と注視点をそのまま使う |

センサーは横 36 mm で合わせる（Blender の sensor_fit = HORIZONTAL）。レンズのずらしは横の幅に対する割合。
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field

from shapely.geometry import LineString, MultiLineString
from shapely.ops import unary_union

from massing_render.config.model import Camera, Config
from massing_render.geometry.orient import Vec3, look_euler, normalize
from massing_render.geometry.parts import Part, edge_frame
from massing_render.geometry.polygon import to_shape

#: センサーの横の幅 [mm]（35mm 判）
SENSOR_WIDTH = 36.0
#: 画面の縁の余白（画面の幅・高さに対する割合）
MARGIN = 0.06
#: 目の高さ [m]
EYE_HEIGHT = 1.5
#: 道路の反対側の端から、さらに先へ立つ距離 [m]（向かいの歩道）
EYE_BEYOND_ROAD = 1.5
#: 道路がないときの、正面の辺からの距離 [m]
EYE_DEFAULT_DISTANCE = 30.0
#: 水平線をこれより下には置かない（画面の下からの割合）
MIN_HORIZON = 0.08
#: 目の高さで自動に決める焦点距離の範囲 [mm]
LENS_RANGE = (10.0, 200.0)
#: 鳥瞰・自由の既定の焦点距離 [mm]
DEFAULT_LENS = 35.0
#: 平行投影のカメラを、いちばん手前の点からどれだけ離すか [m]
ORTHO_STANDOFF = 30.0

FRAMING_CATEGORIES = ("building", "facade", "roof")


@dataclass(frozen=True)
class CameraSpec:
    """Blender に渡すカメラ。"""

    name: str
    kind: str
    projection: str  # PERSP か ORTHO
    location: Vec3
    direction: Vec3  # 見る向き（単位）
    rotation_euler: Vec3
    lens_mm: float
    shift_x: float
    shift_y: float
    ortho_scale: float | None
    aspect: float
    resolution: tuple[int, int]
    #: 目の高さの水平線の位置（画面の下からの割合）。ほかの種類は None。
    horizon: float | None = None
    #: カメラから建物の中心までの水平の距離 [m]。
    subject_distance: float = 0.0
    #: このカメラで隠す部品の分け（category）。正面の平行投影は立面図と重ねるので添景を隠す
    hidden_categories: tuple[str, ...] = ()
    notes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def sensor_width_mm(self) -> float:
        """センサーの横の幅 [mm]。"""
        return SENSOR_WIDTH


def _basis(direction: Vec3) -> tuple[Vec3, Vec3, Vec3]:
    """(前, 右, 上)。look_euler と同じ取り方（右は水平）。"""
    f = normalize(direction)
    h = math.hypot(f[0], f[1])
    r = (f[1] / h, -f[0] / h, 0.0) if h > 1e-12 else (1.0, 0.0, 0.0)
    up = (
        r[1] * f[2] - r[2] * f[1],
        r[2] * f[0] - r[0] * f[2],
        r[0] * f[1] - r[1] * f[0],
    )
    return f, r, up


def _camera_coords(location: Vec3, direction: Vec3, p: Vec3) -> tuple[float, float, float]:
    """点をカメラの (右, 上, 奥行) にする。"""
    f, r, up = _basis(direction)
    d = (p[0] - location[0], p[1] - location[1], p[2] - location[2])
    dot = lambda a, b: a[0] * b[0] + a[1] * b[1] + a[2] * b[2]  # noqa: E731
    return dot(d, r), dot(d, up), dot(d, f)


def project(cam: CameraSpec, p: Vec3) -> tuple[float, float]:
    """点を画面の (u, v) にする。u は左 0〜右 1、v は下 0〜上 1。カメラの後ろなら ValueError。"""
    x, y, depth = _camera_coords(cam.location, cam.direction, p)
    if cam.projection == "ORTHO":
        assert cam.ortho_scale is not None
        s = cam.ortho_scale
        return (x / s - cam.shift_x + 0.5, (y / s - cam.shift_y) * cam.aspect + 0.5)
    if depth <= 1e-9:
        raise ValueError(f"点 {p} がカメラ {cam.name} の後ろにあります")
    w = SENSOR_WIDTH
    h = w / cam.aspect
    xs = cam.lens_mm * x / depth
    ys = cam.lens_mm * y / depth
    return ((xs - cam.shift_x * w) / w + 0.5, (ys - cam.shift_y * w) / h + 0.5)


def _resolution(cfg: Config, aspect: float) -> tuple[int, int]:
    w = cfg.render.width
    h = int(round(w / aspect))
    return w, h - h % 2


def _framing_points(parts: Sequence[Part]) -> list[Vec3]:
    return [v for p in parts if p.category in FRAMING_CATEGORIES for v in p.mesh.vertices]


# --- 目の高さ -----------------------------------------------------------------


def _distance_across_road(
    cfg: Config, mid: tuple[float, float], n: tuple[float, float]
) -> float | None:
    """正面の辺の真ん中から外へ進んで、最初に渡る道路の向こうの端までの距離。道路がなければ None。"""
    roads = [to_shape(r.outline.value) for r in cfg.roads if r.kind == "road"]
    if not roads:
        return None
    ray = LineString([mid, (mid[0] + n[0] * 1000, mid[1] + n[1] * 1000)])
    hit = ray.intersection(unary_union(roads))
    pieces = list(hit.geoms) if isinstance(hit, MultiLineString) else [hit]
    spans = []
    for piece in pieces:
        if piece.is_empty or not isinstance(piece, LineString):
            continue
        ds = [math.hypot(x - mid[0], y - mid[1]) for x, y in piece.coords]
        spans.append((min(ds), max(ds)))
    if not spans:
        return None
    return min(spans)[1]


def _eye(cfg: Config, cam: Camera, points: list[Vec3]) -> CameraSpec:
    notes: list[str] = []
    fr = edge_frame(cfg.building.outline.value, cfg.building.front_edge)
    mid = (fr.start[0] + fr.t[0] * fr.length / 2, fr.start[1] + fr.t[1] * fr.length / 2)
    if cam.distance is not None:
        dist = cam.distance
    else:
        across = _distance_across_road(cfg, mid, fr.n)
        if across is None:
            dist = EYE_DEFAULT_DISTANCE
            notes.append(
                f"カメラ {cam.name}: 正面の先に道路（roads の kind: road）がないので、"
                f"正面の辺から {EYE_DEFAULT_DISTANCE:g} m の所に立てました"
            )
        else:
            dist = across + EYE_BEYOND_ROAD
    loc = (
        mid[0] + fr.n[0] * dist + fr.t[0] * cam.offset,
        mid[1] + fr.n[1] * dist + fr.t[1] * cam.offset,
        EYE_HEIGHT,
    )
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    center = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
    direction = normalize((center[0] - loc[0], center[1] - loc[1], 0.0))

    coords = [_camera_coords(loc, direction, p) for p in points]
    if any(d <= 0.5 for _, _, d in coords):
        raise ValueError(f"カメラ {cam.name} が建物に近すぎるか、建物の中にあります")
    xr = max(abs(x) / d for x, _, d in coords)  # 横の広がり
    y_top = max(y / d for _, y, d in coords)
    y_bottom = min(y / d for _, y, d in coords)

    w = SENSOR_WIDTH
    h = w / cam.aspect
    if cam.lens_mm is not None:
        lens = cam.lens_mm
        if lens * xr > w / 2 - MARGIN * w + 1e-9:
            notes.append(f"カメラ {cam.name}: 焦点距離 {lens:g} mm では建物の幅が入りません")
    else:
        lens = min(max((w / 2 - MARGIN * w) / xr, LENS_RANGE[0]), LENS_RANGE[1])

    while True:
        shift_h = (0.5 - cam.horizon) / cam.aspect
        shift_top = (lens * y_top + MARGIN * h - h / 2) / w
        shift = max(shift_h, shift_top)
        horizon = 0.5 - shift * cam.aspect
        bottom_ok = lens * y_bottom >= -h / 2 + shift * w + MARGIN * h - 1e-9
        if (horizon >= MIN_HORIZON - 1e-9 and bottom_ok) or cam.lens_mm is not None:
            break
        if lens <= LENS_RANGE[0]:
            # これ以上は広げられない。水平線を下限に置き、入らないことを注意にする
            shift = (0.5 - MIN_HORIZON) / cam.aspect
            horizon = MIN_HORIZON
            notes.append(
                f"カメラ {cam.name}: 焦点距離を {LENS_RANGE[0]:g} mm にしても建物が入りません。"
                f"distance を大きくしてください"
            )
            break
        lens = max(lens * 0.97, LENS_RANGE[0])
    if horizon < cam.horizon - 1e-6:
        notes.append(
            f"カメラ {cam.name}: 建物の頂部を入れるため、水平線を画面の下から "
            f"{horizon:.2f} に下げました（指定 {cam.horizon:.2f}）"
        )
    return CameraSpec(
        name=cam.name,
        kind=cam.kind,
        projection="PERSP",
        location=loc,
        direction=direction,
        rotation_euler=look_euler(direction),
        lens_mm=lens,
        shift_x=0.0,
        shift_y=shift,
        ortho_scale=None,
        aspect=cam.aspect,
        resolution=_resolution(cfg, cam.aspect),
        horizon=horizon,
        subject_distance=math.hypot(center[0] - loc[0], center[1] - loc[1]),
        notes=tuple(notes),
    )


# --- 鳥瞰 ---------------------------------------------------------------------


def _aerial(cfg: Config, cam: Camera, points: list[Vec3]) -> CameraSpec:
    site = cfg.site.outline.value
    xs = [p[0] for p in site]
    ys = [p[1] for p in site]
    target = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, 0.0)
    fr = edge_frame(cfg.building.outline.value, cfg.building.front_edge)
    phi = math.atan2(fr.n[1], fr.n[0]) + math.radians(cam.azimuth)
    el = math.radians(cam.elevation)
    to_cam = (math.cos(el) * math.cos(phi), math.cos(el) * math.sin(phi), math.sin(el))
    direction = (-to_cam[0], -to_cam[1], -to_cam[2])
    lens = cam.lens_mm or DEFAULT_LENS
    all_points = [(x, y, 0.0) for x, y in site] + points

    def make(dist: float) -> CameraSpec:
        loc = (
            target[0] + to_cam[0] * dist,
            target[1] + to_cam[1] * dist,
            target[2] + to_cam[2] * dist,
        )
        return CameraSpec(
            name=cam.name,
            kind=cam.kind,
            projection="PERSP",
            location=loc,
            direction=direction,
            rotation_euler=look_euler(direction),
            lens_mm=lens,
            shift_x=0.0,
            shift_y=0.0,
            ortho_scale=None,
            aspect=cam.aspect,
            resolution=_resolution(cfg, cam.aspect),
            subject_distance=dist * math.cos(el),
        )

    def fits(spec: CameraSpec) -> bool:
        try:
            uvs = [project(spec, p) for p in all_points]
        except ValueError:
            return False
        return all(MARGIN <= u <= 1 - MARGIN and MARGIN <= v <= 1 - MARGIN for u, v in uvs)

    if cam.distance is not None:
        return make(cam.distance)
    lo, hi = 1.0, 20000.0
    if not fits(make(hi)):
        raise ValueError(f"カメラ {cam.name}: 敷地全体が入る距離が見つかりません")
    for _ in range(80):
        mid = (lo + hi) / 2
        if fits(make(mid)):
            hi = mid
        else:
            lo = mid
    return make(hi)


# --- 正面の平行投影・自由 -----------------------------------------------------


def _front_ortho(cfg: Config, cam: Camera, points: list[Vec3]) -> CameraSpec:
    fr = edge_frame(cfg.building.outline.value, cfg.building.front_edge)
    us = [(p[0] - fr.start[0]) * fr.t[0] + (p[1] - fr.start[1]) * fr.t[1] for p in points]
    os_ = [(p[0] - fr.start[0]) * fr.n[0] + (p[1] - fr.start[1]) * fr.n[1] for p in points]
    zs = [0.0] + [p[2] for p in points]
    uc = (min(us) + max(us)) / 2
    zc = (min(zs) + max(zs)) / 2
    standoff = max(os_) + ORTHO_STANDOFF
    loc = (
        fr.start[0] + fr.t[0] * uc + fr.n[0] * standoff,
        fr.start[1] + fr.t[1] * uc + fr.n[1] * standoff,
        zc,
    )
    direction = (-fr.n[0], -fr.n[1], 0.0)
    scale = max(max(us) - min(us), (max(zs) - min(zs)) * cam.aspect) * (1 + 2 * MARGIN)
    return CameraSpec(
        name=cam.name,
        kind=cam.kind,
        projection="ORTHO",
        location=loc,
        direction=direction,
        rotation_euler=look_euler(direction),
        lens_mm=DEFAULT_LENS,
        shift_x=0.0,
        shift_y=0.0,
        ortho_scale=scale,
        aspect=cam.aspect,
        resolution=_resolution(cfg, cam.aspect),
        subject_distance=standoff,
        hidden_categories=("entourage",),
    )


def _free(cfg: Config, cam: Camera) -> CameraSpec:
    assert cam.position is not None and cam.target is not None
    loc = tuple(float(c) for c in cam.position)
    direction = normalize((cam.target[0] - loc[0], cam.target[1] - loc[1], cam.target[2] - loc[2]))
    return CameraSpec(
        name=cam.name,
        kind=cam.kind,
        projection="PERSP",
        location=loc,  # type: ignore[arg-type]
        direction=direction,
        rotation_euler=look_euler(direction),
        lens_mm=cam.lens_mm or DEFAULT_LENS,
        shift_x=0.0,
        shift_y=0.0,
        ortho_scale=None,
        aspect=cam.aspect,
        resolution=_resolution(cfg, cam.aspect),
        subject_distance=math.hypot(cam.target[0] - loc[0], cam.target[1] - loc[1]),
    )


def build_cameras(cfg: Config, parts: Sequence[Part]) -> list[CameraSpec]:
    """条件ファイルのカメラを全部決める。"""
    points = _framing_points(parts)
    out = []
    for cam in cfg.cameras:
        if cam.kind == "eye":
            out.append(_eye(cfg, cam, points))
        elif cam.kind == "aerial":
            out.append(_aerial(cfg, cam, points))
        elif cam.kind == "front_ortho":
            out.append(_front_ortho(cfg, cam, points))
        else:
            out.append(_free(cfg, cam))
    return out
