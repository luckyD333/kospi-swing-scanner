"""시그널 5단계와 매매 계획(진입·손절·목표).

조건값(Tri)을 참/거짓으로 바로 쓰는 곳은 원본처럼 확인 불가(None)를 미충족으로 본다.

원본 engine.ts 와 일부러 다르게 한 부분 (대조 테스트에서도 따로 확인한다):
  - 목표가: 진입가 +3% 미만의 가까운 저항도 건너뛰지 않는다
  - 추정 목표: 손익비가 2 근처로 고정되므로 "우수" 대신 추정 라벨을 쓴다
  - 매매 허용 여부(tradeAllowed)와 차단 사유(blockReasons)를 계획 생성과 분리한다
  - 매집·수렴 단계의 행동 문구를 계획·분할표와 맞춘다
"""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .context import JudgeContext
from .indicators import avg, js_round
from .jsfmt import fmt_pct, to_fixed
from .types import Levels, Tri

SUB_DOWNTREND = "1-A 하락"
SUB_UPTREND = "1-B 추세 진행"
SUB_NEUTRAL = "1-C 방향 없음"

# 수렴 단계의 선진입 문구와 분할표가 같은 비율을 쓴다
FIRST_SPLIT_PCT = 40
RR_LABEL_ESTIMATED = "추정 목표(저항 없음, 2R 가정)"
BLOCK_LOW_RR = "손익비 1 미만"
BLOCK_ACCUMULATION = "매집 단계: 수렴 또는 돌파로 바뀌기 전까지 계획은 참고용"


@dataclass(frozen=True, slots=True)
class Signal:
    """stage 1 대기 / 2 매집 / 3 수렴 / 4 돌파 / 5 과열. sub 는 1단계에서만 채운다."""

    stage: int
    name: str
    sub: str
    action: str
    reasons: list[str]


@dataclass(frozen=True, slots=True)
class PlanSplit:
    label: str
    detail: str


@dataclass(frozen=True, slots=True)
class Plan:
    """가격은 모두 호가 단위로 내림한 값. estimatedTarget 은 저항이 없어 R 배수로 추정한 목표.

    계획이 있어도 매매가 허용된 것은 아니다. tradeAllowed 가 False 면 참고용이고 이유는 blockReasons 에 있다.
    """

    type: str
    entryLow: int
    entryHigh: int
    entry: int
    stop: int
    target1: int
    target2: int
    rr: float
    rrLabel: str
    estimatedTarget: bool
    note: str
    maxQty: int | None
    splits: list[PlanSplit]
    tradeAllowed: bool
    blockReasons: list[str]


def tick_size(price: float) -> int:
    for limit, tick in ((2000, 1), (5000, 5), (20000, 10), (50000, 50), (200000, 100), (500000, 500)):
        if price < limit:
            return tick
    return 1000


def floor_tick(price: float) -> int:
    tick = tick_size(price)
    return math.floor(price / tick) * tick


def _recent_volume_breakout(ctx: JudgeContext) -> bool:
    """최근 3봉 안에 거래량을 실은 20일 고가 돌파가 있고 지금도 돌파선 위인지.

    C29 를 재사용하지 않는다. C29 는 평균 거래량이 0 이면 확인 불가지만,
    원본의 과거 시점 판정은 `거래량 >= 평균 * 1.5` 를 직접 비교해 평균 0 에서도 참이 된다.
    """
    if ctx.breakout is None or ctx.close < ctx.breakout.line:
        return False
    bars = ctx.bars
    for i in range(ctx.n - 1, max(ctx.n - 4, 19), -1):
        prior = bars[i - 20 : i]
        if bars[i].c > max(b.h for b in prior) and bars[i].v >= avg([b.v for b in prior]) * 1.5:
            return True
    return False


def _signal_reasons(ctx: JudgeContext) -> list[str]:
    rsi, pct_b = ctx.at(ctx.series.rsi), ctx.at(ctx.series.pctB)
    ma_gap = ctx.ma5 / ctx.ma20 - 1 if ctx.ma5 and ctx.ma20 else None
    volume = "확인 불가" if ctx.vol_ratio is None else f"20일 평균의 {to_fixed(ctx.vol_ratio, 2)}배"
    reasons = [
        f"RSI14 {'확인 불가' if rsi is None else to_fixed(rsi, 1)}",
        f"20일선 이격 {fmt_pct(ctx.gap20)}",
        f"%B {'확인 불가' if pct_b is None else to_fixed(pct_b, 2)}",
        f"MA5/MA20 이격 {fmt_pct(ma_gap)}",
        f"거래량 {volume}",
    ]
    if ctx.ma60 is None:
        reasons.append("이력 부족으로 MA60 판정 불가")
    return reasons


