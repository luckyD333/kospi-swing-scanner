"""판정단 24명 규칙 투표와 거장 12명 집계.

모든 판정은 가중치 조건표로 계산한다. 실제 인물의 의견이나 LLM 호출이 아니다.
`judge_specs` 가 사람별 조건표를 만들고, `evaluate` 가 조건표 하나를 판정으로 바꾼다.
"""
from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass, replace
from itertools import pairwise
from typing import TYPE_CHECKING

from .context import JudgeContext
from .indicators import avg, ema_series, js_round, total
from .jsfmt import number_str, round_locale, to_fixed
from .plan import SUB_DOWNTREND
from .screen import tri_any
from .types import Tri

if TYPE_CHECKING:
    from .engine import Computed

BUY, NEUTRAL, SELL, HOLD = "매수", "중립", "매도", "판단 유보"
MASTER_NOS = range(8, 20)  # 거장 12명


@dataclass(frozen=True, slots=True)
class JudgeCond:
    label: str
    weight: int
    value: Tri
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class JudgeSpec:
    """invert: 점수가 높을수록 매도인 하락론자. cap_neutral: 점수 상한에 걸리면 매수를 중립으로 낮춘다."""

    no: int
    name: str
    group: str
    strategy: str
    conds: tuple[JudgeCond, ...]
    invert: bool = False
    cap_neutral: bool = False


@dataclass(frozen=True, slots=True)
class Judge:
    """confidence 는 조건 충족 정도이지 수익 확률이 아니다. coverage 는 확인된 가중치 합(%)."""

    no: int
    name: str
    group: str
    strategy: str
    verdict: str
    confidence: int | None
    coverage: int
    score: int | None
    reason: str
    unknown: list[str]


@dataclass(frozen=True, slots=True)
class VoteSummary:
    buy: int
    neutral: int
    sell: int
    hold: int
    representative: str


def _reason(known: list[JudgeCond], unknown: list[str], coverage: int) -> str:
    def text(c: JudgeCond) -> str:
        return f"{c.label}({c.detail})" if c.detail else c.label

    by_weight = sorted(known, key=lambda c: -c.weight)
    met = [text(c) for c in by_weight if c.value][:2]
    unmet = next((text(c) for c in by_weight if not c.value), None)
    basis = f"{'·'.join(met)} 충족이 근거다." if met else "충족한 핵심 조건이 없다."
    basis += "핵심 조건이 모두 충족됐다." if unmet is None else f"다만 {unmet}은(는) 미충족이다."
    reason = basis + (f" 미확인: {unknown[0]}." if unknown else "")
    if len(reason) < 70:
        reason += f" 근거 충족률 {coverage}%이며 확신 %는 조건 충족 정도이지 수익 확률이 아니다."
    return basis[:114] + "…" if len(reason) > 115 else reason


def evaluate(spec: JudgeSpec) -> Judge:
    known = [c for c in spec.conds if c.value is not None]
    unknown = [c.label for c in spec.conds if c.value is None]
    coverage = sum(c.weight for c in known)
    if coverage < 50:
        missing = f"미확인: {', '.join(unknown[:2])}." if unknown else ""
        return Judge(
            spec.no, spec.name, spec.group, spec.strategy, HOLD, None, coverage, None,
            f"확인 가능한 근거가 {coverage}%뿐이라 판정을 유보한다. {missing}", unknown,
        )

    score = js_round((sum(c.weight for c in known if c.value) / coverage) * 100)
    if score >= 65:
        verdict, confidence = SELL if spec.invert else BUY, score
    elif score >= 40:
        verdict, confidence = NEUTRAL, 62 - abs(score - 52)
    else:
        verdict, confidence = "매도 근거 약함" if spec.invert else SELL, 100 - score
    if coverage < 70:
        confidence = min(confidence, 70)
    if spec.cap_neutral and verdict == BUY:
        verdict, confidence = NEUTRAL, 50
    return Judge(
        spec.no, spec.name, spec.group, spec.strategy, verdict, confidence, coverage, score,
        _reason(known, unknown, coverage), unknown,
    )


