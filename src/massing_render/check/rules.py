"""check の判定（spec「check」の 1〜13）。

どの判定も ``(Context) → list[Finding]`` の関数で、項目ごとに少なくとも1行を返す
（問題がなければ OK の1行）。
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from massing_render.check.findings import Finding, Level
from massing_render.config.documents import DocumentIndex
from massing_render.config.model import Config
from massing_render.config.sourced import Sourced, SourceRef, SourceStatus
from massing_render.geometry.entourage import Body, Entourage, circle, place_entourage
from massing_render.geometry.measure import Measurements
from massing_render.geometry.parts import POLE_SIGN_RADIUS
from massing_render.geometry.polygon import outside_area, overlap_area

#: 率・高さの比較の許容差。浮動小数点の誤差で「ちょうど上限」が NG にならないようにする。
EPS = 1e-9
#: 資料の建築面積と計算した建築面積の差の許容 [m²]（資料は 0.01 m² 単位で丸めてあるため）。
BUILDING_AREA_TOLERANCE = 0.01


@dataclass(frozen=True)
class Context:
    """判定に使うもの。"""

    config: Config
    documents: DocumentIndex | None
    measurements: Measurements
    #: 全部の根拠つきの値 (パス, 値)。
    values: tuple[tuple[str, Sourced[Any]], ...]


def m2(v: float) -> str:
    """面積の書き方。「²」は Windows の cp932 で書けないので「㎡」を使う。"""
    return f"{v:,.2f} ㎡"


def pct(v: float) -> str:
    """割合を百分率で書く。"""
    return f"{v * 100:.2f}%"


def limit_pct(v: float) -> str:
    """上限の割合を百分率で書く（0.6 → 60%）。"""
    return f"{round(v * 100, 6):g}%"


# --- 1 建物の位置 ------------------------------------------------------------


def check_position(ctx: Context) -> list[Finding]:
    """1. 本体と立体が敷地の中に収まっているか。外に出れば NG（理由があっても）。"""
    cfg = ctx.config
    site = cfg.site.outline.value
    parts = [("本体", cfg.building.outline.value)]
    parts += [(f"立体 {v.name}", cfg.volume_outline(v)) for v in cfg.volumes]
    out = []
    for label, outline in parts:
        a = outside_area(outline, site)
        if a > 0:
            out.append(
                Finding(1, "建物の位置", Level.NG, f"{label} が敷地の外に {m2(a)} 出ています")
            )
    if not out:
        out.append(
            Finding(1, "建物の位置", Level.OK, f"本体と立体 {len(cfg.volumes)} 個は敷地の中です")
        )
    return out


# --- 2 本体の外の立体 ---------------------------------------------------------


def check_volumes_outside_body(ctx: Context) -> list[Finding]:
    """2. 本体の外形の外に出る立体は理由を求める。理由がなければ要確認。"""
    cfg = ctx.config
    body = cfg.building.outline.value
    out = []
    for v in cfg.volumes:
        a = outside_area(cfg.volume_outline(v), body)
        if a <= 0:
            continue
        if v.reason:
            out.append(
                Finding(
                    2,
                    "本体の外の立体",
                    Level.OK,
                    f"立体 {v.name} は本体の外に {m2(a)} 出ます。理由: {v.reason}",
                )
            )
        else:
            out.append(
                Finding(
                    2,
                    "本体の外の立体",
                    Level.WARN,
                    f"立体 {v.name} は本体の外に {m2(a)} 出ますが、理由（reason）がありません",
                )
            )
    if not out:
        out.append(Finding(2, "本体の外の立体", Level.OK, "本体の外に出る立体はありません"))
    return out


# --- 3 敷地の面積 -------------------------------------------------------------


def check_site_area(ctx: Context) -> list[Finding]:
    """3. 図形から計算した敷地の面積と登記の面積が、許容の中で合うか。"""
    cfg, m = ctx.config, ctx.measurements
    reg = cfg.site.registered_area
    if reg is None:
        return [
            Finding(
                3,
                "敷地の面積",
                Level.WARN,
                f"登記の面積（site.registered_area）がないので確かめられません（図形は {m2(m.site_area_shape)}）",
            )
        ]
    diff = abs(m.site_area_shape - reg.value)
    tol = cfg.site.area_tolerance
    level = Level.OK if diff <= tol * reg.value + EPS else Level.WARN
    msg = (
        f"図形 {m2(m.site_area_shape)}、登記 {m2(reg.value)}、差 {m2(diff)}"
        f"（{pct(diff / reg.value)}、許容 {limit_pct(tol)}）"
    )
    return [Finding(3, "敷地の面積", level, msg)]


# --- 4 建ぺい率 ---------------------------------------------------------------


def check_coverage(ctx: Context) -> list[Finding]:
    """4. 建築面積 ÷ 敷地面積 が上限以下か。資料の建築面積があれば計算と突き合わせる。"""
    cfg, m = ctx.config, ctx.measurements
    limit = cfg.law.coverage_max.value
    level = Level.OK if m.coverage <= limit + EPS else Level.NG
    parts = "・".join(m.building_area_parts)
    out = [
        Finding(
            4,
            "建ぺい率",
            level,
            f"建築面積 {m2(m.building_area)}（{parts}）÷ 敷地面積 {m2(m.site_area)}"
            f"（{m.site_area_from}）= {pct(m.coverage)}（上限 {limit_pct(limit)}）",
        )
    ]
    doc = cfg.building.building_area
    if doc is not None:
        diff = abs(doc.value - m.building_area)
        same = diff <= BUILDING_AREA_TOLERANCE + EPS
        out.append(
            Finding(
                4,
                "建ぺい率",
                Level.OK if same else Level.WARN,
                f"資料の建築面積 {m2(doc.value)}（{doc.source or '根拠なし'}）と計算 "
                f"{m2(m.building_area)} の差 {m2(diff)}"
                + ("" if same else "。立体の in_building_area と資料を確かめてください"),
            )
        )
    return out


# --- 5 容積率 -----------------------------------------------------------------


def check_floor_area_ratio(ctx: Context) -> list[Finding]:
    """5. 延床面積 ÷ 敷地面積 が上限以下か。延床面積の資料がなければ推定したことを書く。"""
    cfg, m = ctx.config, ctx.measurements
    limit = cfg.law.floor_area_ratio_max.value
    level = Level.OK if m.floor_area_ratio <= limit + EPS else Level.NG
    if m.floor_area_estimated:
        how = (
            f"延床面積は資料がないので 建築面積 {m2(m.building_area)} × "
            f"{cfg.building.floors.value} 階 = {m2(m.floor_area)} と推定"
        )
    else:
        how = f"延床面積 {m2(m.floor_area)}（資料）"
    msg = f"{how}。÷ 敷地面積 {m2(m.site_area)} = {pct(m.floor_area_ratio)}（上限 {limit_pct(limit)}）"
    return [Finding(5, "容積率", level, msg)]


# --- 6 高さ -------------------------------------------------------------------


def check_height(ctx: Context) -> list[Finding]:
    """6. いちばん高い所が制限以下か。ポール看板は対象外として別の行で出す。"""
    cfg, m = ctx.config, ctx.measurements
    top = f"いちばん高い所は {m.max_height_part} の {m.max_height:g} m"
    if cfg.law.height_max is None:
        out = [
            Finding(6, "高さ", Level.WARN, f"{top}。高さの制限（law.height_max）が書いてありません")
        ]
    else:
        limit = cfg.law.height_max.value
        level = Level.OK if m.max_height <= limit + EPS else Level.NG
        out = [Finding(6, "高さ", level, f"{top}（制限 {limit:g} m）")]
    for name, h in m.sign_heights:
        out.append(
            Finding(
                6,
                "高さ",
                Level.OK,
                f"ポール看板 {name} の高さ {h:g} m（工作物なので高さ制限の対象外）",
            )
        )
    return out


# --- 7 駐車台数 ---------------------------------------------------------------


def check_parking(ctx: Context) -> list[Finding]:
    """7. 区画から数えた台数と資料の台数が合うか。"""
    parking, m = ctx.config.parking, ctx.measurements
    if parking is None:
        return [Finding(7, "駐車台数", Level.OK, "駐車場はありません")]
    if parking.count is None:
        return [
            Finding(
                7,
                "駐車台数",
                Level.WARN,
                f"区画から数えると {m.parking_count} 台。資料の台数（parking.count）がないので確かめられません",
            )
        ]
    doc = parking.count.value
    level = Level.OK if doc == m.parking_count else Level.WARN
    return [
        Finding(
            7,
            "駐車台数",
            level,
            f"区画から数えると {m.parking_count} 台、資料は {doc} 台（{parking.count.source or '根拠なし'}）",
        )
    ]


# --- 8 根拠 -------------------------------------------------------------------


def check_sources(ctx: Context) -> list[Finding]:
    """8. 根拠のない値・仮置きの値を一覧にして要確認。"""
    out = []
    for path, s in ctx.values:
        if s.status is SourceStatus.UNSOURCED:
            out.append(
                Finding(8, "根拠", Level.WARN, f"{path}: 根拠なし（値 {format_value(s.value)}）")
            )
        elif s.status is SourceStatus.PROVISIONAL:
            out.append(
                Finding(
                    8,
                    "根拠",
                    Level.WARN,
                    f"{path}: 仮置き（値 {format_value(s.value)}、{s.source}）",
                )
            )
    if not out:
        out.append(
            Finding(8, "根拠", Level.OK, f"値 {len(ctx.values)} 個はすべて根拠つきで確定です")
        )
    return out


# --- 9 突き合わせ -------------------------------------------------------------


def value_diff(a: Any, b: Any) -> float:
    """2つの値の差。数なら差の絶対値、並びなら要素ごとの差の最大。比べられなければ inf。"""
    if isinstance(a, bool) or isinstance(b, bool):
        return 0.0 if a == b else math.inf
    if isinstance(a, int | float) and isinstance(b, int | float):
        return abs(float(a) - float(b))
    if isinstance(a, Sequence) and isinstance(b, Sequence) and not isinstance(a, str):
        if len(a) != len(b):
            return math.inf
        return max((value_diff(x, y) for x, y in zip(a, b, strict=True)), default=0.0)
    return 0.0 if a == b else math.inf


def check_cross(ctx: Context) -> list[Finding]:
    """9. 2つの資料の値に差があれば要確認。"""
    out = []
    n = 0
    for path, s in ctx.values:
        if s.cross is None:
            continue
        n += 1
        d = value_diff(s.value, s.cross.value)
        if d > s.cross.tolerance + EPS:
            diff = "比べられない（形が違う）" if math.isinf(d) else f"{d:g}"
            out.append(
                Finding(
                    9,
                    "突き合わせ",
                    Level.WARN,
                    f"{path}: {format_value(s.value)}（{s.source or '根拠なし'}）と "
                    f"{format_value(s.cross.value)}（{s.cross.source}）で差 {diff}",
                )
            )
    if not out:
        text = f"突き合わせ {n} 件に差はありません" if n else "突き合わせる値はありません"
        out.append(Finding(9, "突き合わせ", Level.OK, text))
    return out


# --- 10・11 資料一覧 ----------------------------------------------------------


def _all_refs(ctx: Context) -> list[tuple[str, SourceRef, Sourced[Any]]]:
    refs = []
    for path, s in ctx.values:
        if s.source is not None:
            refs.append((path, s.source, s))
        if s.cross is not None:
            refs.append((f"{path}（突き合わせ）", s.cross.source, s))
    return refs


def check_unread_documents(ctx: Context) -> list[Finding]:
    """10. 資料一覧で「読んでいない」資料を根拠に書いていたら NG。"""
    if ctx.documents is None:
        return [
            Finding(
                10, "読んでいない資料", Level.OK, "資料一覧がないので確かめていません（11 を参照）"
            )
        ]
    out = []
    for path, ref, _ in _all_refs(ctx):
        entry = ctx.documents.get(ref.doc)
        if entry is not None and not entry.read:
            out.append(
                Finding(
                    10,
                    "読んでいない資料",
                    Level.NG,
                    f"{path}: 根拠の {ref.doc}（{entry.title or entry.kind}）は資料一覧で「読んでいない」です",
                )
            )
    if not out:
        out.append(
            Finding(10, "読んでいない資料", Level.OK, "読んでいない資料を根拠にした値はありません")
        )
    return out


def check_unlisted_documents(ctx: Context) -> list[Finding]:
    """11. 確定の値の根拠が資料一覧にない資料なら要確認。"""
    if ctx.documents is None:
        return [
            Finding(
                11,
                "資料一覧にない根拠",
                Level.WARN,
                "資料一覧（documents）がないので、根拠の資料があるか確かめられません",
            )
        ]
    out = []
    for path, ref, s in _all_refs(ctx):
        if s.status is not SourceStatus.CONFIRMED:
            continue  # 仮置き・根拠なしは 8 で出す
        if ctx.documents.get(ref.doc) is None:
            out.append(
                Finding(
                    11,
                    "資料一覧にない根拠",
                    Level.WARN,
                    f"{path}: 根拠の {ref.doc} が資料一覧にありません",
                )
            )
    if not out:
        out.append(
            Finding(11, "資料一覧にない根拠", Level.OK, "確定の値の根拠はすべて資料一覧にあります")
        )
    return out


# --- 12 周りの建物 ------------------------------------------------------------


def check_surroundings(ctx: Context) -> list[Finding]:
    """12. 周りの建物が敷地に重なれば要確認。"""
    cfg = ctx.config
    site = cfg.site.outline.value
    out = []
    for s in cfg.surroundings:
        a = overlap_area(s.outline.value, site)
        if a > 0:
            out.append(
                Finding(
                    12,
                    "周りの建物",
                    Level.WARN,
                    f"周りの建物 {s.name} が敷地に {m2(a)} 重なっています",
                )
            )
    if not out:
        out.append(
            Finding(
                12,
                "周りの建物",
                Level.OK,
                f"周りの建物 {len(cfg.surroundings)} 棟は敷地に重なりません",
            )
        )
    return out


# --- 13 添景 ------------------------------------------------------------------

_ENTOURAGE_LABEL = {"car": "車", "person": "人", "tree_trunk": "木の幹", "tree_crown": "木の枝"}


def _obstacles(ctx: Context, ent: Entourage) -> list[Body]:
    """めり込んではいけない形: 本体・立体と、柱（ポール看板の柱・電柱）。"""
    cfg = ctx.config
    out = [Body("body", "building", cfg.building.outline.value, 0.0, cfg.building.height.value)]
    out += [
        Body(v.name, "building", cfg.volume_outline(v), v.bottom.value, v.top.value)
        for v in cfg.volumes
    ]
    out += [
        Body(
            s.name,
            "column",
            circle(s.position.value, POLE_SIGN_RADIUS),
            0.0,
            s.height.value - s.board.value[1] + 0.1,
        )
        for s in cfg.signs
    ]
    out += [b for b in ent.bodies if b.kind == "pole"]
    return out


def check_entourage(ctx: Context) -> list[Finding]:
    """13. 車・人・木が建物や柱にめり込めば要確認（平面で重なり、高さの範囲も重なるとき）。"""
    ent = place_entourage(ctx.config)
    obstacles = _obstacles(ctx, ent)
    items = [b for b in ent.bodies if b.kind in _ENTOURAGE_LABEL]
    out = []
    for b in items:
        for o in obstacles:
            if b.z0 >= o.z1 or o.z0 >= b.z1:
                continue
            a = overlap_area(b.footprint, o.footprint)
            if a > 0:
                out.append(
                    Finding(
                        13,
                        "添景",
                        Level.WARN,
                        f"{_ENTOURAGE_LABEL[b.kind]} {b.name} が {o.name} にめり込んでいます（平面で {m2(a)}）",
                    )
                )
    if not out:
        out.append(
            Finding(13, "添景", Level.OK, f"添景 {len(items)} 個は建物や柱にめり込んでいません")
        )
    return out


# --- 値の書き方 ---------------------------------------------------------------


def format_value(v: Any) -> str:
    """レポートに書く値。点の並びは長くなるので点の数も書く。"""
    if isinstance(v, float):
        return f"{v:g}"
    if isinstance(v, list | tuple):
        if v and all(isinstance(p, list | tuple) for p in v):
            pts = ", ".join("(" + ", ".join(f"{c:g}" for c in p) + ")" for p in v)
            return f"{len(v)}点 [{pts}]"
        return "(" + ", ".join(format_value(x) for x in v) + ")"
    return str(v)


#: 判定の並び（項目の番号順）。
RULES: tuple[Callable[[Context], list[Finding]], ...] = (
    check_position,
    check_volumes_outside_body,
    check_site_area,
    check_coverage,
    check_floor_area_ratio,
    check_height,
    check_parking,
    check_sources,
    check_cross,
    check_unread_documents,
    check_unlisted_documents,
    check_surroundings,
    check_entourage,
)
