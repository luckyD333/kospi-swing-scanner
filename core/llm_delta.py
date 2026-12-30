"""종목을 다시 판정해야 하는지. 원시 상태(core/llm_state.py)를 직전 판정의 상태와 비교하는 순수 함수만 둔다.

시장 공통 자료(지수, 환율, breadth)는 보지 않는다. 넣으면 지수가 움직일 때마다 전 종목이 대상이 된다.
계약: docs/llm-judgments-api.md
"""
from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from datetime import datetime
from typing import Any

PRICE_MOVE_PCT = 2
HASH_BARS = 60


def input_hash(state: Mapping[str, Any]) -> str:
    """종목별 확정 입력의 SHA-256 (소문자 16진수 64자).

    확정 봉, 수급, 지지·저항, 52주 고저만 넣는다. 조회·수집 시각과 진행 중인 봉은 뺀다. 현재가, 뉴스, 공시는
    change_reasons 가 따로 비교하고, 장중에 계속 바뀌는 순위와 거래대금은 재판정 사유로 쓰지 않는다.
    봉은 최근 확정 봉 HASH_BARS 개다. 진행 중인 봉이 하나 붙어도 같은 값이려면 상태에 그보다 1개 많은 봉이 있어야 한다.
    """
    stock = state["stock"]

    def values(key: str) -> dict[str, Any]:
        return {name: value for name, value in stock.get(key, {}).items() if name != "as_of"}

    body = {
        "code": stock["code"],
        "candles": [
            {name: value for name, value in bar.items() if name != "confirmed"}
            for bar in stock.get("candles", {}).get("bars", []) if bar["confirmed"]
        ][-HASH_BARS:],
        **{key: values(key) for key in ("flow", "levels", "range_52w")},
    }
    text = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _quoted_at(quote: Mapping[str, Any]) -> float:
    """기준 시각을 알 수 없으면 가장 오래된 값으로 본다."""
    try:
        at = datetime.fromisoformat(quote.get("as_of"))
    except (TypeError, ValueError):
        return -math.inf
    return at.timestamp() if at.tzinfo else -math.inf


def _latest_quote(state: Mapping[str, Any]) -> Mapping[str, Any] | None:
    """live_quote 와 스크리너 가격(quote) 중 기준 시각이 더 새로운 값. 시각이 같으면 live_quote 다.

    받은 상태는 필드 이름만 검사했으므로 값의 형식을 여기서 확인한다.
    """
    stock = state.get("stock")
    quotes = [stock.get(key) for key in ("live_quote", "quote")] if isinstance(stock, Mapping) else []
    usable = [
        quote for quote in quotes
        if isinstance(quote, Mapping) and type(quote.get("price")) in (int, float) and quote["price"] > 0
    ]
    return max(usable, key=_quoted_at, default=None)


def price_moved(
    judged_state: Mapping[str, Any], state: Mapping[str, Any], *, judged_at: datetime | None = None,
) -> bool:
    """판정 당시의 기준가는 그대로 쓰고, 이후 시세를 확인할 수 있을 때만 변동을 판정한다."""
    base, latest = _latest_quote(judged_state), _latest_quote(state)
    if base is None or latest is None:
        return False
    cutoff = _quoted_at(base)
    if judged_at is not None:
        cutoff = max(cutoff, judged_at.timestamp())
    if _quoted_at(latest) < cutoff:
        return False
    return abs(latest["price"] - base["price"]) * 100 >= base["price"] * PRICE_MOVE_PCT


def _documents(state: Mapping[str, Any], key: str) -> set[tuple[str, str]]:
    stock = state.get("stock")
    rows = stock.get(key) if isinstance(stock, Mapping) else None
    return {
        (str(row.get("title")), str(row.get("published_at")))
        for row in (rows if isinstance(rows, list) else []) if isinstance(row, Mapping)
    }


def comparable_state(state: Mapping[str, Any]) -> dict[str, Any]:
    """price_moved 와 change_reasons 가 비교하는 값만 남긴 상태. 원래 상태와 비교 결과가 같다."""
    stock = state.get("stock")
    kept = {key: stock[key] for key in ("live_quote", "quote") if key in stock} if isinstance(stock, Mapping) else {}
    for key in ("news", "disclosures"):
        kept[key] = [{"title": title, "published_at": at} for title, at in sorted(_documents(state, key))]
    return {"stock": kept}


def early_expiry_reasons(
    judged_state: Mapping[str, Any] | None, state: Mapping[str, Any], judged_at: datetime | None,
) -> list[str]:
    """공개 판정 만료와 재판정 대상 선정에 같은 시세·문서 기준을 적용한다."""
    reasons: list[str] = []
    if judged_state is None:
        return reasons
    if price_moved(judged_state, state, judged_at=judged_at):
        reasons.append("price_move_2pct")
    for key, reason in (("news", "new_news"), ("disclosures", "new_disclosure")):
        if _documents(state, key) - _documents(judged_state, key):
            reasons.append(reason)
    return reasons


def change_reasons(
    state: Mapping[str, Any], digest: str, judged_state: Mapping[str, Any] | None, judged_hash: str | None,
    *, judged_at: datetime | None = None,
) -> list[str]:
    """직전 판정 뒤에 바뀐 것. 판정에 쓴 상태가 없으면 해시만 비교한다."""
    reasons = ["input_changed"] if digest != judged_hash else []
    return reasons + early_expiry_reasons(judged_state, state, judged_at)
