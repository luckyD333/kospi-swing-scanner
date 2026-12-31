"""LLM shadow 판정의 대상 계획과 입력 해시. 판정은 기록과 비교에만 쓰고 주문에는 반영하지 않는다.

원장(core/plan_ledger.py)과 signal-api 가 함께 쓴다. 계산은 engine 계층에 둔다. API 와 전송 절차: docs/plan-judgments-api.md
"""
from __future__ import annotations

import hashlib
import json
import logging
from collections.abc import Mapping
from datetime import date, datetime, time, timedelta
from typing import Any

from zoneinfo import ZoneInfo

from ..dates import trading_sessions

KST = ZoneInfo("Asia/Seoul")

logger = logging.getLogger(__name__)

DECISIONS = ("approve", "reduce", "reject")
UNJUDGED = "none"

# 투표 집계와 개별 판정(votes24, masters, judges)은 판정 근거 문장에 섞이지 않게 넣지 않는다
CANDIDATE_FIELDS = (
    "code", "name", "market", "base_date", "price", "pct_change", "score", "verdict",
    "stage", "stage_name", "stage_sub", "matched", "unknown", "plan", "checklist",
    "supports", "resistances", "breakout_line", "exclusions", "missing_inputs",
)

# 같은 계획인지 가르는 값. 확정 일봉이 같아도 장중에 바뀔 수 있는 값은 넣지 않는다: 현재가(price, pct_change),
# 현재가로 계산한 PER·PBR·시가총액 조건이 섞인 matched·unknown, 조회 실패 목록(missing_inputs).
# exclusions 는 plan.block_reasons 에 모두 들어 있다
HASH_FIELDS = ("code", "base_date", "score", "verdict", "stage", "stage_sub", "plan")


def input_hash(candidate: Mapping[str, Any]) -> str:
    """후보의 HASH_FIELDS 를 키를 정렬한 공백 없는 UTF-8 JSON 으로 만든 SHA-256 (소문자 16진수 64자)."""
    body = {key: candidate.get(key) for key in HASH_FIELDS}
    text = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def build_candidate(stock: Mapping[str, Any]) -> dict[str, Any]:
    body = {key: stock.get(key) for key in CANDIDATE_FIELDS}
    return {**body, "input_hash": input_hash(body)}


def plan_stocks(screen: Mapping[str, Any], day: str) -> list[Mapping[str, Any]]:
    """마감본에서 계획이 있는 종목. 당일 일봉으로 만들지 않은 계획(거래정지·차트 지연)은 뺀다."""
    stocks = []
    for stock in screen["stocks"]:
        if stock["plan"] is None:
            continue
        if stock["base_date"] != day:
            logger.info("%s 기준일이 당일이 아닌 계획 제외 (%s, %s)", day, stock["code"], stock["base_date"])
            continue
        stocks.append(stock)
    return stocks


def judgment_deadline(day: date) -> datetime:
    """다음 거래일 09:00 KST. 체결일 시세를 본 뒤의 판정이 성과 비교에 섞이지 않게 그 전까지만 받는다."""
    following = trading_sessions(day + timedelta(days=1), day + timedelta(days=30))[0]
    return datetime.combine(following, time(9), KST)
