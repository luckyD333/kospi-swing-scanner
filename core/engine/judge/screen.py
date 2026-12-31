"""핵심 조합 4종(R)·조건식 23종(P)·개별 조건 50개(K) 충족 판정과 선택 종목 필터.

원본 engine.ts 의 `compute().screen` 과 `screenStock` 에 1:1 대응한다.
조합 판정은 3값 논리다: 하나라도 미충족이면 False, 그 외 확인 불가가 있으면 None.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING

from .context import JudgeContext, sum_or_none
from .definitions import ALL_SCREEN_DEFS, SCREEN_NAMES
from .indicators import avg, total
from .types import Bar, Tri

if TYPE_CHECKING:
    from .engine import Computed

EOK = 1e8

FLOW_LABEL = "외인·기관 순매수"
FLOW_SKIPPED_SUFFIX = " (데이터 없으면 미적용)"
# 핵심 조합별 부분 조건 라벨. 순서는 evaluate_screen 이 tri_all 로 묶는 인자 순서와 같다
CORE_PART_LABELS: dict[str, tuple[str, ...]] = {
    "R1": (
        "저점권(60일 최저 +10% 이내)", "급락(당일 또는 3일 -5%↓)", "RSI 35↓", "긴 아래꼬리 또는 거래량 1.5배↑",
    ),
    "R5": ("신저가권(5일 최저가 60일 최저 2% 이내)", "반등 양봉", "거래량 2배↑", "최근 3일 RSI 30↓ 이력"),
    "R3": ("삼각수렴 돌파", "거래량 1.5배↑", "RSI 55↑", FLOW_LABEL),
    "R4": ("낙폭과대(20일선 -5%↓ 또는 RSI 40↓)", "3음봉 후 첫 양봉", FLOW_LABEL),
}


def tri_all(*xs: Tri) -> Tri:
    if any(x is False for x in xs):
        return False
    return None if any(x is None for x in xs) else True


def tri_any(*xs: Tri) -> Tri:
    if any(x is True for x in xs):
        return True
    return None if any(x is None for x in xs) else False


def _ge(a: float | None, b: float) -> Tri:
    return None if a is None else a >= b


def _le(a: float | None, b: float) -> Tri:
    return None if a is None else a <= b


def _high(bars: Sequence[Bar]) -> float:
    return max(b.h for b in bars)


def _low(bars: Sequence[Bar]) -> float:
    return min(b.l for b in bars)


def _lowest_index(bars: Sequence[Bar]) -> int:
    """최저가 봉의 위치. 같은 값이면 먼저 나온 봉."""
    return min(range(len(bars)), key=lambda i: bars[i].l)


@dataclass(frozen=True, slots=True)
class CorePart:
    """핵심 조합의 부분 조건 하나."""

    label: str
    ok: Tri


@dataclass(frozen=True, slots=True)
class PeriodBar:
    """주봉·월봉 집계 (시가·종가·거래량만 쓴다)."""

    o: float
    c: float
    v: float


def _aggregate(bars: Iterable[Bar], key: Callable[[Bar], str]) -> list[PeriodBar]:
    groups: dict[str, list[Bar]] = {}
    for bar in bars:
        groups.setdefault(key(bar), []).append(bar)
    return [PeriodBar(g[0].o, g[-1].c, total([b.v for b in g])) for g in groups.values()]


def _week_key(bar: Bar) -> str:
    """그 주 월요일 날짜."""
    day = date(int(bar.date[:4]), int(bar.date[4:6]), int(bar.date[6:8]))
    return (day - timedelta(days=day.weekday())).isoformat()


def _month_key(bar: Bar) -> str:
    return bar.date[:6]


def _mean_volume_before(ctx: JudgeContext, days: int) -> float | None:
    """당일을 뺀 직전 days 봉 평균 거래량."""
    n = ctx.n
    return avg([b.v for b in ctx.bars[n - 1 - days : n - 1]]) if n > days else None


def _old_big_candle(ctx: JudgeContext) -> Bar | None:
    """3~18거래일 전의 +10% 장대양봉 중 가장 최근 것 (당일~2일 전은 제외)."""
    bars, n = ctx.bars, ctx.n
    for i in range(n - 4, max(n - 20, 0), -1):
        if bars[i].c / bars[i - 1].c - 1 >= 0.10 and bars[i].c > bars[i].o:
            return bars[i]
    return None


def _ma_cross_up(ctx: JudgeContext, fast: int, slow: int, within: int) -> Tri:
    """지금 fast > slow 이고 최근 within 봉 안에 fast <= slow 였던 적이 있다."""
    now_fast, now_slow = ctx.ma_at(fast), ctx.ma_at(slow)
    if now_fast is None or now_slow is None:
        return None
    if not now_fast > now_slow:
        return False
    for back in range(1, within + 1):
        a, b = ctx.ma_at(fast, back), ctx.ma_at(slow, back)
        if a is not None and b is not None and a <= b:
            return True
    return False


def _close_crosses_ma(ctx: JudgeContext, period: int) -> Tri:
    """전일 종가는 이평선 이하, 당일 종가는 이평선 위."""
    now, prev = ctx.ma_at(period), ctx.ma_at(period, 1)
    if now is None or prev is None:
        return None
    return ctx.closes[-2] <= prev and ctx.close > now


def _stoch_golden(ctx: JudgeContext, max_prev_k: float) -> Tri:
    """최근 3봉 안에 직전 %K 가 max_prev_k 이하인 골든크로스."""
    s, known = ctx.series, False
    for back in range(3):
        k, d = ctx.at(s.stochK, back), ctx.at(s.stochD, back)
        kp, dp = ctx.at(s.stochK, back + 1), ctx.at(s.stochD, back + 1)
        if k is not None and d is not None and kp is not None and dp is not None:
            known = True
            if kp <= max_prev_k and kp <= dp and k > d:
                return True
    return False if known else None


def _band_low_return(ctx: JudgeContext) -> Tri:
    """최근 5봉 안에 종가가 볼린저 하단을 이탈했고 지금은 하단 위로 돌아왔다."""
    now = ctx.at(ctx.series.bbLower)
    if now is None:
        return None
    known = False
    for back in range(1, 6):
        lower = ctx.at(ctx.series.bbLower, back)
        if lower is not None:
            known = True
            if ctx.closes[ctx.n - 1 - back] < lower and ctx.close >= now:
                return True
    return False if known else None


def _band_upper_break(ctx: JudgeContext) -> Tri:
    now, prev = ctx.at(ctx.series.bbUpper), ctx.at(ctx.series.bbUpper, 1)
    return None if now is None or prev is None else ctx.close > now and ctx.closes[-2] <= prev


def _prior_halves(ctx: JudgeContext) -> tuple[list[Bar], list[Bar]]:
    """당일을 뺀 직전 20봉을 앞 10봉·뒤 10봉으로 나눈다."""
    n = ctx.n
    return ctx.bars[n - 21 : n - 11], ctx.bars[n - 11 : n - 1]


def _triangle_break(ctx: JudgeContext) -> Tri:
    """고점 평평(±2%)·저점 상승 수렴 뒤 20일 고가 종가 돌파."""
    if ctx.n < 25:
        return None
    first, second = _prior_halves(ctx)
    flat_high = abs(_high(second) / _high(first) - 1) <= 0.02
    return flat_high and _low(second) > _low(first) and ctx.close > _high([*first, *second])


def _falling_wedge_break(ctx: JudgeContext) -> Tri:
    """P05: 고점·저점이 함께 낮아지며 폭이 좁아진 뒤 직전 5봉 고가를 양봉으로 돌파."""
    if ctx.n < 25:
        return None
    first, second = _prior_halves(ctx)
    hi1, hi2, lo1, lo2 = _high(first), _high(second), _low(first), _low(second)
    wedge = hi2 < hi1 and lo2 < lo1 and (hi2 - lo2) < (hi1 - lo1)
    return wedge and ctx.close > ctx.bars[-1].o and ctx.close > _high(ctx.bars[-6:-1])


def _rsi_divergence(ctx: JudgeContext) -> Tri:
    """P09: 60일 신저점인데 RSI 는 이전 저점보다 높고 상승 장악형이 나왔다."""
    n, bar = ctx.n, ctx.bars[-1]
    if n < 60:
        return None
    prev = ctx.bars[-2]
    trough = n - 60 + _lowest_index(ctx.bars[n - 60 : n - 10])
    rsi_now, rsi_then = ctx.at(ctx.series.rsi), ctx.series.rsi[trough]
    if rsi_now is None or rsi_then is None:
        return None
    new_low = bar.l <= _low(ctx.bars[-60:]) * 1.005
    engulf = bar.c > bar.o and prev.c < prev.o and bar.c >= prev.o and bar.o <= prev.c
    return new_low and rsi_now > rsi_then and engulf


def _ichimoku_break(ctx: JudgeContext) -> Tri:
    """P14: 종가가 구름대 상단 위이고 전환선 >= 기준선."""
    n = ctx.n
    if n < 78:
        return None

    def mid(days: int, back: int) -> float:
        win = ctx.bars[n - back - days : n - back]
        return (_high(win) + _low(win)) / 2

    cloud_top = max((mid(9, 26) + mid(26, 26)) / 2, mid(52, 26))
    return ctx.close > cloud_top and mid(9, 0) >= mid(26, 0)


def _new_high_pullback(ctx: JudgeContext, mean20: float | None) -> Tri:
    """P17: 최근 20봉 안에 250일 신고가 돌파 후 -5% 이내 눌림, 거래량 절반 이하 양봉."""
    n, bars = ctx.n, ctx.bars
    if n < 250:
        return None
    broke = any(bars[i].c > _high(bars[i - 250 : i]) for i in range(max(n - 20, 250), n))
    return (
        broke
        and ctx.close >= _high(bars[-250:]) * 0.95
        and ctx.close > bars[-1].o
        and mean20 is not None
        and bars[-1].v <= mean20 * 0.5
    )


def _cup_and_handle(ctx: JudgeContext) -> Tri:
    """P19: 60봉 저항 대비 10% 이상 깊은 바닥 + 최근 15봉 눌림 12% 이내 + 저항 돌파."""
    n = ctx.n
    if n < 65:
        return None
    win = ctx.bars[n - 61 : n - 1]
    resistance = _high(win)
    return (
        _low(win[15:45]) <= resistance * 0.9
        and _low(ctx.bars[-15:]) >= resistance * 0.88
        and ctx.close > resistance
    )


def _double_bottom(ctx: JudgeContext) -> Tri:
    """P22: 60~31봉 전 저점과 30~2봉 전 저점의 차이가 2% 이내이고 사이 고점을 돌파."""
    n, bars = ctx.n, ctx.bars
    if n < 65:
        return None
    first = n - 60 + _lowest_index(bars[n - 60 : n - 30])
    second = n - 30 + _lowest_index(bars[n - 30 : n - 1])
    if abs(bars[second].l / bars[first].l - 1) > 0.02:
        return False
    return ctx.close > _high(bars[first:second])


def _box_break(ctx: JudgeContext) -> Tri:
    """P23: 직전 40봉 고저 폭 20% 이내 박스 상단을 종가로 돌파."""
    n = ctx.n
    if n < 45:
        return None
    prior = ctx.bars[n - 41 : n - 1]
    hi, lo = _high(prior), _low(prior)
    return hi / lo - 1 <= 0.20 and ctx.close > hi


def _label_core_parts(values: Mapping[str, Sequence[Tri]], flow_skipped: bool) -> dict[str, list[CorePart]]:
    """부분 조건 값에 라벨을 붙인다. 수급 데이터가 없어 통과시킨 항목은 라벨로 구분한다."""
    return {
        combo: [
            CorePart(label + FLOW_SKIPPED_SUFFIX if flow_skipped and label == FLOW_LABEL else label, ok)
            for label, ok in zip(labels, values[combo], strict=True)
        ]
        for combo, labels in CORE_PART_LABELS.items()
    }


def evaluate_screen(
    ctx: JudgeContext, cond: Mapping[str, Tri],
) -> tuple[dict[str, Tri], dict[str, list[CorePart]]]:
    """(ALL_SCREEN_DEFS 순서의 {id: 충족 여부}, 핵심 조합별 부분 조건). 봉이 2개 미만이면 전부 확인 불가."""
    if ctx.n < 2:
        unknown = {combo: [None] * len(labels) for combo, labels in CORE_PART_LABELS.items()}
        return {d.id: None for d in ALL_SCREEN_DEFS}, _label_core_parts(unknown, flow_skipped=False)

    n, bars, close = ctx.n, ctx.bars, ctx.close
    bar, prev = bars[-1], bars[-2]
    finance, rsi, gap20 = ctx.extra.finance, ctx.at(ctx.series.rsi), ctx.gap20
    ma5, ma20, ma60 = ctx.ma5, ctx.ma20, ctx.ma60
    hist = ctx.series.macdHist
    risk_free, market_cap = finance.riskFree, finance.marketCapEok

    turnover = (close * bar.v) / EOK  # 당일 거래대금(억)
    mean5, mean20 = _mean_volume_before(ctx, 5), _mean_volume_before(ctx, 20)

    def volume_ge(mean: float | None, multiple: float) -> Tri:
        return None if mean is None or mean <= 0 else bar.v >= mean * multiple

    # 캔들 모양
    bullish = close > bar.o
    span = max(bar.h - bar.l, 1e-9)
    upper_wick = (bar.h - max(bar.o, close)) / span
    lower_wick = min(bar.o, close) - bar.l
    body = abs(close - bar.o)
    long_lower = bullish and lower_wick > 0 and lower_wick >= max(body, span * 0.3)
    three_down_then_up: Tri = all(b.c < b.o for b in bars[-4:-1]) and bullish if n >= 5 else None

    # 3~18거래일 전 장대양봉과 그 뒤 거래량 감소
    big_old = _old_big_candle(ctx)
    big_known: Tri = big_old is not None if n >= 20 else None

    def volume_dried(ratio: float) -> Tri:
        if big_old is None:
            return None if big_known is None else False
        return bar.v <= big_old.v * ratio

    # 주봉·월봉
    weeks, months = _aggregate(bars, _week_key), _aggregate(bars, _month_key)
    week_ma20 = avg([w.c for w in weeks[-20:]]) if len(weeks) >= 20 else None
    week_ma20_prev = avg([w.c for w in weeks[-21:-1]]) if len(weeks) >= 21 else None
    weekly_above: Tri = None if week_ma20 is None else close > week_ma20

    # 수급. 핵심 조합의 수급 필터는 데이터가 없으면 적용하지 않는다
    foreign5, organ5 = ctx.foreign5, ctx.organ5
    trend5 = ctx.extra.trend[:5]
    individual5 = sum_or_none([t.individual for t in trend5])
    flow_known = foreign5 is not None and organ5 is not None
    flow_or_skip: Tri = foreign5 + organ5 > 0 if flow_known else True

    def five_day_buying(values: list[float | None]) -> Tri:
        if len(values) < 5 or any(v is None for v in values):
            return None
        return all(v is not None and v > 0 for v in values)

    hh60_prev, hh250, ll250 = ctx.hh(60, 1), ctx.hh(250), ctx.ll(250)
    ll5, ll60, hh20 = ctx.ll(5), ctx.ll(60), ctx.hh(20)
    triangle = _triangle_break(ctx)
    band_return, band_break = _band_low_return(ctx), _band_upper_break(ctx)
    support60: Tri = None if ma60 is None else bar.l <= ma60 * 1.02 and close >= ma60 * 0.98
    near_high: Tri = None if hh250 is None else close >= hh250 * 0.90
    cross_ma120 = _close_crosses_ma(ctx, 120)
    oversold: Tri = tri_any(_le(gap20, -0.05), _le(rsi, 40))
    recent_rsi = [ctx.at(ctx.series.rsi, back) for back in range(3)]

    out: dict[str, Tri] = {}

    # ── 핵심 조합 (부분 조건 순서는 CORE_PART_LABELS 와 같다) ──
    core: dict[str, tuple[Tri, ...]] = {}
    core["R1"] = (
        None if ll60 is None else bar.l <= ll60 * 1.10,
        None if ctx.pct_change is None or n < 4
        else ctx.pct_change <= -0.05 or close / ctx.closes[-4] - 1 <= -0.05,
        _le(rsi, 35),
        tri_any(lower_wick >= 1.5 * body and lower_wick > 0, volume_ge(mean20, 1.5)),
    )
    core["R5"] = (
        None if ll5 is None or ll60 is None else ll5 <= ll60 * 1.02,
        bullish,
        volume_ge(mean20, 2),
        True if any(r is not None and r <= 30 for r in recent_rsi) else None if rsi is None else False,
    )
    core["R3"] = (triangle, volume_ge(mean20, 1.5), _ge(rsi, 55), flow_or_skip)
    core["R4"] = (oversold, three_down_then_up, flow_or_skip)
    for combo, values in core.items():
        out[combo] = tri_all(*values)

    # ── 조건식 23종 ──
    out["P01"] = tri_all(_close_crosses_ma(ctx, 20), volume_ge(mean5, 1.2))
    out["P02"] = tri_all(_le(rsi, 35), band_return, three_down_then_up, _ge(market_cap, 1000))
    out["P03"] = tri_all(
        cond["C02"],
        avg([(b.c * b.v) / EOK for b in bars[-5:]]) >= 300 if n >= 5 else None,
        None if ma5 is None else bullish and abs(close / ma5 - 1) <= 0.015 and bar.l <= ma5 * 1.015,
    )
    out["P04"] = tri_all(
        None if hh20 is None else -0.25 <= close / hh20 - 1 <= -0.12,
        bar.v <= max(b.v for b in bars[-20:]) * 0.3 if n >= 20 else None,
        min(ctx.series.obv[-5:]) > min(ctx.series.obv[-10:-5]) if n >= 10 else None,
    )
    out["P05"] = tri_all(
        _falling_wedge_break(ctx),
        hist[-1] > 0 and any(h <= 0 for h in hist[-4:-1]) if n >= 35 else None,
    )
    out["P06"] = tri_all(
        weekly_above,
        None if week_ma20 is None or week_ma20_prev is None else week_ma20 > week_ma20_prev,
        weeks[-1].v >= weeks[-2].v * 1.5 if len(weeks) >= 2 else None,
    )
    out["P07"] = tri_all(
        big_known,
        volume_dried(0.3),
        None if ma5 is None or not ma20 else abs(ma5 / ma20 - 1) <= 0.03,
        turnover >= 100,
        risk_free,
    )
    out["P08"] = tri_all(support60, long_lower, cond["C31"], turnover >= 100)
    out["P09"] = tri_all(_rsi_divergence(ctx), turnover >= 100)
    out["P10"] = tri_all(
        _stoch_golden(ctx, 25), support60, None if ma20 is None else close / ma20 * 100 <= 96
    )
    out["P11"] = tri_all(
        None if hh60_prev is None else close > hh60_prev,
        volume_ge(mean20, 3),
        bullish and upper_wick <= 0.3,
        turnover >= 200,
    )
    out["P12"] = tri_all(turnover >= 500, cond["C19"], volume_ge(mean20, 2), cond["C02"], risk_free)
    out["P13"] = tri_all(cross_ma120, turnover >= 150, cond["C31"])
    out["P14"] = tri_all(_ichimoku_break(ctx), volume_ge(mean20, 1.5))
    out["P15"] = tri_all(
        bar.o / prev.c - 1 >= 0.02 and close >= bar.o and bar.l >= bar.o * 0.995,
        bar.v >= prev.v * 2 if prev.v > 0 else None,
        risk_free,
    )
    out["P16"] = tri_all(cond["C15"], band_break, volume_ge(mean5, 3))
    out["P17"] = _new_high_pullback(ctx, mean20)
    out["P18"] = tri_all(near_high, turnover >= 300, _ge(market_cap, 5000), weekly_above)
    out["P19"] = tri_all(_cup_and_handle(ctx), volume_ge(mean20, 1.3))
    out["P20"] = tri_all(
        None if ctx.pct_change is None else bullish and 0.04 <= ctx.pct_change <= 0.12,
        upper_wick <= 0.2,
        turnover >= 300,
        cond["C04"],
    )
    out["P21"] = tri_all(triangle, volume_ge(mean20, 1.5), _ge(rsi, 55))
    out["P22"] = tri_all(_double_bottom(ctx), volume_ge(mean20, 1.2))
    out["P23"] = tri_all(_box_break(ctx), volume_ge(mean20, 1.5), cond["C31"])

    # ── 개별 조건 50개 ──
    out["K01"] = tri_all(big_known, volume_dried(0.5), cond["C04"])
    out["K02"] = cond["C11"]
    out["K03"] = turnover >= 500
    out["K04"] = foreign5 > 0 and organ5 > 0 if flow_known else None
    out["K05"] = turnover >= 100
    out["K06"] = cond["C19"]
    out["K07"] = tri_all(cond["C15"], band_break)
    out["K08"] = near_high
    out["K09"] = cross_ma120
    out["K10"] = volume_ge(mean5, 3)
    out["K11"] = all(b.c > b.o for b in bars[-3:]) if n >= 3 else None
    out["K12"] = bar.o > prev.c and close >= bar.o and bar.l >= bar.o * 0.995
    out["K13"] = tri_all(
        None if ma20 is None else bar.l <= ma20 * 1.02 and close >= ma20 * 0.98, _le(ctx.vol_ratio, 1)
    )
    out["K14"] = support60
    out["K15"] = _ma_cross_up(ctx, 5, 20, 5)
    out["K16"] = _ma_cross_up(ctx, 20, 60, 10)
    out["K17"] = cond["C02"]
    out["K18"] = weekly_above
    out["K19"] = months[-1].c > months[-1].o and months[-2].c < months[-2].o if len(months) >= 2 else None
    out["K20"] = long_lower
    out["K21"] = None if ll250 is None else close <= ll250 * 1.15 and bullish
    out["K22"] = tri_all(oversold, three_down_then_up)
    out["K23"] = five_day_buying([t.foreign for t in trend5])
    out["K24"] = five_day_buying([t.organ for t in trend5])
    out["K25"] = None  # 연기금 분리 데이터 없음
    out["K26"] = None  # 외인 보유율은 10거래일만 제공
    out["K27"] = individual5 < 0 and foreign5 > 0 and organ5 > 0 if flow_known and individual5 is not None else None
    out["K28"] = volume_ge(mean20, 2)
    out["K29"] = None  # 프로그램 비차익 데이터 없음
    out["K30"] = None if rsi is None else 40 <= rsi <= 65
    out["K31"] = _le(rsi, 30)
    out["K32"] = cond["C38"]
    out["K33"] = hist[-1] > 0 and hist[-2] <= 0 if n >= 35 else None
    out["K34"] = _stoch_golden(ctx, math.inf)
    out["K35"] = cond["C31"]
    out["K36"] = band_return
    out["K37"] = _ge(market_cap, 1000)
    out["K38"] = _ge(market_cap, 5000)
    out["K39"] = _ge(market_cap, 10000)
    out["K40"] = (
        None if finance.pbr is None or finance.quarterProfit is None
        else 0 < finance.pbr <= 1 and finance.quarterProfit > 0
    )
    is_loss = finance.eps is not None and finance.eps < 0
    out["K41"] = False if is_loss else None if finance.per is None else 0 < finance.per <= 10
    out["K42"] = _ge(finance.roe, 10)
    out["K43"] = _ge(finance.opMargin, 10)
    out["K44"] = _ge(finance.revenueGrowth, 15)
    out["K45"] = None  # 어닝 서프라이즈 예상 데이터 없음
    out["K46"] = _le(finance.debtRatio, 100)
    out["K47"] = _ge(finance.reserveRatio, 500)
    out["K48"] = _ge(finance.dividendYield, 3)
    out["K49"] = finance.treasuryDisclosure
    out["K50"] = risk_free
    return out, _label_core_parts(core, flow_skipped=not flow_known)


@dataclass(frozen=True, slots=True)
class ScreenResult:
    """status: 통과 / 확인 필요 / 미통과 / 제외."""

    status: str
    matched: list[str]
    unknownSelected: list[str]
    notes: list[str]


def screen_stock(comp: Computed, strategies: Sequence[str], conditions: Sequence[str]) -> ScreenResult:
    """선택한 조건식은 하나 이상(OR), 개별 조건은 전부(AND) 충족해야 통과. 제외 사유가 우선한다."""
    strategy_values = [(i, comp.screen.get(i)) for i in strategies]
    condition_values = [(i, comp.screen.get(i)) for i in conditions]
    matched = [SCREEN_NAMES.get(i, i) for i, v in strategy_values if v is True]
    unknown = [SCREEN_NAMES.get(i, i) for i, v in [*strategy_values, *condition_values] if v is None]

    strategy_ok = not strategies or bool(matched)
    strategy_unknown = any(v is None for _, v in strategy_values)
    conditions_ok = tri_all(*(v for _, v in condition_values))
    if comp.exclusions:
        status = "제외"
    elif strategy_ok and conditions_ok is True:
        status = "통과"
    elif conditions_ok is not False and (
        strategy_unknown or (strategy_ok and conditions_ok is None)
    ):
        status = "확인 필요"
    else:
        status = "미통과"

    notes: list[str] = []
    if comp.metrics.foreign5 is None or comp.metrics.organ5 is None:
        notes = [f"{i} 수급 필터 미적용 (수급 데이터 없음)" for i in strategies if i in ("R3", "R4")]
    return ScreenResult(status, matched, unknown, notes)