def _no_heavy_drop(ctx: JudgeContext) -> Tri:
    """최근 5봉에 -7% 급락과 거래량 2배가 겹친 날이 없다."""
    bars, n = ctx.bars, ctx.n
    if n < 26:
        return None
    return not any(
        bars[i].c / bars[i - 1].c - 1 <= -0.07 and bars[i].v >= avg([b.v for b in bars[i - 20 : i]]) * 2
        for i in range(n - 5, n)
    )


def _volatility(closes: list[float]) -> float | None:
    """최근 250거래일 로그수익률의 연환산 변동성(%)."""
    win = closes[-251:]
    if len(win) < 100:
        return None
    rets = [math.log(b / a) for a, b in pairwise(win)]
    mean = avg(rets)
    return math.sqrt(avg([(r - mean) * (r - mean) for r in rets])) * math.sqrt(250) * 100


def _breakout_held(ctx: JudgeContext) -> Tri:
    """2~5봉 전에 20일 고가를 돌파했고 이후 종가가 한 번도 돌파선 아래로 가지 않았다."""
    bars, n = ctx.bars, ctx.n
    for i in range(n - 3, n - 7, -1):
        if i < 20:
            return None
        line = max(b.h for b in bars[i - 20 : i])
        if bars[i].c > line and all(b.c >= line for b in bars[i + 1 :]):
            return True
    return False


def _box_within_15pct(ctx: JudgeContext) -> Tri:
    if ctx.n < 21:
        return None
    win = ctx.bars[-21:-1]
    return max(b.h for b in win) / min(b.l for b in win) - 1 <= 0.15


def _negate(value: Tri) -> Tri:
    return None if value is None else not value


def _at_least(value: float | None, limit: float) -> Tri:
    return None if value is None else value >= limit


def _at_most(value: float | None, limit: float) -> Tri:
    return None if value is None else value <= limit


def _positive_at_most(value: float | None, limit: float) -> Tri:
    return None if value is None else 0 < value <= limit


def _fixed_detail(value: float | None, digits: int, suffix: str = "") -> str | None:
    return None if value is None else f"{to_fixed(value, digits)}{suffix}"


def _account_weights(comp: Computed) -> tuple[float | None, float | None]:
    """(시드 대비 종목 비중 %, 손절 시 손실 %). 시드나 보유 수량이 없으면 None."""
    extra, plan, close = comp.ctx.extra, comp.plan, comp.ctx.close
    if not extra.seed or extra.holdingQty is None:
        return None, None
    weight = (extra.holdingQty * close) / extra.seed * 100
    risk = None if plan is None else (extra.holdingQty * max(close - plan.stop, 0)) / extra.seed * 100
    return weight, risk


def _ema(ctx: JudgeContext, period: int, back: int = 0) -> float | None:
    if ctx.n < period + back:
        return None
    return ema_series(ctx.closes, period)[-1 - back]


def _adr20(ctx: JudgeContext) -> float | None:
    if ctx.n < 20:
        return None
    return avg([(b.h - b.l) / b.c for b in ctx.bars[-20:] if b.c]) * 100


def _trading_value20(ctx: JudgeContext) -> float | None:
    if ctx.n < 20:
        return None
    return avg([b.c * b.v for b in ctx.bars[-20:]])


def _demand_surge(ctx: JudgeContext) -> Tri:
    bars, n = ctx.bars, ctx.n
    if n < 36:
        return None
    return any(
        bars[i].c / bars[i - 1].c - 1 >= 0.10
        and bars[i].v >= avg([b.v for b in bars[i - 20 : i]]) * 2
        for i in range(n - 15, n)
    )


