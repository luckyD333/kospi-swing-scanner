"""판정단 계산 진입점. 지표 → 조건 50 → 시그널 → 계획 → 점수 → 알고리즘 충족 순으로 조립한다."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from .conditions import evaluate_conditions
from .context import JudgeContext, build_context, volume_levels
from .plan import Plan, Signal, build_plan_with_reason, build_signal
from .score import (
    IndicatorView,
    Score,
    build_exclusions,
    build_indicator_views,
    build_score,
    classify,
    classify_pattern,
    trend_slope_pct,
)
from .screen import CorePart, evaluate_screen
from .types import Bar, ExtraData, Levels, Metrics, Tri


@dataclass(frozen=True, slots=True)
class Computed:
    """원본 compute() 반환값. 원본 최상위의 bars·closes·지표 시리즈는 ctx 안에 있다."""

    ctx: JudgeContext
    conditions: dict[str, Tri]
    screen: dict[str, Tri]
    metrics: Metrics
    signal: Signal
    plan: Plan | None
    score: Score
    indicators: list[IndicatorView]
    levels: Levels
    pattern: str
    trendSlopePct: float | None
    exclusions: list[str]
    unknownExclusions: list[str]
    classification: str
    core_parts: dict[str, list[CorePart]] = field(default_factory=dict)
    plan_reason: str | None = None


def _build_metrics(ctx: JudgeContext) -> Metrics:
    big = ctx.big_candle
    return Metrics(
        close=ctx.close,
        pctChange=None if ctx.pct_change is None else ctx.pct_change * 100,
        ma5=ctx.ma5,
        ma20=ctx.ma20,
        ma60=ctx.ma60,
        gap20=None if ctx.gap20 is None else ctx.gap20 * 100,
        maGap=(ctx.ma5 / ctx.ma20 - 1) * 100 if ctx.ma5 and ctx.ma20 else None,
        rsi=ctx.at(ctx.series.rsi),
        pctB=ctx.at(ctx.series.pctB),
        volRatio=ctx.vol_ratio,
        tradingValue=ctx.close * ctx.bars[-1].v if ctx.bars else 0.0,
        foreign5=ctx.foreign5,
        organ5=ctx.organ5,
        ratioDelta=ctx.ratio_delta,
        relStrength=ctx.rel_strength,
        hh20=ctx.hh(20),
        ll20=ctx.ll(20),
        bigCandlePct=None if big is None else big.pct * 100,
        bigCandleDate=None if big is None else int(ctx.bars[big.idx].date.replace("-", "")),
        breakoutLine=None if ctx.breakout is None else ctx.breakout.line,
        atr=ctx.at(ctx.series.atr),
    )


def compute(bars: Iterable[Bar | Mapping[str, Any]], extra: ExtraData | Mapping[str, Any]) -> Computed:
    """일봉(과거→최신 순)과 부가 데이터로 판정에 필요한 모든 값을 계산한다. 투표는 judges.build_judges."""
    if not isinstance(extra, ExtraData):
        extra = ExtraData.from_dict(extra)
    ctx = build_context(bars, extra)
    conditions = evaluate_conditions(ctx)
    levels = volume_levels(ctx.bars, ctx.close)
    signal = build_signal(ctx, conditions)
    exclusions, unknown_exclusions = build_exclusions(ctx, conditions)
    plan, plan_reason = build_plan_with_reason(ctx, signal, levels, exclusions)
    screen, core_parts = evaluate_screen(ctx, conditions)
    return Computed(
        ctx=ctx,
        conditions=conditions,
        screen=screen,
        metrics=_build_metrics(ctx),
        signal=signal,
        plan=plan,
        plan_reason=plan_reason,
        score=build_score(ctx, conditions, signal, plan),
        indicators=build_indicator_views(ctx),
        levels=levels,
        pattern=classify_pattern(conditions, signal),
        trendSlopePct=trend_slope_pct(ctx.closes),
        exclusions=exclusions,
        unknownExclusions=unknown_exclusions,
        classification=classify(signal, exclusions),
        core_parts=core_parts,
    )
