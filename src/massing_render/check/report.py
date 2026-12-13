"""check のレポート（Markdown）。

結果の表、計算した値、全部の値の「値・根拠・状態」の一覧、書き出したもの・かかった時間を出す。
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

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
    command: str = "check",
    forced: bool = False,
    notes: Sequence[str] = (),
    render_info: Sequence[tuple[str, str]] = (),
    credits: Sequence[Mapping[str, Any]] = (),
) -> str:
    """レポートの Markdown を作る。command は check か render。

    render_info は書き出しの様子（Blender の版・装置・時間など）、credits は使った素材と作者。
    """
    cfg, m = result.config, result.measurements
    lines: list[str] = [f"# {command} レポート: {cfg.name}", ""]
    if forced:
        lines += [
            "> **強制の指定（--force）で、NG があるまま書き出しました。** "
            "人に頼まれたときだけ使う指定です。この絵を外に出す前に NG を直してください。",
            "",
        ]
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

    if notes:
        lines += ["", "## 書き出しの注意", ""]
        lines += [f"- {cell(n)}" for n in notes]

    if render_info:
        lines += ["", "## 書き出し", "", "| 項目 | 内容 |", "| --- | --- |"]
        lines += [_row(k, v) for k, v in render_info]

    if credits:
        lines += [
            "",
            "## 使った素材",
            "",
            "| 素材 | 作者 | 利用条件 | 出典 |",
            "| --- | --- | --- | --- |",
        ]
        for c in credits:
            lines.append(
                _row(
                    f"{c['name']}（{c['asset_id']}）",
                    "、".join(c["authors"]),
                    c["license"],
                    c["url"],
                )
            )

    lines += ["", "## 書き出したもの", ""]
    lines += [f"- {cell(p)}" for p in written]
    lines.append("")
    return "\n".join(lines)