def _classify_stage(ctx: JudgeContext, cond: Mapping[str, Tri]) -> tuple[int, str, str, str]:
    """(단계, 이름, 세부, 행동). 위에서부터 먼저 맞는 단계를 쓴다."""
    close, gap20, ma60 = ctx.close, ctx.gap20, ctx.ma60
    rsi, ma60_prev = ctx.at(ctx.series.rsi), ctx.ma_at(60, 10)
    ret5 = close / ctx.closes[-6] - 1 if ctx.n >= 6 else None
    if (
        (rsi is not None and rsi >= 70)
        or (gap20 is not None and gap20 >= 0.10)
        or (ret5 is not None and ret5 >= 0.20)
    ):
        return 5, "과열", "", "신규 매수 금지. 보유자는 절반 익절, 나머지는 종가가 MA5를 이탈하면 정리"
    if _recent_volume_breakout(ctx):
        return (
            4, "돌파", "",
            "돌파선 부근에서 1차 진입. 돌파선 +5% 초과 시 추격 금지, 종가가 돌파선 아래면 신호 무효",
        )
    if cond["C11"] and (cond["C15"] or cond["C16"]) and ma60 is not None and close >= ma60 * 0.97:
        return (
            3, "수렴", "",
            f"1차 매수 물량(계획의 {FIRST_SPLIT_PCT}%)까지 선진입 가능. 20일 고가 돌파 알림 설정",
        )
    if (
        gap20 is not None
        and -0.05 <= gap20 <= 0.05
        and cond["C31"]
        and (cond["C33"] or cond["C45"] or cond["C46"])
    ):
        return 2, "매집", "", "관심종목 등록. 매매 계획은 참고용이며 수렴 또는 돌파 단계로 바뀐 뒤 진입"
    if ma60 is not None and ma60_prev is not None and close < ma60 < ma60_prev:
        return 1, "대기", SUB_DOWNTREND, "매수 금지. MA60 회복 여부만 확인"
    if cond["C02"]:
        return 1, "대기", SUB_UPTREND, "추격하지 않고 20일선 눌림 대기"
    return 1, "대기", SUB_NEUTRAL, "관망"


def build_signal(ctx: JudgeContext, cond: Mapping[str, Tri]) -> Signal:
    stage, name, sub, action = _classify_stage(ctx, cond)
    return Signal(stage, name, sub, action, _signal_reasons(ctx))


def _entry_zone(ctx: JudgeContext, signal: Signal) -> tuple[str, float, float, float, str] | str:
    """(유형, 구간 하단, 구간 상단, 진입가, 비고). 진입 자리가 없으면 사유를 반환한다."""
    close, ma20 = ctx.close, ctx.ma20
    if signal.stage == 4 and ctx.breakout is not None:
        line = ctx.breakout.line
        note = ""
        if close > line * 1.05:
            note = "돌파선 +5% 초과, 되돌림 대기"
        elif close > line * 1.02:
            note = "진입 구간 상단 초과, 물량 축소"
        return "돌파형", line, line * 1.02, close if close <= line * 1.05 else line * 1.01, note
    if signal.stage == 5:
        return "과열 단계로 신규 진입 금지"
    if signal.stage == 4:
        return "돌파선 확인 불가"
    if signal.stage == 1 and signal.sub != SUB_UPTREND:
        return "하락 추세로 진입 대기" if signal.sub == SUB_DOWNTREND else "추세 방향이 없어 진입 대기"
    if not ma20:
        return "20일 이동평균선 확인 불가"
    low, high = ma20 * 0.99, ma20 * 1.02
    if signal.stage == 3:
        return "수렴형", low, high, min(close, high), ""
    if signal.stage == 2 or signal.sub == SUB_UPTREND:
        if close < low:
            return "종가가 눌림 진입 하단(20일선의 99%) 미만"
        return "눌림형", low, high, close if close <= high else ma20 * 1.01, ""
    return "진입 조건 미충족"


def _rr_label(rr: float, estimated: bool) -> str:
    """반올림 전 손익비로 정한다. 추정 목표의 손익비는 가정값이라 우수·가능을 매기지 않는다."""
    if rr < 1:
        return "진입 금지"
    if estimated:
        return RR_LABEL_ESTIMATED
    if rr >= 2:
        return "우수"
    return "가능" if rr >= 1.5 else "부족, 물량 축소 또는 대기"


