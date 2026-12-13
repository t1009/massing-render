"""値と根拠の型（spec「値の書き方」の4通り）のテスト。"""

import datetime as dt

import pytest
from pydantic import ValidationError

from massing_render.config.sourced import Sourced, SourceStatus


def test_値だけは根拠なし():
    s = Sourced[float].model_validate(6.5)
    assert s.value == 6.5
    assert s.source is None
    assert s.status is SourceStatus.UNSOURCED


def test_値と根拠は確定():
    s = Sourced[float].model_validate({"value": 6.5, "source": {"doc": "A-05", "at": "南立面"}})
    assert s.source.doc == "A-05"
    assert s.source.at == "南立面"
    assert s.status is SourceStatus.CONFIRMED


@pytest.mark.parametrize(
    ("text", "doc", "at"),
    [
        ("A-05: 南立面 最高高さ", "A-05", "南立面 最高高さ"),
        ("A-05：南立面", "A-05", "南立面"),  # 全角のコロン
        ("A-05", "A-05", None),
        ("  R-01 : 地積 ", "R-01", "地積"),
    ],
)
def test_根拠の短い書き方(text, doc, at):
    s = Sourced[float].model_validate({"value": 1.0, "source": text})
    assert (s.source.doc, s.source.at) == (doc, at)


def test_値と根拠と仮置きは仮置き():
    s = Sourced[float].model_validate({"value": 8.0, "source": "M-02", "provisional": True})
    assert s.status is SourceStatus.PROVISIONAL


def test_仮置きでも根拠がなければ根拠なし():
    s = Sourced[float].model_validate({"value": 8.0, "provisional": True})
    assert s.status is SourceStatus.UNSOURCED


def test_別の資料の値を添える():
    s = Sourced[float].model_validate(
        {"value": 6.5, "source": "A-05", "cross": {"value": 6.45, "source": "A-07: 断面"}}
    )
    assert s.cross.value == 6.45
    assert s.cross.source.doc == "A-07"
    assert s.status is SourceStatus.CONFIRMED


def test_人に聞いて決めた値():
    s = Sourced[float].model_validate(
        {
            "value": 3.2,
            "source": {
                "doc": "A-05",
                "at": "庇の高さ（図面に記載なし）",
                "answered": {"by": "設計担当", "on": dt.date(2026, 12, 1)},
            },
        }
    )
    assert s.source.answered.by == "設計担当"
    assert s.source.answered.on == dt.date(2026, 12, 1)


def test_値の型が違えばエラー():
    with pytest.raises(ValidationError):
        Sourced[float].model_validate({"value": "abc", "source": "A-05"})


def test_知らない項目はエラー():
    with pytest.raises(ValidationError):
        Sourced[float].model_validate({"vale": 6.5, "source": "A-05"})


def test_空の根拠はエラー():
    with pytest.raises(ValidationError):
        Sourced[float].model_validate({"value": 6.5, "source": "  "})


def test_点の並びも書ける():
    s = Sourced[list[tuple[float, float]]].model_validate([[0, 0], [1, 0], [1, 1]])
    assert s.value == [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0)]