def _dry_pullback(ctx: JudgeContext) -> Tri:
    bars, n = ctx.bars, ctx.n
    if n < 36:
        return None
    surge = [i for i in range(n - 15, n) if bars[i].c / bars[i - 1].c - 1 >= 0.10 and bars[i].v >= avg([b.v for b in bars[i - 20 : i]]) * 2]
    if not surge:
        return False
    i = surge[-1]
    if i >= n - 1:
        return False
    return avg([b.v for b in bars[i + 1 :]]) <= bars[i].v * 0.6


def _darvas_box(ctx: JudgeContext) -> tuple[Tri, Tri]:
    """(박스 형성 확인, 박스 상단 돌파). 상단·하단 각 3거래일 유지 규칙 근사."""
    bars, n = ctx.bars, ctx.n
    if n < 30:
        return None, None
    win = bars[-30:-1]
    top_i = max(range(len(win)), key=lambda i: win[i].h)
    top = win[top_i].h
    if len(win) - top_i < 4:
        return False, False
    after = win[top_i + 1 :]
    bottom = min(b.l for b in after)
    formed = len(after) >= 3 and all(b.h <= top for b in after) and min(b.l for b in after[-3:]) >= bottom
    width_ok = top / bottom - 1 <= 0.20 if bottom else False
    return (formed and width_ok), (formed and width_ok and bars[-1].c > top)


