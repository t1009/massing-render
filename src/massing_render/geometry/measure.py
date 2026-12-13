"""条件ファイルから、check に使う値（面積・率・最高の高さ・台数）を測る。

決め方は docs/adr/0004 を参照。
"""

from __future__ import annotations

from dataclasses import dataclass

from massing_render.config.model import Config
from massing_render.geometry.polygon import Point, area, union_area


@dataclass(frozen=True)
class Measurements:
    """測った値。面積は m²、高さは m、率は割合（0.6 = 60%）。"""

    #: 敷地の図形から計算した面積。
    site_area_shape: float
    #: 率に使う敷地面積。
    site_area: float
    #: 率に使う敷地面積の出どころ（「資料」か「図形」）。
    site_area_from: str
    #: 計算した建築面積（本体と、建築面積に入れる立体の外形の和）。
    building_area: float
    #: 建築面積に入れた部品の名前。
    building_area_parts: tuple[str, ...]
    #: 延床面積（資料の値、なければ 建築面積 × 階数 の推定）。
    floor_area: float
    floor_area_estimated: bool
    coverage: float
    floor_area_ratio: float
    #: いちばん高い所と、その部品の名前（本体は body）。
    max_height: float
    max_height_part: str
    #: 区画から数えた台数。
    parking_count: int
    #: ポール看板の (名前, 高さ)。高さ制限の対象外として別に出す。
    sign_heights: tuple[tuple[str, float], ...]


def footprints_in_building_area(cfg: Config) -> list[tuple[str, list[Point]]]:
    """建築面積に入れる部品の (名前, 外形)。"""
    out = [("body", cfg.building.outline.value)]
    out += [(v.name, cfg.volume_outline(v)) for v in cfg.volumes if v.counts_in_building_area]
    return out


def heights(cfg: Config) -> list[tuple[str, float]]:
    """高さ制限の対象になる部品の (名前, 高さ)。本体・立体の上端・屋根の天端と勾配の高い側。"""
    out = [("body", cfg.building.height.value)]
    out += [(v.name, v.top.value) for v in cfg.volumes]
    for roof in cfg.roofs:
        top = roof.parapet_top.value
        if roof.slope is not None:
            top = max(top, roof.slope.start.value, roof.slope.end.value)
        out.append((roof.name, top))
    return out


def measure(cfg: Config) -> Measurements:
    """条件ファイルから測る。"""
    site_shape = area(cfg.site.outline.value)
    if cfg.site.area is not None:
        site_area, site_from = cfg.site.area.value, "資料"
    else:
        site_area, site_from = site_shape, "図形"

    parts = footprints_in_building_area(cfg)
    building_area = union_area([outline for _, outline in parts])

    if cfg.building.floor_area is not None:
        floor_area, estimated = cfg.building.floor_area.value, False
    else:
        floor_area, estimated = building_area * cfg.building.floors.value, True

    # 同じ高さなら先に書いたもの（本体）を出す
    top_part, top = max(heights(cfg), key=lambda x: x[1])

    parking = cfg.parking
    parking_count = sum(r.count.value for r in parking.rows) if parking else 0

    return Measurements(
        site_area_shape=site_shape,
        site_area=site_area,
        site_area_from=site_from,
        building_area=building_area,
        building_area_parts=tuple(name for name, _ in parts),
        floor_area=floor_area,
        floor_area_estimated=estimated,
        coverage=building_area / site_area,
        floor_area_ratio=floor_area / site_area,
        max_height=top,
        max_height_part=top_part,
        parking_count=parking_count,
        sign_heights=tuple((s.name, s.height.value) for s in cfg.signs),
    )
