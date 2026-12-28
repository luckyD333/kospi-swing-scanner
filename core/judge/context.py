"""조건 판정이 공유하는 파생값.

원본 compute() 의 앞부분(지표 이후, 조건 판정 이전)에 해당한다.
조건 50 뿐 아니라 이후 조건식·점수·단계·계획 모듈도 이 컨텍스트를 입력으로 받는다.
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .indicators import (
    IndicatorSeries,
    Series,
    avg,
    build_series,
    js_round,
    total,
    true_range,
)
from .types import Bar, ExtraData, Level, Levels, Tri, valid_bars


@dataclass(frozen=True, slots=True)
class BigCandle:
    """최근 18거래일 내 +10% 이상 장대양봉. pct 는 비율(0.10 = 10%)."""

    idx: int
    pct: float
    mid: float


@dataclass(frozen=True, slots=True)
class Breakout:
    """직전 20일 고가를 종가로 넘은 가장 최근 봉과 그 돌파선."""

    idx: int
    line: float


@dataclass(frozen=True, slots=True)
class JudgeContext:
    bars: list[Bar]
    closes: list[float]
    extra: ExtraData
    series: IndicatorSeries
    close: float
    pct_change: float | None
    ma5: float | None
    ma20: float | None
    ma60: float | None
    gap20: float | None
    vol_ratio: float | None
    big_candle: BigCandle | None
    breakout: Breakout | None
    foreign5: float | None
    organ5: float | None
    ratio_delta: float | None
    both_days: int | None
    rel_strength: float | None

    @property
    def n(self) -> int:
        return len(self.bars)

    def at(self, series: Sequence[float | None], back: int = 0) -> float | None:
        """끝에서 back 번째 값. 범위를 벗어나면 None (음수 인덱스가 뒤로 감기는 것을 막는다)."""
        i = self.n - 1 - back
        return series[i] if i >= 0 else None

    def ma_at(self, period: int, back: int = 0) -> float | None:
        return self.at(self.series.ma[period], back)

    def hh(self, days: int, back: int = 0) -> float | None:
        """back 봉 전까지 days 봉의 최고가. 이력이 모자라면 None."""
        end = self.n - back
        return None if end - days < 0 else max(b.h for b in self.bars[end - days : end])

    def ll(self, days: int, back: int = 0) -> float | None:
        """back 봉 전까지 days 봉의 최저가. 이력이 모자라면 None."""
        end = self.n - back
        return None if end - days < 0 else min(b.l for b in self.bars[end - days : end])

    def tr_avg(self, days: int) -> float | None:
        """최근 days 봉 True Range 단순평균."""
        if self.n <= days:
            return None
        return avg([true_range(self.bars[i], self.bars[i - 1].c) for i in range(self.n - days, self.n)])


def _find_big_candle(bars: list[Bar]) -> BigCandle | None:
    n = len(bars)
    for i in range(n - 1, max(1, n - 18) - 1, -1):
        pct = bars[i].c / bars[i - 1].c - 1
        if pct >= 0.10 and bars[i].c > bars[i].o:
            return BigCandle(idx=i, pct=pct, mid=(bars[i].o + bars[i].c) / 2)
    return None


def _find_breakout(bars: list[Bar]) -> Breakout | None:
    n = len(bars)
    for i in range(n - 1, 19, -1):
        prev_high = max(b.h for b in bars[i - 20 : i])
        if bars[i].c > prev_high:
            return Breakout(idx=i, line=prev_high)
        if n - 1 - i > 30:
            break
    return None


def sum_or_none(xs: Sequence[float | None]) -> float | None:
    """5일치가 모두 있을 때만 합산한다. 하나라도 비면 확인 불가."""
    known = [x for x in xs if x is not None]
    return total(known) if len(xs) >= 5 and len(known) == len(xs) else None


def _relative_strength(bars: list[Bar], index_bars: list[Bar] | None) -> float | None:
    """60거래일 지수 대비 초과 수익률(%p). 같은 날짜의 지수봉이 없으면 확인 불가."""
    n = len(bars)
    if index_bars is None or n < 61:
        return None
    by_date = {b.date: b.c for b in index_bars}
    now, base = by_date.get(bars[-1].date), by_date.get(bars[n - 61].date)
    # 원본 JS 의 `!x` 는 NaN 도 걸러낸다
    if not now or not base or math.isnan(now) or math.isnan(base):
        return None
    return (bars[-1].c / bars[n - 61].c - 1 - (now / base - 1)) * 100


def is_squeeze(band_width: Series) -> Tri:
    """최근 5봉 중 하나라도 밴드폭이 120봉 하위 20% 이내인지."""
    n = len(band_width)
    known = found = False
    for i in range(n - 1, max(n - 6, 118), -1):
        width = band_width[i]
        if width is None:
            continue
        hist = sorted(x for x in band_width[i - 119 : i + 1] if x is not None)
        if len(hist) < 100:
            continue
        known = True
        if width <= hist[math.floor(len(hist) * 0.2)]:
            found = True
    return found if known else None


def volume_levels(bars: list[Bar], close: float) -> Levels:
    """최근 120일 매물대(20칸)에서 비중 8% 이상인 칸을 지지·저항으로 최대 3개씩 뽑는다."""
    win = bars[-120:]
    if not win:
        return Levels([], [])
    hi, lo = max(b.h for b in win), min(b.l for b in win)
    if not hi > lo:
        return Levels([], [])
    bins = [0.0] * 20
    for b in win:
        tp = (b.h + b.l + b.c) / 3
        bins[min(19, max(0, math.floor(((tp - lo) / (hi - lo)) * 20)))] += b.v
    volume_sum = total([b.v for b in win])
    supports: list[Level] = []
    resistances: list[Level] = []
    for i, vol in enumerate(bins):
        share = vol / volume_sum if volume_sum > 0 else 0.0
        if share < 0.08:
            continue
        bin_low = lo + ((hi - lo) / 20) * i
        bin_high = lo + ((hi - lo) / 20) * (i + 1)
        if bin_high <= close:
            supports.append(Level(js_round(bin_high), js_round(share * 100)))
        elif bin_low > close:
            resistances.append(Level(js_round(bin_low), js_round(share * 100)))
    supports.sort(key=lambda x: -x.price)
    resistances.sort(key=lambda x: x.price)
    return Levels(supports[:3], resistances[:3])


def build_context(bars_in: Iterable[Bar | Mapping[str, Any]], extra: ExtraData) -> JudgeContext:
    bars = valid_bars(bars_in)
    n = len(bars)
    closes = [b.c for b in bars]
    close = closes[-1] if closes else 0.0
    series = build_series(bars)
    ma5, ma20, ma60 = (series.ma[p][-1] if n else None for p in (5, 20, 60))

    # 당일을 뺀 직전 20일 평균 대비 거래량
    prev_volume = avg([b.v for b in bars[n - 21 : n - 1]]) if n >= 21 else None

    trend5 = extra.trend[:5]
    has5 = len(trend5) >= 5
    ratio_delta = None
    if has5 and trend5[0].foreignRatio is not None and trend5[4].foreignRatio is not None:
        ratio_delta = trend5[0].foreignRatio - trend5[4].foreignRatio
    both_days = None
    if has5 and all(t.foreign is not None and t.organ is not None for t in trend5):
        both_days = sum(1 for t in trend5 if (t.foreign or 0) > 0 and (t.organ or 0) > 0)

    return JudgeContext(
        bars=bars,
        closes=closes,
        extra=extra,
        series=series,
        close=close,
        pct_change=close / closes[-2] - 1 if n >= 2 else None,
        ma5=ma5,
        ma20=ma20,
        ma60=ma60,
        gap20=close / ma20 - 1 if ma20 else None,
        vol_ratio=bars[-1].v / prev_volume if prev_volume is not None and prev_volume > 0 else None,
        big_candle=_find_big_candle(bars),
        breakout=_find_breakout(bars),
        foreign5=sum_or_none([t.foreign for t in trend5]),
        organ5=sum_or_none([t.organ for t in trend5]),
        ratio_delta=ratio_delta,
        both_days=both_days,
        rel_strength=_relative_strength(bars, extra.indexBars),
    )