def judge_specs(comp: Computed) -> list[JudgeSpec]:
    """24명의 조건표. 7번은 5·6번의 점수 차이를 조건으로 쓴다."""
    ctx, c, m, plan = comp.ctx, comp.conditions, comp.metrics, comp.plan
    extra, f, stage = ctx.extra, ctx.extra.finance, comp.signal.stage
    close, bars = ctx.close, ctx.bars
    capped = bool(comp.score.capReasons)
    score60 = _at_least(comp.score.value, 60)

    # 매매 계획이 없으면 손익비·손절폭은 확인 불가가 아니라 미충족
    rr = None if plan is None else plan.rr
    stop_width = None if plan is None else (plan.entry - plan.stop) / plan.entry
    rr_15, rr_20 = rr is not None and rr >= 1.5, rr is not None and rr >= 2

    index_above_ma60: Tri = None
    if extra.indexBars is not None and len(extra.indexBars) >= 60:
        index_closes = [b.c for b in extra.indexBars]
        index_above_ma60 = index_closes[-1] > avg(index_closes[-60:])

    is_loss = f.eps is not None and f.eps < 0

    def per_le(limit: float) -> Tri:
        return False if is_loss else _positive_at_most(f.per, limit)

    per_detail = _fixed_detail(f.per, 1, "배")
    peg = None
    if not is_loss and f.per is not None and f.epsGrowth is not None and f.epsGrowth > 0:
        peg = f.per / f.epsGrowth
    per_pbr: Tri = None
    if is_loss:
        per_pbr = False
    elif f.per is not None and f.pbr is not None:
        per_pbr = f.per > 0 and f.pbr > 0 and f.per * f.pbr <= 22.5

    flow_known = m.foreign5 is not None and m.organ5 is not None
    volume5 = total([b.v for b in bars[-5:]])
    flow_share = (m.foreign5 + m.organ5) / volume5 if flow_known and volume5 > 0 else None

    ma50, ma150, ma200 = ctx.ma_at(50), ctx.ma_at(150), ctx.ma_at(200)
    long_ma = ma150 is not None and ma200 is not None
    high250 = ctx.hh(250)
    weight_pct, risk_pct = _account_weights(comp)

    foreign_or_organ = tri_any(c["C45"], c["C46"])
    ema9, ema21, ema50 = _ema(ctx, 9), _ema(ctx, 21), _ema(ctx, 50)
    ema_stack = None if None in (ema9, ema21, ema50) else ema9 > ema21 > ema50 and ema9 > (_ema(ctx, 9, 5) or 0)
    pullback_ema = None if ema9 is None or ema21 is None else (
        close > ema9 and min(abs(bars[-1].l / ema9 - 1), abs(bars[-1].l / ema21 - 1)) <= 0.02
    )
    ema9_touch = None if ema9 is None else bars[-1].l <= ema9 * 1.01 and close > ema9
    adr20, tv20 = _adr20(ctx), _trading_value20(ctx)
    darvas_formed, darvas_break = _darvas_box(ctx)
    ma20 = ctx.ma_at(20)
    hh60 = ctx.hh(60, 1)
    confluence = None if ma20 is None or hh60 is None else abs(close / ma20 - 1) <= 0.03 and abs(hh60 / ma20 - 1) <= 0.10
    momentum20 = None if ctx.n < 21 else close / bars[-21].c - 1 >= 0.20 or bool(c["C24"])
    index_rising = None
    if extra.indexBars is not None and len(extra.indexBars) >= 70:
        ic = [b.c for b in extra.indexBars]
        index_rising = avg(ic[-60:]) > avg(ic[-70:-10])
    low_debt = _at_most(f.debtRatio, 100)
    not_bad = None if extra.badDisclosure is None else not extra.badDisclosure

    bull = JudgeSpec(5, "상승론자", "찬반 토론", "사야 할 근거", (
        JudgeCond("장기 정배열", 15, c["C03"]),
        JudgeCond("52주 고가 근접", 15, c["C21"]),
        JudgeCond("20일 고가 돌파", 15, c["C19"]),
        JudgeCond("외인 또는 기관 순매수", 15, foreign_or_organ),
        JudgeCond("OBV 상승", 10, c["C31"]),
        JudgeCond("지수 대비 강세", 10, c["C44"]),
        JudgeCond("손익비 2.0 이상", 10, rr_20, "자리 없음" if rr is None else f"1:{number_str(rr)}"),
        JudgeCond("저PER 또는 저PBR", 10, tri_any(c["C49"], c["C50"])),
    ))
    bear = JudgeSpec(6, "하락론자", "찬반 토론", "팔아야 할 근거", (
        JudgeCond("MA60 아래+하락", 20, comp.signal.sub == SUB_DOWNTREND),
        JudgeCond("20일선 아래", 15, _negate(c["C04"])),
        JudgeCond("외인·기관 동반 순매도", 15, m.foreign5 < 0 and m.organ5 < 0 if flow_known else None),
        JudgeCond("과열(5단계)", 15, stage == 5),
        JudgeCond("MA5 < MA20", 10, _negate(c["C01"])),
        JudgeCond("OBV 약세", 10, _negate(c["C31"])),
        JudgeCond(
            "적자 또는 PER 40 초과", 10,
            True if is_loss else None if f.per is None else f.per <= 0 or f.per > 40,
            "EPS 음수" if is_loss else per_detail,
        ),
        JudgeCond("손익비 부족/자리 없음", 5, rr is None or rr < 1),
    ), invert=True)
    bull_score, bear_score = evaluate(bull).score, evaluate(bear).score

    return [
        JudgeSpec(1, "시장 분석가", "기초 분석", "차트·이평선·거래량", (
            JudgeCond("중기 정배열", 20, c["C02"]),
            JudgeCond("60일선 위", 15, c["C05"]),
            JudgeCond("20일선 상승", 15, c["C07"]),
            JudgeCond("20일 고가 돌파", 15, c["C19"]),
            JudgeCond("OBV 상승", 15, c["C31"]),
            JudgeCond("상승일 거래량 우위", 10, c["C33"]),
            JudgeCond(
                "RSI 45~70 구간", 10, None if m.rsi is None else 45 <= m.rsi < 70, _fixed_detail(m.rsi, 1)
            ),
        )),
        JudgeSpec(2, "뉴스 분석가", "기초 분석", "공시·일정·이슈", (
            JudgeCond("악재 공시 없음", 40, not_bad),
            JudgeCond("호재성 뉴스 존재", 20, extra.goodNews),
            JudgeCond("임박한 위험 일정 없음", 20, None),
            JudgeCond("최근 급락+거래량 급증 없음", 20, _no_heavy_drop(ctx)),
        )),
        JudgeSpec(3, "여론 분석가", "기초 분석", "외국인·기관 수급", (
            JudgeCond("외국인 5일 순매수", 20, c["C45"]),
            JudgeCond("기관 5일 순매수", 20, c["C46"]),
            JudgeCond("외인 보유율 상승", 20, c["C48"]),
            JudgeCond("동반 매수 3일 이상", 15, c["C47"]),
            JudgeCond("수급 강도(거래량 5%↑)", 15, _at_least(flow_share, 0.05)),
            JudgeCond("투자자 여론", 10, None),
        )),
        JudgeSpec(4, "재무 분석가", "기초 분석", "실적·밸류에이션", (
            JudgeCond("PER 15 이하", 20, c["C49"], "적자" if is_loss else per_detail),
            JudgeCond("ROE 10% 이상", 20, _at_least(f.roe, 10), _fixed_detail(f.roe, 1, "%")),
            JudgeCond("PBR 1.5 이하", 15, _positive_at_most(f.pbr, 1.5)),
            JudgeCond(
                "흑자(EPS 양수)", 15, None if f.eps is None else f.eps > 0,
                None if f.eps is None else f"EPS {round_locale(f.eps)}원",
            ),
            JudgeCond(
                "매출·영업이익 증가", 20,
                None if f.revenueGrowth is None or f.opGrowth is None
                else f.revenueGrowth > 0 and f.opGrowth > 0,
            ),
            JudgeCond("부채비율 100% 이하", 10, low_debt),
        )),
        bull,
        bear,
        JudgeSpec(7, "리서치 매니저", "찬반 토론", "핵심 정리·진입 계획", (
            JudgeCond(
                "상승-하락 점수차 20 이상", 40,
                None if bull_score is None or bear_score is None else bull_score - bear_score >= 20,
            ),
            JudgeCond("타점 점수 60 이상", 30, score60),
            JudgeCond("손익비 1.5 이상", 30, rr_15),
        ), cap_neutral=capped),
        # ── 거장 12명 ──
        JudgeSpec(8, "마틴 럭", "단기~스윙", "EMA 첫 눌림, 짧은 손절 (일봉 근사)", (
            JudgeCond("EMA9>21>50 상승", 20, ema_stack),
            JudgeCond("EMA 눌림 지지", 25, pullback_ema),
            JudgeCond("손절폭 3% 이하", 15, stop_width is not None and stop_width <= 0.03),
            JudgeCond("ADR20 3% 이상", 10, _at_least(adr20, 3)),
            JudgeCond("지수 대비 강세", 10, c["C44"]),
            JudgeCond("거래대금 100억 이상", 10, _at_least(tv20, 10_000_000_000)),
            JudgeCond("앵커드 VWAP·분봉 트리거", 10, None),
        )),
        JudgeSpec(9, "고베르단 가잘라", "단기~스윙", "수요 후 저거래량 눌림 9EMA 반등 (일봉 근사)", (
            JudgeCond("수요 급등", 20, _demand_surge(ctx)),
            JudgeCond("저거래량 눌림", 25, _dry_pullback(ctx)),
            JudgeCond("9EMA 터치·반등", 25, ema9_touch),
            JudgeCond("지수 대비 강세", 10, c["C44"]),
            JudgeCond("거래대금 100억 이상", 10, _at_least(tv20, 10_000_000_000)),
            JudgeCond("5분봉 9EMA 이중 반등", 10, None),
        )),
        JudgeSpec(10, "제이 로", "단기~스윙", "J Law 다중 근거 눌림", (
            JudgeCond("모멘텀 급등", 15, momentum20),
            JudgeCond("저거래량 눌림", 20, _dry_pullback(ctx)),
            JudgeCond("전고점·20일선 겹침 지지", 25, confluence),
            JudgeCond("지수 대비 강세", 10, c["C44"]),
            JudgeCond("손절폭 5% 이하·손익비 2.0 이상", 15,
                      stop_width is not None and stop_width <= 0.05 and rr is not None and rr >= 2.0),
            JudgeCond("촉매 확인", 10, extra.goodNews),
            JudgeCond("테마·업종 동반 강세", 5, None),
        )),
        JudgeSpec(11, "마크 미너비니", "단기~스윙", "추세 템플릿·변동성 축소", (
            JudgeCond("150·200일선 위", 15, close > ma150 and close > ma200 if long_ma else None),
            JudgeCond("200일선 상승", 15, c["C09"]),
            JudgeCond("MA150 > MA200", 10, ma150 > ma200 if long_ma else None),
            JudgeCond("MA50 > MA150·MA200", 10, None if ma50 is None or ma150 is None or ma200 is None else ma50 > ma150 and ma50 > ma200),
            JudgeCond("50일선 위", 10, None if ma50 is None else close > ma50),
            JudgeCond("52주 저점 대비 +30%", 10, c["C23"]),
            JudgeCond("52주 고가의 75% 이상", 10, None if high250 is None else close >= high250 * 0.75),
            JudgeCond("VCP 근사(변동성 축소)", 10, c["C17"]),
            JudgeCond("지수 대비 강세", 5, c["C44"]),
            JudgeCond("RS 순위 70 이상", 5, None),
            JudgeCond("실적 가속(Code 33)", 0, None),
        )),
        JudgeSpec(12, "제시 리버모어", "중기~스윙", "시장 방향·전환점 돌파·피라미딩", (
            JudgeCond("시장 방향(지수 MA60 위·상승)", 20,
                      None if index_above_ma60 is None or index_rising is None else index_above_ma60 and index_rising),
            JudgeCond("전환점 돌파(60일·52주 고가)", 25, tri_any(c["C20"], c["C22"])),
            JudgeCond("거래량 동반", 15, c["C29"]),
            JudgeCond("지수 대비 강세", 15, c["C44"]),
            JudgeCond("돌파 후 지지 확인", 15, _breakout_held(ctx)),
            JudgeCond("주도 업종 동반 강세", 10, None),
        )),
        JudgeSpec(13, "니콜라스 다바스", "중기~스윙", "박스 상단 돌파(3일 확인)", (
            JudgeCond("박스 상단 돌파", 25, darvas_break),
            JudgeCond("박스 형성·폭 20% 이하", 20, darvas_formed),
            JudgeCond("거래량 동반", 20, c["C29"]),
            JudgeCond("52주 고가 근접", 15, c["C21"]),
            JudgeCond("저점 상승", 10, c["C27"]),
            JudgeCond("실적·업종 강세", 10, None),
        )),
        JudgeSpec(14, "윌리엄 오닐", "중기~스윙", "CAN SLIM", (
            JudgeCond(
                "C: 분기 EPS 전년比 25%↑", 20, _at_least(f.quarterEpsGrowth, 25),
                _fixed_detail(f.quarterEpsGrowth, 0, "%"),
            ),
            JudgeCond(
                "A: 연간 EPS 증가", 15, None if f.epsGrowth is None else f.epsGrowth > 0,
                _fixed_detail(f.epsGrowth, 0, "%"),
            ),
            JudgeCond("N: 52주 고가 근접", 15, c["C21"]),
            JudgeCond("S: 거래량 동반", 15, c["C29"]),
            JudgeCond("L: 지수 대비 강세", 15, c["C44"]),
            JudgeCond("I: 기관 순매수", 10, c["C46"]),
            JudgeCond("M: 지수 MA60 위", 10, index_above_ma60),
        )),
        JudgeSpec(15, "스탠리 드러켄밀러", "중기~스윙", "유동성·18~24개월 선행", (
            JudgeCond("지수 MA60 위", 10, index_above_ma60),
            JudgeCond("지수 대비 강세", 15, c["C44"]),
            JudgeCond("동반 매수", 10, c["C47"]),
            JudgeCond("60일선 위·상승", 15, tri_any(c["C05"], c["C08"])),
            JudgeCond("금리·유동성 방향", 30, None),
            JudgeCond("이익 전망 상향", 20, None),
        )),
        JudgeSpec(16, "피터 린치", "장기 투자", "성장 대비 합리적 가격", (
            JudgeCond("PEG 1.0 이하", 30, _at_most(peg, 1)),
            JudgeCond("EPS 꾸준한 증가(3년)", 20, f.epsSteadyGrowth),
            JudgeCond("낮은 부채비율", 10, low_debt),
            JudgeCond("기업 유형·사업 이해", 10, None),
            JudgeCond("PER 20 이하(앱 기준)", 15, per_le(20), "적자" if is_loss else per_detail),
            JudgeCond("ROE 12% 이상", 10, _at_least(f.roe, 12)),
            JudgeCond("PBR 3 이하(앱 기준)", 5, _positive_at_most(f.pbr, 3)),
        )),
        JudgeSpec(17, "벤저민 그레이엄", "장기 투자", "안전마진", (
            JudgeCond("PER 15 이하", 20, c["C49"]),
            JudgeCond("PBR 1.5 이하 또는 PER×PBR 22.5 이하", 20,
                      tri_any(_positive_at_most(f.pbr, 1.5), per_pbr)),
            JudgeCond("유동·당좌비율 200% 이상", 20, _at_least(f.quickRatio, 200)),
            JudgeCond("연속 흑자", 15, f.consecutiveProfit),
            JudgeCond("연속 배당", 10, _at_least(f.dividendYears, 3)),
            JudgeCond("장기 EPS 성장·규모", 15, None),
        )),
        JudgeSpec(18, "찰리 멍거", "장기 투자", "좋은 기업을 적정 가격에", (
            JudgeCond("ROE 15% 이상", 20, _at_least(f.roe, 15)),
            JudgeCond("꾸준한 ROE(3년 10%↑)", 10, f.consistentRoe),
            JudgeCond("PER 25 이하(앱 기준)", 15, per_le(25)),
            JudgeCond("낮은 부채비율", 10, low_debt),
            JudgeCond("연환산 변동성 40% 이하", 10, _at_most(_volatility(ctx.closes), 40)),
            JudgeCond("장기 정배열", 10, c["C03"]),
            JudgeCond("경쟁 우위(해자)", 10, None),
            JudgeCond("장기 ROIC", 10, None),
            JudgeCond("경영진 평가", 5, None),
        )),
        JudgeSpec(19, "워런 버핏", "장기 투자", "우량 기업 장기 보유", (
            JudgeCond("꾸준한 ROE(3년 10%↑)", 20, f.consistentRoe),
            JudgeCond("잉여현금흐름", 20, None),
            JudgeCond("해자·사업 이해", 20, None),
            JudgeCond("낮은 부채비율", 15, low_debt),
            JudgeCond("PER 20 이하(앱 기준)", 15, per_le(20)),
            JudgeCond("ROE 15% 이상", 10, _at_least(f.roe, 15)),
        )),
        # ── 실전 매매·리스크 ──
        JudgeSpec(20, "공격형", "실전 매매·리스크", "돌파 추격, 계획 물량 50% 진입", (
            JudgeCond("20일 고가 돌파", 30, c["C19"]),
            JudgeCond("거래량 동반", 25, c["C29"]),
            JudgeCond("상승 추세 강도", 15, c["C41"]),
            JudgeCond("지수 대비 강세", 15, c["C44"]),
            JudgeCond("과열 아님", 15, stage != 5),
        ), cap_neutral=capped),
        JudgeSpec(21, "중립형", "실전 매매·리스크", "절반 선진입, 나머지는 돌파 후", (
            JudgeCond("5·20일선 수렴", 25, c["C11"]),
            JudgeCond("OBV 상승", 20, c["C31"]),
            JudgeCond("외인 또는 기관 순매수", 20, foreign_or_organ),
            JudgeCond("손익비 1.5 이상", 20, rr_15),
            JudgeCond("20일선 위", 15, c["C04"]),
        ), cap_neutral=capped),
        JudgeSpec(22, "보수형", "실전 매매·리스크", "확인 후 소액, 계획 물량 25% 진입", (
            JudgeCond("장기 정배열", 25, c["C03"]),
            JudgeCond("돌파 후 지지 확인", 25, _breakout_held(ctx)),
            JudgeCond("동반 매수", 20, c["C47"]),
            JudgeCond("손익비 2.0 이상", 15, rr_20),
            JudgeCond("거래대금 충족", 15, c["C34"]),
        ), cap_neutral=capped),
        JudgeSpec(23, "트레이더", "실전 매매·리스크", "3회 분할 매매 계획", (
            JudgeCond("시그널 3·4단계", 25, stage in (3, 4)),
            JudgeCond("손익비 2.0 이상", 25, rr_20),
            JudgeCond("손절폭 6% 이하", 20, stop_width is not None and stop_width <= 0.06),
            JudgeCond("거래대금 충족", 15, c["C34"]),
            JudgeCond("타점 점수 60 이상", 15, score60),
        ), cap_neutral=capped),
        JudgeSpec(24, "내 계좌 비중 점검", "비중 점검", "시드 대비 비중·손절 손실", (
            JudgeCond("종목 비중 20% 이하", 50, _at_most(weight_pct, 20)),
            JudgeCond("손절 시 손실 시드의 1% 이하", 50, _at_most(risk_pct, 1)),
        )),
    ]


