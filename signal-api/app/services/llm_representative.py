"""종목의 대표 판정(source=universe, 1D, swing 의 최신본): 선택, 상태, 공개 필드, 이력 정리."""
from __future__ import annotations

import sys
from collections.abc import Callable, Collection
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel

from ..models.llm_judgment import StoredLlmJudgment
from ..models.muse import KST
from ..public_prices import optional_text
from ..public_text import forbidden

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from core.dates import next_pre_open
from core.engine.llm_delta import early_expiry_reasons
from core.engine.llm_judgment import (
    JudgmentError,
    parse_filter_judgment,
    parse_price_judgment,
)
from core.llm_state import elapsed_sessions
from core.store.ticker_values import TickerValues, with_judgment

Status = Literal["pending", "excluded", "skip", "invalid", "valid", "expired", "delayed"]
HISTORY_DAYS = 30
_EXCLUDED = {"filter_skip", "filter_win_prob_low"}
_SKIPPED = {"price_skip", "price_win_prob_low", "rr_insufficient"}
_EXCLUDE_LABELS = {
    "overheated_chase": "과열 추격",
    "market_headwind": "시장 역풍",
    "low_liquidity": "거래대금 부족",
    "disclosure_risk": "공시 위험",
    "rr_insufficient": "손익비 1.5 미만",
    "support_unclear": "지지선 불명확",
    "other": "기타 사유로 진입 제외",
}
# 서버 규칙으로 탈락한 사유. LLM 의 근거는 진입하자는 내용이라 탈락 사유가 되지 못한다.
# filter_skip 과 price_skip 은 LLM 이 거부한 것이므로 LLM 의 근거를 쓴다.
_RULE_REASONS = {
    "state_missing": "입력 상태 없음",
    "filter_invalid": "필터 응답 형식 오류",
    "filter_win_prob_low": "필터 승률 50% 미만",
    "price_missing": "가격 판정 없음",
    "price_invalid": "가격 응답 형식 오류",
    "price_win_prob_low": "가격 승률 50% 미만",
    "price_order_invalid": "손절·진입·목표 순서 오류",
    "chase_limit_below_entry": "추격 한도가 진입가보다 낮음",
    "stop_cap_exceeded": "손절폭 한도 초과",
    "rr_insufficient": "손익비 1.5 미만",
}


def _judged_at(row: StoredLlmJudgment) -> datetime:
    return datetime.fromisoformat(row.judgment.judged_at)


def by_judged_at(history: list[StoredLlmJudgment]) -> list[StoredLlmJudgment]:
    """판정 시각순. 시각이 같으면 나중에 받은 판정이 뒤에 온다."""
    return sorted(history, key=_judged_at)


def is_representative(row: StoredLlmJudgment) -> bool:
    judgment = row.judgment
    return (judgment.source, judgment.timeframe, judgment.style) == ("universe", "1D", "swing")


def representative(history: list[StoredLlmJudgment]) -> StoredLlmJudgment | None:
    return next((row for row in reversed(by_judged_at(history)) if is_representative(row)), None)


def effective_expiry(row: StoredLlmJudgment) -> datetime:
    """판정 기한, 다음 거래일 장전, 조기 만료 중 가장 이른 시각."""
    limit = next_pre_open(_judged_at(row).date())
    for value in (row.judgment.expires_at, row.early_expired_at):
        if value:
            limit = min(limit, datetime.fromisoformat(value))
    return limit


def is_expired(row: StoredLlmJudgment, now: datetime, latest: dict[str, Any] | None = None) -> bool:
    if row.early_expired_at or now >= effective_expiry(row):
        return True
    return latest is not None and bool(early_expiry_reasons(row.judgment.state, latest, _judged_at(row)))


def result_status(row: StoredLlmJudgment) -> Status:
    """시간과 무관한 결과. 진입하지 않는다는 판단은 skip, 형식이나 가격 규칙이 틀린 응답은 invalid 다."""
    reasons = set(row.result.reasons)
    if row.result.passed:
        return "valid"
    if reasons & _EXCLUDED:
        return "excluded"
    return "skip" if reasons <= _SKIPPED else "invalid"


def status_of(row: StoredLlmJudgment | None, now: datetime, latest: dict[str, Any] | None = None) -> Status:
    """delayed 는 직전 거래일보다 오래된 판정이다. 새 판정이 밀렸다는 뜻이라 만료보다 먼저 본다."""
    if row is None:
        return "pending"
    if elapsed_sessions(_judged_at(row).date(), now.astimezone(KST).date()) > 1:
        return "delayed"
    return "expired" if is_expired(row, now, latest) else result_status(row)


def hidden_price_reason(text: str | None, exclude_code: str | None) -> str | None:
    """가격 문장만 있던 거부 사유는 허용된 코드의 문구로 대체한다."""
    return optional_text(text) or (_EXCLUDE_LABELS.get(exclude_code) if exclude_code else None)


