"""値と根拠の型。

spec「値の書き方」の4通りを1つの型 ``Sourced[T]`` で受ける。

| 書き方 | YAML | 状態 |
| --- | --- | --- |
| 値と根拠 | ``{value: 6.5, source: "A-05: 南立面"}`` | 確定 |
| 値と根拠と仮置き | ``{value: 8.0, source: M-02, provisional: true}`` | 仮置き |
| 値だけ | ``6.5`` | 根拠なし |
| 別の資料の値を添える | ``{value: 6.5, source: A-05, cross: {value: 6.45, source: A-07}}`` | 突き合わせ |
"""

from __future__ import annotations

import datetime as dt
import enum
import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

_COLON = re.compile(r"[:：]")


class SourceStatus(enum.Enum):
    """値の状態。"""

    CONFIRMED = "確定"
    PROVISIONAL = "仮置き"
    UNSOURCED = "根拠なし"


class Answered(BaseModel):
    """人に聞いて決めた値の、誰がいつ答えたか。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    by: str = Field(min_length=1)
    on: dt.date


class SourceRef(BaseModel):
    """根拠。どの資料（資料一覧の id）のどこか。

    ``"A-05: 南立面"`` のような短い書き方も受ける（コロンの前が id、後ろが場所）。
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    doc: str = Field(min_length=1)
    at: str | None = None
    answered: Answered | None = None

    @model_validator(mode="before")
    @classmethod
    def _from_text(cls, data: Any) -> Any:
        if isinstance(data, str):
            parts = _COLON.split(data, maxsplit=1)
            doc = parts[0].strip()
            at = parts[1].strip() if len(parts) == 2 and parts[1].strip() else None
            return {"doc": doc, "at": at}
        if isinstance(data, dict) and isinstance(data.get("doc"), str):
            data = {**data, "doc": data["doc"].strip()}
        return data

    def __str__(self) -> str:
        text = self.doc if not self.at else f"{self.doc}: {self.at}"
        if self.answered:
            text += f"（{self.answered.by} {self.answered.on.isoformat()} 回答）"
        return text


class CrossValue[T](BaseModel):
    """突き合わせに使う、別の資料の値。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    value: T
    source: SourceRef
    #: 差がこれ以下なら同じとみなす。書かなければ 1e-6（ほぼ一致）。
    tolerance: float = Field(default=1e-6, ge=0)


class Sourced[T](BaseModel):
    """根拠つきの値。値だけで書くこともできる。"""

    model_config = ConfigDict(extra="forbid", frozen=True)

    value: T
    source: SourceRef | None = None
    provisional: bool = False
    cross: CrossValue[T] | None = None

    @model_validator(mode="before")
    @classmethod
    def _from_bare_value(cls, data: Any) -> Any:
        # 値は数・文字・点の並びで、辞書になることはない。辞書なら全部の書き方とみなす。
        if isinstance(data, dict | Sourced):
            return data
        return {"value": data}

    @property
    def status(self) -> SourceStatus:
        """確定・仮置き・根拠なしのどれか。"""
        if self.source is None:
            return SourceStatus.UNSOURCED
        if self.provisional:
            return SourceStatus.PROVISIONAL
        return SourceStatus.CONFIRMED