def _account_judge(judge: Judge, comp: Computed) -> Judge:
    """24번은 매수·매도가 아니라 비중 상태(적정·주의·과다)로 답한다."""
    weight, risk = _account_weights(comp)
    if weight is None:
        return replace(judge, reason="더보기 탭에서 시드와 보유 수량을 입력하면 비중을 계산한다.")
    label = "적정" if weight <= 20 else "주의" if weight <= 30 else "과다"
    risk_text = "" if risk is None else f", 손절 시 손실 시드의 {to_fixed(risk, 2)}%"
    return replace(
        judge,
        verdict=label,
        confidence=None,
        reason=f"현재 비중 {to_fixed(weight, 1)}%({label}){risk_text}. "
        "비중 기준은 20% 이하 적정, 30% 초과 과다로 본다.",
    )


def build_judges(comp: Computed) -> list[Judge]:
    """판정단 24명의 판정. 번호 1~24 순서."""
    judges = [evaluate(spec) for spec in judge_specs(comp)]
    judges[-1] = _account_judge(judges[-1], comp)
    return judges


def aggregate_votes(judges: Iterable[Judge]) -> VoteSummary:
    """거장 12명(8~19번)만 집계한다. 과반이 있어야 대표 의견이 된다."""
    verdicts = [j.verdict for j in judges if j.no in MASTER_NOS]
    buy, neutral, sell = (verdicts.count(v) for v in (BUY, NEUTRAL, SELL))
    decided = buy + neutral + sell
    top = max(buy, neutral, sell)
    if decided == 0:
        representative = HOLD
    elif top > decided / 2:
        representative = BUY if top == buy else NEUTRAL if top == neutral else SELL
    else:
        representative = "의견 갈림"
    return VoteSummary(buy, neutral, sell, len(verdicts) - decided, representative)
