"""check のレポート（Markdown）のテスト。"""

import datetime as dt
from pathlib import Path

from massing_render.check.report import render_report
from massing_render.check.run import evaluate
from massing_render.config.load import parse_config

NOW = dt.datetime(2026, 12, 13, 10, 0, 0)


def _report(cfg_dict, **kw):
    result = evaluate(parse_config(cfg_dict), None)
    return render_report(
        result,
        config_path=Path("site.yaml"),
        documents_path=None,
        written=[Path("out/report.md")],
        elapsed=0.25,
        now=NOW,
        **kw,
    )


def test_見出しと判定のまとめ(base_config):
    text = _report(base_config)
    assert text.startswith("# check レポート: test_site")
    # 資料一覧がないので 11 が要確認
    assert "要確認" in text
    assert "NG 0・要確認 1・OK 12" in text  # 1〜13 のうち 11 だけ要確認
    assert "2026-12-13 10:00:00" in text
    assert "0.25 秒" in text


def test_結果の表は項目の番号順(base_config):
    text = _report(base_config)
    rows = [line for line in text.splitlines() if line.startswith("| ") and " | " in line]
    nos = [r.split("|")[1].strip() for r in rows]
    result_nos = [int(n) for n in nos if n.isdigit()]
    assert result_nos == sorted(result_nos)
    assert 1 in result_nos and 12 in result_nos


def test_計算した値の表(base_config):
    text = _report(base_config)
    assert "## 計算した値" in text
    assert "480.00 ㎡" in text
    assert "40.00%" in text
    assert "推定" in text


def test_全部の値の一覧(base_config):
    base_config["building"]["floors"] = 1
    base_config["building"]["height"]["cross"] = {"value": 6.45, "source": "A-07: 断面"}
    text = _report(base_config)
    assert "## 全部の値" in text
    assert "| building.height | 6.5 | A-05: 南立面 | 確定 | 6.45（A-07: 断面） |" in text
    assert "| building.floors | 1 | — | 根拠なし |  |" in text


def test_表の中の縦棒は逃がす(base_config):
    base_config["building"]["height"]["source"] = "A-05: 南立面 | 東立面"
    text = _report(base_config)
    assert "A-05: 南立面 \\| 東立面" in text


def test_書き出したもの(base_config):
    text = _report(base_config)
    assert "## 書き出したもの" in text
    assert "out/report.md" in text.replace("\\", "/")


def test_使った素材と作者(base_config):
    credits = [
        {
            "asset_id": "plaster_grey_04",
            "name": "Plaster Grey 04",
            "authors": ["Rob Tuytel"],
            "license": "CC0",
            "url": "https://polyhaven.com/a/plaster_grey_04",
        }
    ]
    text = _report(base_config, command="render", credits=credits)
    assert "## 使った素材" in text
    assert "| Plaster Grey 04（plaster_grey_04） | Rob Tuytel | CC0 |" in text


def test_素材を使わなければ素材の節を出さない(base_config):
    assert "## 使った素材" not in _report(base_config)
