"""조건 50 (C01~C50) 판정.

원본 engine.ts 의 `cond.C01`~`cond.C50` 과 1:1 대응한다. 경계(>=, >)와 상수는 원본 그대로다.
데이터가 없어 판정할 수 없으면 False 가 아니라 None 을 돌려준다.
"""
from __future__ import annotations

from .context import JudgeContext, is_squeeze
from .indicators import avg, js_round
from .types import Tri

CONDITION_IDS: tuple[str, ...] = tuple(f"C{i:02d}" for i in range(1, 51))


def _gt(a: float | None, b: float | None) -> Tri:
    return None if a is None or b is None else a > b


def _ma_cross_recent(ctx: JudgeContext) -> Tri:
    """C10: 5일선이 20일선 위에 있고, 최근 5봉 안에 아래(또는 같음)였던 적이 있다."""
    if ctx.ma5 is None or ctx.ma20 is None:
        return None
    if not ctx.ma5 > ctx.ma20:
        return False
    for back in range(1, 6):
        a, b = ctx.ma_at(5, back), ctx.ma_at(20, back)
        if a is not None and b is not None and a <= b:
            return True
    return False


def _rsi_escape(ctx: JudgeContext) -> Tri:
    """C37: 최근 5봉 안에 RSI 가 30 미만에서 30 이상으로 올라왔다."""
    known = False
    for back in range(5):
        now, prev = ctx.at(ctx.series.rsi, back), ctx.at(ctx.series.rsi, back + 1)
        if now is not None and prev is not None:
            known = True
            if prev < 30 and now >= 30:
                return True
    return False if known else None


def _macd_cross_recent(ctx: JudgeContext) -> Tri:
    """C38: MACD 히스토그램이 양수이고, 최근 5봉 안에 0 이하였던 적이 있다."""
    if ctx.n < 35:
        return None
    hist = ctx.series.macdHist
    return hist[-1] > 0 and any(h <= 0 for h in hist[-6:-1])


def _stoch_cross_recent(ctx: JudgeContext) -> Tri:
    """C40: 최근 3봉 안에 %K 30 이하에서 골든크로스."""
    known = False
    s = ctx.series
    for back in range(3):
        k, d = ctx.at(s.stochK, back), ctx.at(s.stochD, back)
        kp, dp = ctx.at(s.stochK, back + 1), ctx.at(s.stochD, back + 1)
        if k is not None and d is not None and kp is not None and dp is not None:
            known = True
            if kp <= 30 and kp <= dp and k > d:
                return True
    return False if known else None


def _trend_conditions(ctx: JudgeContext) -> dict[str, Tri]:
    """C01~C14: 이동평균 배열·기울기·이격."""
    close, ma5, ma20, ma60 = ctx.close, ctx.ma5, ctx.ma20, ctx.ma60
    ma120, ma200 = ctx.ma_at(120), ctx.ma_at(200)
    all_ma = ma5 is not None and ma20 is not None and ma60 is not None
    return {
        "C01": _gt(ma5, ma20),
        "C02": ma5 > ma20 > ma60 if all_ma else None,
        "C03": ma20 > ma60 > ma120 if ma20 is not None and ma60 is not None and ma120 is not None else None,
        "C04": _gt(close, ma20),
        "C05": _gt(close, ma60),
        "C06": _gt(close, ma200),
        "C07": _gt(ma20, ctx.ma_at(20, 5)),
        "C08": _gt(ma60, ctx.ma_at(60, 10)),
        "C09": _gt(ma200, ctx.ma_at(200, 20)),
        "C10": _ma_cross_recent(ctx),
        "C11": abs(ma5 / ma20 - 1) <= 0.015 if ma5 is not None and ma20 else None,
        "C12": max(ma5, ma20, ma60) / min(ma5, ma20, ma60) - 1 <= 0.03 if all_ma else None,
        "C13": None if ctx.gap20 is None else -0.03 <= ctx.gap20 <= 0.03,
        "C14": ctx.bars[-1].l <= ma20 * 1.02 and close >= ma20 * 0.99 if ma20 is not None else None,
    }


