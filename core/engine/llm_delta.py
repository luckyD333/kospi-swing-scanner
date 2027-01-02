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
from zoneinfo import ZoneInfo

# convert 는 engine.judge 를 import 하므로 여기서 convert 를 직접 import 하면
# convert 가 진입점일 때 순환 import 가 된다. KST 는 로컬 정의, 중요도 분류는 지연 import.
KST = ZoneInfo("Asia/Seoul")

PRICE_MOVE_PCT = 2
HASH_BARS = 60


def input_hash(state: Mapping[str, Any]) -> str:
    """종목별 확정 입력의 SHA-256 (소문자 16진수 64자).

    확정 봉, 수급, 지지·저항, 52주 고저, 재무 원시값을 넣는다. 조회·수집 시각과 진행 중인 봉은 뺀다. 현재가, 뉴스, 공시는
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
    # 재무 원시값과 결산 기간은 확정 입력이다. 수집 시각(as_of)은 빼고, 재무가 없으면 구형 해시 그대로다.
    fundamentals = stock.get("fundamentals")
    if isinstance(fundamentals, Mapping):
        known = {
            key: fundamentals[key] for key in (
                "per", "pbr", "eps", "roe", "debt_ratio", "quick_ratio",
                "op_margin", "reserve_ratio", "dividend_yield", "latest_year",
            ) if fundamentals.get(key) is not None
        }
        if known:
            body["fundamentals"] = known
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


def latest_quote(state: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    """판정 입력 기준가로 쓴 시세. state 가 없으면 None."""
    return _latest_quote(state) if isinstance(state, Mapping) else None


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


def document_key(title: Any, published_at: Any) -> tuple[str, str]:
    """문서 식별자 (제목, 발행 시각). 시각 표기만 다른 같은 공시를 하나로 본다.

    제목은 분류용 정규화를 하지 않는다. 서로 다른 정정 공시가 합쳐지면 안 된다.
    """
    text = str(published_at or "")
    try:
        at = datetime.fromisoformat(text)
    except ValueError:
        return str(title or ""), text
    at = at.replace(tzinfo=KST) if at.tzinfo is None else at.astimezone(KST)
    return str(title or ""), at.isoformat(timespec="seconds")


def _documents(state: Mapping[str, Any], key: str) -> set[tuple[str, str]]:
    stock = state.get("stock")
    rows = stock.get(key) if isinstance(stock, Mapping) else None
    return {
        document_key(row.get("title"), row.get("published_at"))
        for row in (rows if isinstance(rows, list) else []) if isinstance(row, Mapping) and row.get("title")
    }


def state_documents(state: Mapping[str, Any] | None, key: str) -> set[tuple[str, str]] | None:
    """state 에 실제로 들어 있던 문서 집합. 키 자체가 없으면 확인 불가(None)다."""
    stock = state.get("stock") if isinstance(state, Mapping) else None
    if not isinstance(stock, Mapping) or not isinstance(stock.get(key), list):
        return None
    return _documents(state, key)


def high_importance_disclosures(documents: set[tuple[str, str]]) -> set[tuple[str, str]]:
    from core.judge_data.convert import disclosure_importance

    return {(title, at) for title, at in documents if disclosure_importance(title)}


def comparable_state(state: Mapping[str, Any]) -> dict[str, Any]:
    """price_moved 와 change_reasons 가 비교하는 값만 남긴 상태. 원래 상태와 비교 결과가 같다."""
    stock = state.get("stock")
    kept = {key: stock[key] for key in ("live_quote", "quote") if key in stock} if isinstance(stock, Mapping) else {}
    for key in ("news", "disclosures"):
        # 키가 없던 state 는 확인 불가로 남긴다. 빈 목록으로 만들면 공시 반영으로 오인한다.
        if isinstance(stock, Mapping) and isinstance(stock.get(key), list):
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
