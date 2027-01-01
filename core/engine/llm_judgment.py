"""LLM 필터·가격 판정의 형식과 가격 규칙 검증. LLM 은 호출하지 않는 순수 함수만 둔다.

필터 응답과 가격 응답(JSON 을 읽은 값)을 받아 통과 여부, 탈락 사유, 호가 보정 가격, 최종 판단을 돌려준다.
승인 계약의 필드와 이전 형식(필터 action, 가격 entry/stop/target)을 받아 같은 타입으로 바꾼다.
계약: docs/llm-judgments.md. 공통 경계값: tests/fixtures/llm_prices.json
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from .judge.plan import tick_size

Style = Literal["swing", "day"]

ACTIONS = ("enter_now", "limit_pullback", "skip")
# signal-web/src/lib/llm-judgments.ts 와 docs/ 의 목록도 같아야 한다 (tests/test_llm_judgment.py 가 확인)
EXCLUDE_CODES = (
    "overheated_chase", "market_headwind", "low_liquidity", "disclosure_risk",
    "rr_insufficient", "support_unclear", "other",
)
MIN_WIN_PROB = 50
STOP_CAP_PCT: dict[Style, int] = {"swing": 8, "day": 4}
# 하나라도 있으면 승인 계약의 가격 응답이다. 이전 형식에는 없는 이름이다.
_APPROVED_PRICE_KEYS = frozenset({"action", "entryPrice", "stopPrice", "targetPrice", "excludeCode", "reason"})


class JudgmentError(ValueError):
    """LLM 응답이 계약과 다르다. fields 는 잘못된 필드 이름."""

    def __init__(self, fields: list[str]) -> None:
        super().__init__(f"판정 필드 오류: {', '.join(fields)}")
        self.fields = tuple(fields)


@dataclass(frozen=True, slots=True)
class FilterJudgment:
    """action 과 excludeCode 는 이전 형식에만, reason 은 승인 계약에만 있다."""

    passed: bool
    win_prob: float
    action: str | None = None
    excludeCode: str | None = None
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class PriceJudgment:
    """LLM 이 낸 보정 전 가격. chaseLimit 을 생략하면 entry 와 같다. action 은 이전 형식이면 없다."""

    entry: float
    stop: float
    target: float
    chaseLimit: float
    win_prob: float
    action: str | None = None
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class SkipJudgment:
    """진입하지 않는다는 가격 판정. 가격은 보지 않는다."""

    win_prob: float
    excludeCode: str
    reason: str
    action: str = "skip"


@dataclass(frozen=True, slots=True)
class AdjustedPrices:
    """호가 단위로 보정한 가격(원)."""

    entry: int
    stop: int
    target: int
    chaseLimit: int


@dataclass(frozen=True, slots=True)
class ValidationResult:
    """prices 와 rr 은 탈락해도 계산할 수 있었으면 표시용으로 남긴다. 주문에는 passed 가 True 일 때만 쓴다.

    action, excludeCode, win_prob, reason 은 최종 표시 값이다. LLM 원문과 다를 수 있으므로 원문은 따로 보관한다.
    """

    passed: bool
    reasons: tuple[str, ...]
    prices: AdjustedPrices | None = None
    rr: float | None = None
    excludeCode: str | None = None
    action: str | None = None
    win_prob: float | None = None
    reason: str | None = None


def _number(value: Any) -> float | None:
    """유한한 JSON 숫자. 문자열과 bool 은 숫자로 바꾸지 않는다."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        return value if math.isfinite(value) else None
    except OverflowError:  # float 범위를 넘는 정수
        return None


def _win_prob(raw: Mapping[str, Any]) -> float | None:
    value = _number(raw.get("win_prob"))
    return value if value is not None and 0 <= value <= 100 else None


def _has_reason(raw: Mapping[str, Any]) -> bool:
    return isinstance(raw.get("reason"), str) and bool(raw["reason"].strip())


def _raise_if(invalid: dict[str, bool]) -> None:
    if fields := [name for name, wrong in invalid.items() if wrong]:
        raise JudgmentError(fields)


