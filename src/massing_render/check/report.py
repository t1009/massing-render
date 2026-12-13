"""check のレポート（Markdown）。

結果の表、計算した値、全部の値の「値・根拠・状態」の一覧、書き出したもの・かかった時間を出す。
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Sequence
from pathlib import Path

from massing_render.check.findings import Level
from massing_render.check.rules import format_value, limit_pct, m2, pct
from massing_render.check.run import CheckResult


def cell(text: object) -> str:
    """表の1マス。縦棒と改行は表を壊すので逃がす。"""
    return str(text).replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _row(*cells: object) -> str:
    return "| " + " | ".join(cell(c) for c in cells) + " |"


def render_report(
    result: CheckResult,
    *,
    config_path: Path,
    documents_path: Path | None,
    written: Sequence[Path],
    elapsed: float,
    now: dt.datetime,
) -> str:
    """レポートの Markdown を作る。"""
    cfg, m = result.config, result.measurements
    lines: list[str] = [f"# check レポート: {cfg.name}", ""]
    if cfg.description:
        lines += [cfg.description, ""]

    summary = (
        f"**{result.worst.label}**（NG {result.count(Level.NG)}・"
        f"要確認 {result.count(Level.WARN)}・OK {result.count(Level.OK)}）"
    )
    lines += [
        "| 項目 | 内容 |",
        "| --- | --- |",
        _row("判定", summary),
        _row("条件ファイル", config_path),
        _row("資料一覧", documents_path or "なし"),
        _row("実行", now.strftime("%Y-%m-%d %H:%M:%S")),
        _row("かかった時間", f"{elapsed:.2f} 秒"),
        "",
        "## 結果",
        "",
        "| No. | 項目 | 判定 | 内容 |",
        "| --- | --- | --- | --- |",
    ]
    for f in sorted(result.findings, key=lambda f: f.no):
        label = f"**{f.level.label}**" if f.level is not Level.OK else f.level.label
        lines.append(_row(f.no, f.item, label, f.message))

    floor_note = "（建築面積 × 階数 の推定）" if m.floor_area_estimated else "（資料）"
    lines += [
        "",
        "## 計算した値",
        "",
        "| 値 | 計算 |",
        "| --- | --- |",
        _row("敷地面積（図形）", m2(m.site_area_shape)),
        _row("敷地面積（率に使う）", f"{m2(m.site_area)}（{m.site_area_from}）"),
        _row("建築面積", f"{m2(m.building_area)}（{'・'.join(m.building_area_parts)}）"),
        _row("延床面積", f"{m2(m.floor_area)}{floor_note}"),
        _row("建ぺい率", f"{pct(m.coverage)}（上限 {limit_pct(cfg.law.coverage_max.value)}）"),
        _row(
            "容積率",
            f"{pct(m.floor_area_ratio)}（上限 {limit_pct(cfg.law.floor_area_ratio_max.value)}）",
        ),
        _row("最高の高さ", f"{m.max_height:g} m（{m.max_height_part}）"),
        _row("駐車台数（区画）", f"{m.parking_count} 台"),
    ]

    lines += [
        "",
        "## 全部の値",
        "",
        "| パス | 値 | 根拠 | 状態 | 突き合わせ |",
        "| --- | --- | --- | --- | --- |",
    ]
    for path, s in result.values:
        cross = f"{format_value(s.cross.value)}（{s.cross.source}）" if s.cross else ""
        lines.append(_row(path, format_value(s.value), s.source or "—", s.status.value, cross))

    lines += ["", "## 書き出したもの", ""]
    lines += [f"- {cell(p)}" for p in written]
    lines.append("")
    return "\n".join(lines)