def _reason(row: StoredLlmJudgment, show_prices: bool) -> str | None:
    """통과했으면 근거, 탈락했으면 실제 탈락 사유."""
    judged = row.judgment.reason or row.result.reason
    if not show_prices:
        judged = hidden_price_reason(judged, row.result.excludeCode)
    codes = [reason.split(":")[0] for reason in row.result.reasons]
    rules = list(dict.fromkeys(_RULE_REASONS[code] for code in codes if code in _RULE_REASONS))
    refused = not rules or any(code in ("filter_skip", "price_skip") for code in codes)
    return " · ".join([*([judged] if refused and judged else []), *rules]) or None


def _win_prob(parse: Callable[[Any], Any], raw: BaseModel | None) -> float | None:
    try:
        return parse(raw and raw.model_dump()).win_prob
    except JudgmentError:
        return None


def judgment_values(row: StoredLlmJudgment) -> TickerValues:
    """대표 판정이 최종 값이 될 때의 값."""
    prices = row.result.prices
    return with_judgment(None, TickerValues(
        passed=row.result.passed,
        confidence=_win_prob(parse_filter_judgment, row.judgment.filter),
        **(prices.model_dump(include={"entry", "stop", "target"}) if prices else {}),
        reason=_reason(row, show_prices=True),
        judged_at=_judged_at(row),
        expires_at=effective_expiry(row),
    ))


def _final_status(row: StoredLlmJudgment | None, values: TickerValues, now: datetime) -> Status:
    if values.expired(now):
        return "delayed" if status_of(row, now) == "delayed" else "expired"
    if values.passed:
        return "valid"
    rejected = result_status(row) if row else "valid"
    return "excluded" if rejected == "valid" else rejected


def _iso(value: datetime) -> str:
    return value.astimezone(KST).isoformat()


def summary_view(
    code: str, row: StoredLlmJudgment | None, values: TickerValues | None, now: datetime,
) -> dict[str, Any]:
    """최종 값의 요약. 최종 값을 아직 채우지 못한 종목은 대표 판정의 값을 준다."""
    own = judgment_values(row) if row else None
    values = values or own
    if values is None:
        return {
            "code": code, "status": "pending", "confidence": None, "entry": None, "stop": None, "target": None,
            "judged_at": None, "expires_at": None,
        }
    show_prices = values.prices_valid(now)
    # 판정이 정한 만료 그대로면 판정이 보낸 기한을 준다(다음 거래일 장전으로 줄이기 전의 값).
    same_expiry = own and (own.judged_at, own.expires_at) == (values.judged_at, values.expires_at)
    return {
        "code": code,
        "status": _final_status(row, values, now),
        "confidence": _confidence(values, own),
        "entry": values.entry if show_prices else None,
        "stop": values.stop if show_prices else None,
        "target": values.target if show_prices else None,
        "judged_at": _iso(values.judged_at),
        "expires_at": row.judgment.expires_at if same_expiry else _iso(values.expires_at),
    }


def _confidence(values: TickerValues, own: TickerValues | None) -> float | None:
    """판정에서 온 값이면 판정이 보낸 숫자 표기(70 과 70.0)를 유지한다."""
    return own.confidence if own and own.confidence == values.confidence else values.confidence


def detail_view(row: StoredLlmJudgment | None, values: TickerValues | None, now: datetime) -> dict[str, Any] | None:
    """가격은 유효할 때만 공개한다. 근거 문장에 적힌 가격도 같다. 판정도 최종 값도 없으면 None."""
    own = judgment_values(row) if row else None
    values = values or own
    if values is None:
        return None
    show_prices = values.prices_valid(now)
    if own and (own.judged_at, own.reason) == (values.judged_at, values.reason):
        reason = _reason(row, show_prices)  # 최종 값에는 500자까지만 있다
    else:
        reason = values.reason if show_prices else optional_text(values.reason)
    same_prices = own is not None and own.prices == values.prices
    prices = None
    if show_prices:
        chase = row.result.prices.chaseLimit if same_prices else values.entry
        prices = {"entry": values.entry, "stop": values.stop, "target": values.target, "chaseLimit": chase}
    return {
        "status": _final_status(row, values, now),
        "confidence": _confidence(values, own),
        "price_confidence": _win_prob(parse_price_judgment, row.judgment.price) if same_prices else None,
        "reason": None if forbidden(reason) else reason,
        "prices": prices,
        "judged_at": _iso(values.judged_at),
        "expires_at": _iso(values.expires_at),
    }


def retained(
    history: list[StoredLlmJudgment], today: date, keep_ids: Collection[str] = (),
) -> list[StoredLlmJudgment]:
    """정리 뒤 남길 이력(수신순). universe 판정만 지우며, 시간봉·매매 유형별 최신본과 keep_ids 는 오래돼도 남긴다."""
    latest = {
        (row.judgment.timeframe, row.judgment.style): id(row)
        for row in by_judged_at(history) if row.judgment.source == "universe"
    }
    return [
        row for row in history
        if row.judgment.source != "universe" or id(row) in latest.values() or row.judgment.id in keep_ids
        or elapsed_sessions(_judged_at(row).date(), today) <= HISTORY_DAYS
    ]
