"""판정단 지표 시리즈 (원본 engine.ts 와 연산 순서까지 동일).

`core/indicators.py` 를 재사용하지 않는 이유는 수치가 다르기 때문이다.
- RSI: 원본은 첫 14개 변화량의 단순평균으로 시작, 기존 모듈은 첫 봉부터 ewm.
- 볼린저: 원본은 모표준편차(ddof=0), 기존 모듈은 표본표준편차(ddof=1).
- ATR: 원본은 14봉까지 누적 단순평균 후 Wilder 평활, 기존 모듈은 첫 봉부터 ewm.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

from .types import Bar

Series = list[float | None]


def total(xs: Sequence[float]) -> float:
    """왼쪽부터 순차 합산. Python 3.12+ 의 내장 sum 은 보정 합산이라 JS reduce 와 끝자리가 다르다."""
    acc = 0.0
    for x in xs:
        acc += x
    return acc


def avg(xs: Sequence[float]) -> float:
    return total(xs) / len(xs)


def js_round(x: float) -> int:
    """JS Math.round: 0.5 는 항상 +∞ 방향 (Python round 는 짝수 반올림이라 다르다)."""
    base = math.floor(x)
    return base + 1 if x - base >= 0.5 else base


def sma_series(xs: Sequence[float], n: int) -> Series:
    out: Series = []
    acc = 0.0
    for i, x in enumerate(xs):
        acc += x
        if i >= n:
            acc -= xs[i - n]
        out.append(acc / n if i >= n - 1 else None)
    return out


def ema_series(xs: Sequence[float], n: int) -> list[float]:
    k = 2 / (n + 1)
    out: list[float] = []
    for i, x in enumerate(xs):
        out.append(x if i == 0 else x * k + out[-1] * (1 - k))
    return out


def _rsi_value(gain: float, loss: float) -> float | None:
    if loss == 0:
        return None if gain == 0 else 100.0
    return 100 - 100 / (1 + gain / loss)


def rsi_series(closes: Sequence[float], n: int = 14) -> Series:
    out: Series = [None] * len(closes)
    if len(closes) <= n:
        return out
    gain = loss = 0.0
    for i in range(1, n + 1):
        d = closes[i] - closes[i - 1]
        if d > 0:
            gain += d
        else:
            loss -= d
    gain /= n
    loss /= n
    out[n] = _rsi_value(gain, loss)
    for i in range(n + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        gain = (gain * (n - 1) + max(d, 0.0)) / n
        loss = (loss * (n - 1) + max(-d, 0.0)) / n
        out[i] = _rsi_value(gain, loss)
    return out


def macd_series(closes: Sequence[float]) -> tuple[list[float], list[float], list[float]]:
    """(MACD, 시그널, 히스토그램) — 12·26·9."""
    ema12, ema26 = ema_series(closes, 12), ema_series(closes, 26)
    macd = [a - b for a, b in zip(ema12, ema26)]
    signal = ema_series(macd, 9)
    return macd, signal, [m - s for m, s in zip(macd, signal)]


def bollinger_series(closes: Sequence[float]) -> tuple[Series, Series, Series, Series]:
    """(%B, 밴드폭, 상단, 하단) — 20일·2σ, 모표준편차."""
    pct_b: Series = []
    width: Series = []
    upper: Series = []
    lower: Series = []
    for i, close in enumerate(closes):
        if i < 19:
            for series in (pct_b, width, upper, lower):
                series.append(None)
            continue
        win = closes[i - 19 : i + 1]
        m = avg(win)
        sd = math.sqrt(avg([(x - m) * (x - m) for x in win]))
        pct_b.append(None if sd == 0 else (close - (m - 2 * sd)) / (4 * sd))
        width.append(None if m == 0 else (4 * sd) / m)
        upper.append(m + 2 * sd)
        lower.append(m - 2 * sd)
    return pct_b, width, upper, lower


def _smooth(series: Series, p: int) -> Series:
    out: Series = []
    for i in range(len(series)):
        win = [x for x in series[max(0, i - p + 1) : i + 1] if x is not None]
        out.append(avg(win) if len(win) == p else None)
    return out


def stochastic_series(bars: Sequence[Bar]) -> tuple[Series, Series]:
    """(Slow %K, Slow %D) — 14·3·3."""
    raw: Series = []
    for i, bar in enumerate(bars):
        if i < 13:
            raw.append(None)
            continue
        win = bars[i - 13 : i + 1]
        hi, lo = max(b.h for b in win), min(b.l for b in win)
        raw.append(None if hi == lo else ((bar.c - lo) / (hi - lo)) * 100)
    k = _smooth(raw, 3)
    return k, _smooth(k, 3)


def true_range(bar: Bar, prev_close: float) -> float:
    return max(bar.h - bar.l, abs(bar.h - prev_close), abs(bar.l - prev_close))


def adx_series(bars: Sequence[Bar]) -> tuple[Series, Series, Series, Series]:
    """(ADX, +DI, -DI, ATR) — Wilder 14. ATR 은 14봉 이전에도 누적 평균값을 가진다."""
    n = len(bars)
    adx: Series = [None] * n
    plus_di: Series = [None] * n
    minus_di: Series = [None] * n
    atr: Series = [None] * n
    tr_s = p_s = m_s = dx_s = atr_v = 0.0
    dx_count = 0
    for i in range(1, n):
        bar, prev = bars[i], bars[i - 1]
        tr = true_range(bar, prev.c)
        up, down = bar.h - prev.h, prev.l - bar.l
        pdm = up if up > down and up > 0 else 0.0
        mdm = down if down > up and down > 0 else 0.0
        if i <= 14:
            tr_s += tr
            p_s += pdm
            m_s += mdm
            atr_v = tr_s / i
        else:
            tr_s = tr_s - tr_s / 14 + tr
            p_s = p_s - p_s / 14 + pdm
            m_s = m_s - m_s / 14 + mdm
            atr_v = (atr_v * 13 + tr) / 14
        atr[i] = atr_v
        if i >= 14 and tr_s > 0:
            pdi, mdi = (p_s / tr_s) * 100, (m_s / tr_s) * 100
            plus_di[i], minus_di[i] = pdi, mdi
            dx = 0.0 if pdi + mdi == 0 else (abs(pdi - mdi) / (pdi + mdi)) * 100
            if dx_count < 14:
                dx_s += dx
                dx_count += 1
                if dx_count == 14:
                    adx[i] = dx_s / 14
            else:
                prev_adx = adx[i - 1]
                adx[i] = ((dx if prev_adx is None else prev_adx) * 13 + dx) / 14
    return adx, plus_di, minus_di, atr


def mfi_series(bars: Sequence[Bar]) -> Series:
    typical = [(b.h + b.l + b.c) / 3 for b in bars]
    out: Series = []
    for i in range(len(bars)):
        if i < 14:
            out.append(None)
            continue
        pos = neg = 0.0
        for j in range(i - 13, i + 1):
            flow = typical[j] * bars[j].v
            if typical[j] > typical[j - 1]:
                pos += flow
            elif typical[j] < typical[j - 1]:
                neg += flow
        out.append(_rsi_value(pos, neg))
    return out


def obv_series(bars: Sequence[Bar]) -> list[float]:
    out: list[float] = []
    acc = 0.0
    for i, bar in enumerate(bars):
        if i > 0:
            if bar.c > bars[i - 1].c:
                acc += bar.v
            elif bar.c < bars[i - 1].c:
                acc -= bar.v
        out.append(acc)
    return out


MA_PERIODS = (5, 20, 50, 60, 120, 150, 200)


@dataclass(frozen=True, slots=True)
class IndicatorSeries:
    """봉과 같은 길이의 지표 시리즈 묶음. None 은 이력 부족 등 계산 불가."""

    ma: dict[int, Series]
    rsi: Series
    macd: list[float]
    macdSignal: list[float]
    macdHist: list[float]
    pctB: Series
    bandWidth: Series
    bbUpper: Series
    bbLower: Series
    stochK: Series
    stochD: Series
    adx: Series
    plusDI: Series
    minusDI: Series
    mfi: Series
    obv: list[float]
    atr: Series


def build_series(bars: Sequence[Bar]) -> IndicatorSeries:
    closes = [b.c for b in bars]
    macd, macd_signal, macd_hist = macd_series(closes)
    pct_b, band_width, bb_upper, bb_lower = bollinger_series(closes)
    stoch_k, stoch_d = stochastic_series(bars)
    adx, plus_di, minus_di, atr = adx_series(bars)
    return IndicatorSeries(
        ma={p: sma_series(closes, p) for p in MA_PERIODS},
        rsi=rsi_series(closes),
        macd=macd,
        macdSignal=macd_signal,
        macdHist=macd_hist,
        pctB=pct_b,
        bandWidth=band_width,
        bbUpper=bb_upper,
        bbLower=bb_lower,
        stochK=stoch_k,
        stochD=stoch_d,
        adx=adx,
        plusDI=plus_di,
        minusDI=minus_di,
        mfi=mfi_series(bars),
        obv=obv_series(bars),
        atr=atr,
    )
