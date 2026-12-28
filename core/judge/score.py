"""타점 점수·체크리스트, 보조지표 6종 해석, 공통 제외 규칙, 패턴 분류."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from .context import JudgeContext
from .indicators import avg, js_round
from .jsfmt import fmt_pct, to_fixed
from .plan import SUB_DOWNTREND, Plan, Signal
from .types import Tri


@dataclass(frozen=True, slots=True)
class ChecklistItem:
    label: str
    ok: Tri


@dataclass(frozen=True, slots=True)
class Score:
    """value 는 확인된 배점(available) 대비 획득률. available 이 70 미만이면 판정 보류(None)."""

    value: int | None
    verdict: str
    capped: bool
    capReasons: list[str]
    available: int
    checklist: list[ChecklistItem]


@dataclass(frozen=True, slots=True)
class IndicatorView:
    """stance: 1 긍정 / 0 중립 / -1 부정 / None 확인 불가."""

    name: str
    value: str
    stance: int | None
    label: str


def _score_parts(ctx: JudgeContext, cond: Mapping[str, Tri], plan: Plan | None) -> list[tuple[int, int, bool]]:
    """(획득, 배점, 확인 여부) 목록. 배점 합은 100."""

    def of(key: str, points: int) -> tuple[int, int, bool]:
        return (points if cond[key] else 0, points, cond[key] is not None)

    gap = None if ctx.gap20 is None else abs(ctx.gap20)
    if gap is None or gap >= 0.10:
        gap_points = 0
    else:
        gap_points = 8 if gap <= 0.03 else 5 if gap <= 0.05 else 2

    rsi = ctx.at(ctx.series.rsi)
    if rsi is None:
        rsi_points = 0
    elif 45 <= rsi <= 65:
        rsi_points = 5
    else:
        rsi_points = 2 if 35 <= rsi < 45 or 65 < rsi < 70 else 0

    if plan is None:
        rr_points = 0
    else:
        rr_points = 10 if plan.rr >= 2 else 6 if plan.rr >= 1.5 else 2 if plan.rr >= 1 else 0
        rr_points = min(6 if plan.estimatedTarget else 10, rr_points)

    breakout_points = (10 if cond["C29"] else 5) if cond["C19"] else 0
    hist = ctx.series.macdHist
    return [
        of("C04", 5), of("C05", 5), of("C02", 5), of("C07", 5),
        of("C11", 10),
        (gap_points, 8, gap is not None),
        of("C24", 7),
        (breakout_points, 10, cond["C19"] is not None and cond["C29"] is not None),
        of("C31", 5), of("C33", 5),
        of("C45", 5), of("C46", 5), of("C48", 5),
        (rsi_points, 5, rsi is not None),
        (5 if hist and hist[-1] > 0 else 0, 5, ctx.n >= 35),
        (rr_points, 10, True),
    ]


def _checklist(ctx: JudgeContext, cond: Mapping[str, Tri]) -> list[ChecklistItem]:
    big = ctx.big_candle
    big_text = "" if big is None else f" — {ctx.bars[big.idx].date} {to_fixed(big.pct * 100, 1)}%"
    gap_text = f" — 이격 {fmt_pct(ctx.ma5 / ctx.ma20 - 1)}" if ctx.ma5 and ctx.ma20 else ""
    c19, c29 = cond["C19"], cond["C29"]
    return [
        ChecklistItem(f"기준 장대양봉 (+10%↑·최근 18거래일){big_text}", cond["C24"]),
        ChecklistItem(f"5·20일선 수렴 (±1.5% 이내){gap_text}", cond["C11"]),
        ChecklistItem("거래량 동반 20일 고가 돌파", None if c19 is None or c29 is None else c19 and c29),
    ]


def build_score(ctx: JudgeContext, cond: Mapping[str, Tri], signal: Signal, plan: Plan | None) -> Score:
    known = [(points, limit) for points, limit, ok in _score_parts(ctx, cond, plan) if ok]
    earned, available = sum(p for p, _ in known), sum(m for _, m in known)
    value = js_round((earned / available) * 100) if available >= 70 else None
    if value is None:
        verdict = "판정 보류"
    elif value >= 75:
        verdict = "매수"
    elif value >= 60:
        verdict = "분할매수"
    elif value >= 40:
        verdict = "관망"
    else:
        verdict = "비중축소" if value >= 25 else "매도"

    cap_reasons: list[str] = []
    if signal.stage == 5:
        cap_reasons.append("시그널 5단계(과열)")
    if ctx.pct_change is not None and ctx.pct_change >= 0.08:
        cap_reasons.append("당일 +8% 이상 급등")
    if signal.sub == SUB_DOWNTREND:
        cap_reasons.append("1-A 하락 상태")
    if plan is None:
        cap_reasons.append("진입 자리 없음")
    elif plan.rr < 1:
        cap_reasons.append("손익비 1.0 미만")
    capped = bool(cap_reasons) and verdict in ("매수", "분할매수")
    return Score(
        value=value,
        verdict="관망" if capped else verdict,
        capped=capped,
        capReasons=cap_reasons,
        available=available,
        checklist=_checklist(ctx, cond),
    )


def _rsi_view(ctx: JudgeContext) -> tuple[str, int | None, str]:
    rsi, prev = ctx.at(ctx.series.rsi), ctx.at(ctx.series.rsi, 1)
    if rsi is None:
        return "확인 불가", None, "이력 부족"
    text = to_fixed(rsi, 1)
    if prev is not None and prev < 30 <= rsi:
        return text, 1, "과매도 탈출"
    if rsi >= 70:
        return text, -1, "과열"
    if rsi >= 50:
        return text, 1, "강세"
    if rsi >= 40:
        return text, 0, "중립"
    if rsi >= 30:
        return text, -1, "약세"
    return text, 0, "과매도, 반등 확인 전"


def _macd_view(ctx: JudgeContext) -> tuple[str, int | None, str]:
    if ctx.n < 35:
        return "확인 불가", None, "이력 부족"
    hist, macd = ctx.series.macdHist[-1], ctx.series.macd[-1]
    text = to_fixed(hist, 0)
    if hist > 0 and macd > 0:
        return text, 1, "상승 추세"
    if hist > 0 and any(h <= 0 for h in ctx.series.macdHist[-4:-1]):
        return text, 1, "전환 초기"
    if hist > 0:
        return text, 0, "반등 중"
    if macd < 0:
        return text, -1, "하락 추세"
    return text, 0, "상승 둔화"


def _bollinger_view(ctx: JudgeContext) -> tuple[str, int | None, str]:
    pct_b = ctx.at(ctx.series.pctB)
    if pct_b is None:
        return "확인 불가", None, "이력 부족"
    text = to_fixed(pct_b, 2)
    if pct_b > 1:
        return text, -1, "상단 이탈, 추격 주의"
    if pct_b >= 0.5:
        return text, 1, "상단 구간"
    if pct_b >= 0:
        return text, 0, "하단 구간"
    return text, -1, "하단 이탈"


def _stochastic_view(ctx: JudgeContext) -> tuple[str, int | None, str]:
    s = ctx.series
    k, d, kp, dp = ctx.at(s.stochK), ctx.at(s.stochD), ctx.at(s.stochK, 1), ctx.at(s.stochD, 1)
    if k is None or d is None:
        return "확인 불가", None, "이력 부족"
    text = f"%K {to_fixed(k, 0)}"
    if kp is not None and dp is not None and kp <= 20 and kp <= dp and k > d:
        return text, 1, "과매도 반등"
    if k >= 80:
        return (text, -1, "과열 둔화") if k < d else (text, 0, "과열 구간")
    if k <= 20:
        return text, 0, "과매도 구간"
    return (text, 1, "상승 중") if k > d else (text, -1, "하락 중")


def _adx_view(ctx: JudgeContext) -> tuple[str, int | None, str]:
    s = ctx.series
    adx, plus, minus = ctx.at(s.adx), ctx.at(s.plusDI), ctx.at(s.minusDI)
    if adx is None or plus is None or minus is None:
        return "확인 불가", None, "이력 부족"
    text = to_fixed(adx, 0)
    if adx < 20:
        return text, 0, "추세 없음"
    prefix = "강한 " if adx >= 40 else ""
    return (text, 1, f"{prefix}상승 추세") if plus > minus else (text, -1, f"{prefix}하락 추세")


def _mfi_view(ctx: JudgeContext) -> tuple[str, int | None, str]:
    mfi, prev = ctx.at(ctx.series.mfi), ctx.at(ctx.series.mfi, 1)
    if mfi is None:
        return "확인 불가", None, "이력 부족"
    text = to_fixed(mfi, 0)
    if prev is not None and prev < 20 <= mfi:
        return text, 1, "자금 유입 전환"
    if mfi >= 80:
        return text, -1, "자금 과열"
    return (text, 1, "자금 유입") if mfi >= 50 else (text, 0, "중립")


def build_indicator_views(ctx: JudgeContext) -> list[IndicatorView]:
    return [
        IndicatorView("RSI14", *_rsi_view(ctx)),
        IndicatorView("MACD", *_macd_view(ctx)),
        IndicatorView("볼린저 %B", *_bollinger_view(ctx)),
        IndicatorView("스토캐스틱", *_stochastic_view(ctx)),
        IndicatorView("ADX/DMI", *_adx_view(ctx)),
        IndicatorView("MFI14", *_mfi_view(ctx)),
    ]


def build_exclusions(ctx: JudgeContext, cond: Mapping[str, Tri]) -> tuple[list[str], list[str]]:
    """(제외 사유, 확인하지 못한 제외 항목)."""
    extra, rsi = ctx.extra, ctx.at(ctx.series.rsi)
    out: list[str] = []
    if ctx.pct_change is not None and ctx.pct_change >= 0.08:
        out.append("당일 +8%↑ 급등주")
    if ctx.gap20 is not None and ctx.gap20 >= 0.10:
        out.append("20일선 이격 +10%↑")
    if rsi is not None and rsi >= 70:
        out.append("RSI 70↑ 과열주")
    if ctx.close < 1000:
        out.append("동전주(1,000원 미만)")
    if cond["C34"] is False:
        out.append("거래대금 부족(20일 평균 50억 미만)")
    if extra.badDisclosure:
        out.append(f"악재 공시: {extra.badDisclosure[0]}")
    if extra.isSpac:
        out.append("스팩(SPAC)")
    if extra.isPreferred:
        out.append("우선주")
    unknown = ["관리종목·투자주의환기 지정 여부 미확인"]
    if extra.badDisclosure is None:
        unknown.insert(0, "공시 조회 실패로 악재 공시 미확인")
    return out, unknown


def classify(signal: Signal, exclusions: list[str]) -> str:
    # 5단계는 매매 대상에서 빠진다
    return "스윙·눌림목" if not exclusions and 2 <= signal.stage <= 4 else "관망·현금 보유"


def trend_slope_pct(closes: list[float]) -> float | None:
    """최근 60일 종가 회귀 기울기(평균가 대비 일 %)."""
    win = closes[-60:]
    if len(win) < 20:
        return None
    mx, my = (len(win) - 1) / 2, avg(win)
    num = den = 0.0
    for x, y in enumerate(win):
        num += (x - mx) * (y - my)
        den += (x - mx) * (x - mx)
    return (num / den / my) * 100


def classify_pattern(cond: Mapping[str, Tri], signal: Signal) -> str:
    if cond["C16"] and cond["C11"]:
        return "박스권 수렴"
    if cond["C19"] and cond["C29"]:
        return "거래량 동반 돌파"
    if cond["C02"] and cond["C14"]:
        return "정배열 눌림"
    if cond["C15"]:
        return "볼린저 스퀴즈"
    if signal.sub == SUB_DOWNTREND:
        return "하락 추세"
    return "상승 추세" if cond["C02"] else "방향 탐색"