def parse_filter_judgment(raw: Any) -> FilterJudgment:
    """passed 가 있으면 승인 계약(passed·win_prob·reason), 없으면 이전 형식(action·win_prob·excludeCode)이다."""
    if not isinstance(raw, Mapping):
        raise JudgmentError(["response"])
    win_prob = _win_prob(raw)
    if "passed" in raw:
        passed = raw["passed"]
        _raise_if({
            "passed": not isinstance(passed, bool), "win_prob": win_prob is None, "reason": not _has_reason(raw),
        })
        return FilterJudgment(passed, win_prob, reason=raw["reason"])
    action, code = raw.get("action"), raw.get("excludeCode")
    _raise_if({
        "action": action not in ACTIONS,
        "win_prob": win_prob is None,
        "excludeCode": code not in EXCLUDE_CODES if action == "skip" else code is not None,
    })
    return FilterJudgment(action != "skip", win_prob, action, code)


def parse_price_judgment(raw: Any) -> PriceJudgment | SkipJudgment:
    """action 이 skip 이면 가격이 없거나 틀려도 SkipJudgment 다."""
    if not isinstance(raw, Mapping):
        raise JudgmentError(["response"])
    approved = not _APPROVED_PRICE_KEYS.isdisjoint(raw)
    action, win_prob = raw.get("action"), _win_prob(raw)
    if action == "skip":
        _raise_if({
            "win_prob": win_prob is None,
            "excludeCode": raw.get("excludeCode") not in EXCLUDE_CODES,
            "reason": not _has_reason(raw),
        })
        return SkipJudgment(win_prob, raw["excludeCode"], raw["reason"])

    suffix = "Price" if approved else ""
    entry, stop, target = (_number(raw.get(name + suffix)) for name in ("entry", "stop", "target"))
    chase_omitted = raw.get("chaseLimit") is None
    chase = entry if chase_omitted else _number(raw["chaseLimit"])
    _raise_if({
        "action": approved and action not in ACTIONS,
        f"entry{suffix}": entry is None,
        f"stop{suffix}": stop is None,
        f"target{suffix}": target is None,
        "chaseLimit": chase is None and not chase_omitted,
        "win_prob": win_prob is None,
        "excludeCode": raw.get("excludeCode") is not None,
        "reason": approved and not _has_reason(raw),
    })
    return PriceJudgment(entry, stop, target, chase, win_prob, action, raw.get("reason"))