def _block_reasons(signal: Signal, rr: float, exclusions: Sequence[str]) -> list[str]:
    """계획은 만들되 매매를 막는 사유. 비어 있으면 매매 허용."""
    reasons = [f"제외 조건: {item}" for item in exclusions]
    if rr < 1:
        reasons.append(BLOCK_LOW_RR)
    if signal.stage == 2:
        reasons.append(BLOCK_ACCUMULATION)
    return reasons


def build_plan(
    ctx: JudgeContext, signal: Signal, levels: Levels, exclusions: Sequence[str] = (),
) -> Plan | None:
    return build_plan_with_reason(ctx, signal, levels, exclusions)[0]


def build_plan_with_reason(
    ctx: JudgeContext, signal: Signal, levels: Levels, exclusions: Sequence[str] = (),
) -> tuple[Plan | None, str | None]:
    """(계획, 계획이 없는 사유). exclusions 는 계획 생성이 아니라 매매 허용만 막는다."""
    zone = _entry_zone(ctx, signal)
    if isinstance(zone, str):
        return None, zone
    kind, low, high, raw_entry, note = zone

    # 손절: 구조적 손절과 2ATR 중 높은 쪽을 쓰되 진입가 -8% ~ -3% 안으로 제한
    if kind == "돌파형":
        structural = low * 0.97
    else:
        ll5 = ctx.ll(5)
        structural = (raw_entry * 0.95 if ll5 is None else ll5) * 0.99
    atr = ctx.at(ctx.series.atr)
    raw_stop = max(structural, structural if atr is None else raw_entry - 2 * atr)
    raw_stop = min(max(raw_stop, raw_entry * 0.92), raw_entry * 0.97)
    entry, stop = floor_tick(raw_entry), floor_tick(raw_stop)
    risk = entry - stop
    if risk <= 0:
        return None, "호가 단위 조정 후 진입가와 손절가 차이가 0 이하"

    # 목표: 진입가 위의 가장 가까운 저항. 가까우면 손익비가 낮게 나오는 것이 맞다.
    # 호가로 내렸을 때 진입가 이하인 저항은 이미 닿은 것으로 본다. 위쪽 저항이 없으면 위험(R)의 배수로 추정
    highs = [ctx.hh(days) for days in (20, 60, 120, 250)]
    candidates = sorted(
        x for x in [*highs, *(r.price for r in levels.resistances)] if x is not None and floor_tick(x) > entry
    )
    estimated = not candidates
    raw_t1 = entry + 2 * risk if estimated else candidates[0]
    raw_t2 = next((x for x in candidates if x >= raw_t1 * 1.03), max(entry + 3 * risk, raw_t1 + risk))
    target1, target2 = floor_tick(raw_t1), floor_tick(raw_t2)

    rr = (target1 - entry) / risk
    block_reasons = _block_reasons(signal, rr, exclusions)
    seed = ctx.extra.seed
    return Plan(
        type=kind,
        entryLow=floor_tick(low),
        entryHigh=floor_tick(high),
        entry=entry,
        stop=stop,
        target1=target1,
        target2=target2,
        rr=js_round(rr * 100) / 100,
        rrLabel=_rr_label(rr, estimated),
        estimatedTarget=estimated,
        note=note,
        # 손실 한도 시드 1%, 종목 비중 시드 20% 중 작은 쪽
        maxQty=math.floor(min((seed * 0.01) / risk, (seed * 0.20) / entry)) if seed else None,
        splits=[
            PlanSplit(f"1차 매수 {FIRST_SPLIT_PCT}%",f"진입가 {entry:,}원 도달 시"),
            PlanSplit("2차 매수 30%", "MA20 부근 눌림에서 양봉 마감, 종가 > 손절가"),
            PlanSplit("3차 매수 30%", "20일 고가 돌파 + 거래량 동반 시"),
            PlanSplit("1차 매도 50%", f"1차 목표 {target1:,}원 도달, 잔량 손절을 평균 매수가로 상향"),
            PlanSplit("2차 매도 잔량", f"2차 목표 {target2:,}원 도달 또는 종가 MA20 이탈"),
            PlanSplit("시간 손절 전량", "10거래일 안에 진입가 대비 +3% 미도달 시"),
        ],
        tradeAllowed=not block_reasons,
        blockReasons=block_reasons,
    ), None