def _price_conditions(ctx: JudgeContext) -> dict[str, Tri]:
    """C15~C27: 변동성 수축·신고가·장대양봉·저점 상승."""
    n, close, big = ctx.n, ctx.close, ctx.big_candle
    hh20, ll20 = ctx.hh(20), ctx.ll(20)
    hh250, ll250 = ctx.hh(250), ctx.ll(250)
    tr5, tr20 = ctx.tr_avg(5), ctx.tr_avg(20)
    ll10, ll10_prev = ctx.ll(10), ctx.ll(10, 10)
    big_known = n >= 19
    return {
        "C15": is_squeeze(ctx.series.bandWidth),
        "C16": hh20 / ll20 - 1 <= 0.12 if hh20 is not None and ll20 else None,
        "C17": tr5 <= tr20 * 0.8 if tr5 is not None and tr20 is not None else None,
        "C18": -0.12 <= close / hh20 - 1 <= -0.03 if hh20 else None,
        "C19": _gt(close, ctx.hh(20, 1)),
        "C20": _gt(close, ctx.hh(60, 1)),
        "C21": None if hh250 is None else close >= hh250 * 0.90,
        "C22": _gt(close, ctx.hh(250, 1)),
        "C23": None if ll250 is None else close >= ll250 * 1.30,
        "C24": big is not None if big_known else None,
        # 이력이 19봉 미만이어도 장대양봉이 있으면 원본처럼 판정한다
        "C25": big.mid <= close if big is not None else (False if big_known else None),
        "C26": None
        if ctx.pct_change is None
        else close > ctx.bars[-1].o and 0 < ctx.pct_change < 0.08,
        "C27": _gt(ll10, ll10_prev),
    }


def _volume_conditions(ctx: JudgeContext) -> dict[str, Tri]:
    """C28~C34: 거래량·OBV·거래대금."""
    n, bars, obv, ratio = ctx.n, ctx.bars, ctx.series.obv, ctx.vol_ratio
    has20 = n >= 20
    hh20_prev = ctx.hh(20, 1)
    up_down: Tri = None
    if n >= 21:
        up = down = 0.0
        for i in range(n - 20, n):
            if bars[i].c > bars[i - 1].c:
                up += bars[i].v
            elif bars[i].c < bars[i - 1].c:
                down += bars[i].v
        up_down = up >= down * 1.2
    return {
        "C28": None if ratio is None else ratio >= 2.0,
        "C29": None if ratio is None else ratio >= 1.5,
        "C30": None if ratio is None else ratio <= 0.6,
        "C31": obv[-1] > avg(obv[-20:]) if has20 else None,
        "C32": None if hh20_prev is None else obv[-1] >= max(obv[-20:]) and ctx.close <= hh20_prev,
        "C33": up_down,
        "C34": avg([b.c * b.v for b in bars[-20:]]) >= 5_000_000_000 if has20 else None,
    }


def _oscillator_conditions(ctx: JudgeContext) -> dict[str, Tri]:
    """C35~C43: RSI·MACD·스토캐스틱·ADX·%B·MFI."""
    s = ctx.series
    rsi, pct_b, mfi = ctx.at(s.rsi), ctx.at(s.pctB), ctx.at(s.mfi)
    adx, plus_di, minus_di = ctx.at(s.adx), ctx.at(s.plusDI), ctx.at(s.minusDI)
    hist = s.macdHist
    return {
        "C35": None if rsi is None else 50 <= rsi < 70,
        "C36": None if rsi is None else 35 <= rsi < 50,
        "C37": _rsi_escape(ctx),
        "C38": _macd_cross_recent(ctx),
        "C39": hist[-1] > hist[-2] > hist[-3] > hist[-4] if ctx.n >= 38 else None,
        "C40": _stoch_cross_recent(ctx),
        "C41": adx >= 20 and plus_di > minus_di
        if adx is not None and plus_di is not None and minus_di is not None
        else None,
        "C42": None if pct_b is None else 0.5 <= pct_b <= 1.0,
        "C43": None if mfi is None else 50 <= mfi < 80,
    }


def _external_conditions(ctx: JudgeContext) -> dict[str, Tri]:
    """C44~C50: 지수 대비 강도·수급·밸류에이션."""
    finance = ctx.extra.finance
    per, pbr = finance.per, finance.pbr
    is_loss = finance.eps is not None and finance.eps < 0
    return {
        "C44": _gt(ctx.rel_strength, 0),
        "C45": _gt(ctx.foreign5, 0),
        "C46": _gt(ctx.organ5, 0),
        "C47": None if ctx.both_days is None else ctx.both_days >= 3,
        "C48": None if ctx.ratio_delta is None else js_round(ctx.ratio_delta * 100) / 100 >= 0.1,
        # 적자 기업은 PER 유무와 무관하게 미충족
        "C49": False if is_loss else None if per is None else 0 < per <= 15,
        "C50": None if pbr is None else 0 < pbr <= 1.0,
    }


def evaluate_conditions(ctx: JudgeContext) -> dict[str, Tri]:
    """C01~C50 순서로 정렬된 판정 결과."""
    return {
        **_trend_conditions(ctx),
        **_price_conditions(ctx),
        **_volume_conditions(ctx),
        **_oscillator_conditions(ctx),
        **_external_conditions(ctx),
    }
