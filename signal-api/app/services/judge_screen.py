"""스크리너 조건 평가·정렬 (이슈 5).

기존 프론트(signal-web/src/lib/judge-screen.ts evaluate/compareStocks)와 같은
기준이다. 확인 불가(unknown)는 충족으로 세지 않고 unknown_count 로 알린다.
"""
from __future__ import annotations

from functools import cmp_to_key
from typing import Any

PRESETS = ("score", "masters", "votes24")
SORT_KEYS = ("score", "price", "pct_change", "ai")
QUALIFIED_IDS = frozenset({"R1", "R5", "R3", "R4"})
SCORE_THRESHOLD = 60
_LIST_FIELDS = (
    "code", "name", "market", "price", "pct_change", "score", "verdict", "stage_name", "stage_sub",
    "matched", "base_date", "input_hash",
)


def list_row(stock: dict[str, Any], llm: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """스크리너 목록 행에 필요한 항목만. llm 이 null 이면 그 종목의 요약만 읽지 못한 것이다."""
    masters, plan = stock.get("masters") or {}, stock.get("plan")
    return {
        **{key: stock.get(key) for key in _LIST_FIELDS},
        "masters": {"representative": masters.get("representative")},
        "plan": plan and {"trade_allowed": plan.get("trade_allowed")},
        "llm": llm.get(str(stock.get("code", "")).upper()),
    }


def is_qualified(stock: dict[str, Any]) -> bool:
    # AI 최종 10 선정 여부와 확인 불가(unknown)는 기본 목록의 자격으로 세지 않는다.
    score = stock.get("score")
    return not QUALIFIED_IDS.isdisjoint(stock.get("matched") or []) or (
        score is not None and score >= SCORE_THRESHOLD
    )


def evaluate(stock: dict[str, Any], ids: list[str], mode: str, preset: str | None) -> bool | None:
    if preset == "score" and (stock.get("score") or 0) < SCORE_THRESHOLD:
        return False
    if preset in ("masters", "votes24"):
        votes = stock.get(preset)
        if not isinstance(votes, dict):
            return False
        dominant = votes.get("buy_dominant")
        if dominant is None:
            buy, sell = votes.get("buy"), votes.get("sell")
            dominant = isinstance(buy, int) and isinstance(sell, int) and buy > sell
        if not dominant:
            return False
    matched = stock.get("matched") or []
    unknown = stock.get("unknown") or []
    if not ids:
        return True
    check = all if mode == "and" else any
    if check(i in matched for i in ids):
        return True
    if check(i in matched or i in unknown for i in ids):
        return None
    return False


def filter_stocks(
    stocks: list[dict[str, Any]], *, ids: list[str] | None = None, mode: str = "and",
    preset: str | None = None, min_score: float | None = None,
    ai_pass: bool | None = None, llm: dict[str, dict[str, Any]] | None = None,
    sort: str = "score", descending: bool = True, qualified: bool = False,
) -> dict[str, Any]:
    llm = llm or {}
    results, unknown_count = [], 0
    for stock in stocks:
        if qualified and not is_qualified(stock):
            continue
        outcome = evaluate(stock, ids or [], mode, preset)
        if outcome is None:
            unknown_count += 1
        if outcome is not True:
            continue
        if min_score is not None and (stock.get("score") is None or stock["score"] < min_score):
            continue
        if ai_pass is not None:
            passed = (llm.get(str(stock.get("code", "")).upper()) or {}).get("status") == "valid"
            if passed is not ai_pass:
                continue
        results.append(stock)

    def value(stock: dict[str, Any]) -> float | None:
        if sort == "ai":
            return (llm.get(str(stock.get("code", "")).upper()) or {}).get("confidence")
        found = stock.get(sort)
        return float(found) if isinstance(found, (int, float)) else None

    def compare(a: dict[str, Any], b: dict[str, Any]) -> int:
        x, y = value(a), value(b)
        if x is None or y is None:
            return int(x is None) - int(y is None)
        if x == y:
            return 0
        return -1 if (x > y) == descending else 1

    return {
        "stocks": sorted(results, key=cmp_to_key(compare)),
        "qualified_only": qualified,
        "unknown_count": unknown_count,
        "total": len(stocks),
        "filtered": len(results),
    }