def round_krx_tick(price: float, direction: Literal["down", "up"]) -> int:
    """KRX 호가 단위로 내림 또는 올림. 단위는 보정 전 가격이 속한 구간에서 정한다."""
    tick = tick_size(price)
    return int(price // tick * tick if direction == "down" else -(-price // tick) * tick)


def adjust_prices(price: PriceJudgment) -> AdjustedPrices:
    """진입·추격 한도·목표는 내리고 손절은 올린다."""
    return AdjustedPrices(
        entry=round_krx_tick(price.entry, "down"),
        stop=round_krx_tick(price.stop, "up"),
        target=round_krx_tick(price.target, "down"),
        chaseLimit=round_krx_tick(price.chaseLimit, "down"),
    )


def _price_rule_failures(priced: PriceJudgment, prices: AdjustedPrices, style: Style) -> list[str]:
    """추격 한도는 제출값으로, 나머지는 보정한 가격으로 검사한다. 경계값이 부동소수 오차로 갈리지 않게 정수로 비교한다."""
    failures = []
    ordered = 0 < prices.stop < prices.entry < prices.target
    if not ordered:
        failures.append("price_order_invalid")
    if priced.chaseLimit < priced.entry:  # 보정하면 같은 호가가 되어 위반이 가려진다
        failures.append("chase_limit_below_entry")
    if ordered:
        risk, reward = prices.entry - prices.stop, prices.target - prices.entry
        if risk * 100 > prices.entry * STOP_CAP_PCT[style]:
            failures.append("stop_cap_exceeded")
        if reward * 2 < risk * 3:
            failures.append("rr_insufficient")
    return failures


def _submitted_prices(raw: Any) -> AdjustedPrices | None:
    """진입을 제외한 판정에 함께 보낸 가격. 화면에 표시만 하므로 형식과 순서가 맞지 않으면 버린다."""
    if isinstance(raw, Mapping) and raw.get("action") == "skip":
        raw = {**raw, "action": "limit_pullback", "excludeCode": None}
    try:
        priced = parse_price_judgment(raw)
    except JudgmentError:
        return None
    prices = adjust_prices(priced)
    return prices if 0 < prices.stop < prices.entry < prices.target else None


def _submitted_skip_code(raw: Any) -> str | None:
    """다른 필드가 틀린 skip 응답에서도 제외 코드는 남긴다."""
    if isinstance(raw, Mapping) and raw.get("action") == "skip" and raw.get("excludeCode") in EXCLUDE_CODES:
        return raw["excludeCode"]
    return None


def validate_judgment(filter_raw: Any, price_raw: Any, style: Style) -> ValidationResult:
    """두 응답을 함께 검증한다. 잘못된 LLM 응답은 예외가 아니라 탈락으로 돌려준다.

    필터가 진입을 제외하면 가격 응답은 표시할 가격만 읽고 규칙은 검사하지 않는다. style 은 호출부가 정하는 값이라 잘못되면 ValueError 다.
    승률과 근거는 가격 판정의 값이 최종이고, 필터에서 탈락했거나 가격 판정이 없으면 필터의 값이다.
    """
    if style not in STOP_CAP_PCT:
        raise ValueError(f"알 수 없는 매매 유형: {style!r}")
    try:
        screened = parse_filter_judgment(filter_raw)
    except JudgmentError as exc:
        return ValidationResult(
            False, tuple(f"filter_invalid:{name}" for name in exc.fields), prices=_submitted_prices(price_raw),
        )
    if not screened.passed:
        return ValidationResult(
            False, ("filter_skip",), prices=_submitted_prices(price_raw),
            excludeCode=screened.excludeCode, action="skip",
            win_prob=screened.win_prob, reason=screened.reason,
        )

    reasons = ["filter_win_prob_low"] if screened.win_prob < MIN_WIN_PROB else []
    from_filter = {"action": screened.action, "win_prob": screened.win_prob, "reason": screened.reason}
    if price_raw is None:
        return ValidationResult(False, (*reasons, "price_missing"), **from_filter)
    try:
        priced = parse_price_judgment(price_raw)
        if priced.action is None and screened.action is None:  # 승인 계약의 필터에 이전 형식의 가격을 붙였다
            raise JudgmentError(["action"])
    except JudgmentError as exc:
        invalid = (*reasons, *(f"price_invalid:{name}" for name in exc.fields))
        code = _submitted_skip_code(price_raw)
        if code is not None:
            from_filter["action"] = "skip"
        return ValidationResult(False, invalid, excludeCode=code, **from_filter)

    final = screened if reasons else priced
    if isinstance(priced, SkipJudgment):
        return ValidationResult(
            False, (*reasons, "price_skip"), prices=_submitted_prices(price_raw),
            excludeCode=priced.excludeCode, action="skip",
            win_prob=final.win_prob, reason=final.reason,
        )
    if priced.win_prob < MIN_WIN_PROB:
        reasons.append("price_win_prob_low")

    prices = adjust_prices(priced)
    failures = _price_rule_failures(priced, prices, style)
    reasons += failures
    rr = None
    if "price_order_invalid" not in failures:
        rr = (prices.target - prices.entry) / (prices.entry - prices.stop)
    rr_failed = "rr_insufficient" in failures
    return ValidationResult(
        not reasons, tuple(reasons), prices, rr,
        excludeCode="rr_insufficient" if rr_failed else None,
        action="skip" if rr_failed else priced.action or screened.action,
        win_prob=final.win_prob, reason=final.reason,
    )
