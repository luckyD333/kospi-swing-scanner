"""스크리너 조건 평가·정렬 (이슈 5).

기존 프론트(signal-web/src/lib/judge-screen.ts evaluate/compareStocks)와 같은
기준이다. 확인 불가(unknown)는 충족으로 세지 않고 unknown_count 로 알린다.
"""
from __future__ import annotations

from functools import cmp_to_key
from typing import Any

PRESETS = ("score", "masters", "votes24")
SORT_KEYS = ("score", "price", "pct_change", "ai")


def evaluate(stock: dict[str, Any], ids: list[str], mode: str, preset: str | None) -> bool | None:
    if preset == "score" and (stock.get("score") or 0) < 60:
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
    hit = lambda i: i in matched
    if all(hit(i) for i in ids) if mode == "and" else any(hit(i) for i in ids):
        return True
    possible = lambda i: hit(i) or i in unknown
    if all(possible(i) for i in ids) if mode == "and" else any(possible(i) for i in ids):
        return None
    return False


def filter_stocks(
    stocks: list[dict[str, Any]], *, ids: list[str] | None = None, mode: str = "and",
    preset: str | None = None, min_score: float | None = None,
    ai_pass: bool | None = None, llm: dict[str, dict[str, Any]] | None = None,
    sort: str = "score", descending: bool = True,
) -> dict[str, Any]:
    llm = llm or {}
    results, unknown_count = [], 0
    for stock in stocks:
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
        "unknown_count": unknown_count,
        "total": len(stocks),
        "filtered": len(results),
    }
