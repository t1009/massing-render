"""check を通しで走らせる。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from massing_render.check.findings import Finding, Level, worst
from massing_render.check.rules import RULES, Context
from massing_render.config.documents import DocumentIndex
from massing_render.config.model import Config
from massing_render.config.sourced import Sourced
from massing_render.config.walk import iter_sourced
from massing_render.geometry.measure import Measurements, measure


@dataclass(frozen=True)
class CheckResult:
    """check の結果。"""

    config: Config
    measurements: Measurements
    findings: tuple[Finding, ...]
    values: tuple[tuple[str, Sourced[Any]], ...]

    @property
    def worst(self) -> Level:
        """いちばん悪い判定。"""
        return worst(list(self.findings))

    def count(self, level: Level) -> int:
        """その判定の行の数。"""
        return sum(1 for f in self.findings if f.level is level)


def evaluate(config: Config, documents: DocumentIndex | None) -> CheckResult:
    """条件ファイルを測り、全部の判定を走らせる。ファイルには書かない。"""
    values = tuple(iter_sourced(config))
    ctx = Context(config=config, documents=documents, measurements=measure(config), values=values)
    findings = tuple(f for rule in RULES for f in rule(ctx))
    return CheckResult(
        config=config, measurements=ctx.measurements, findings=findings, values=values
    )
