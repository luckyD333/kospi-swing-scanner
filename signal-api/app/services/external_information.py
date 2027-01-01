"""외부 추가 정보의 공개 금지 검사와 공개 조회 가공.

수신 정보는 종목 상세·시황 표시에만 쓰고 판정·정산에는 반영하지 않는다.
공개 조회는 만료되지 않은 최신본만, 출처(서비스 이름)와 기준 시각과 함께 준다.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from ..models.muse import KST
from ..public_text import forbidden

# 보유·평단·잔고·수량·투표 수 계열 키는 payload 스키마(extra=forbid)가 먼저
# 거부하지만, 오류를 공개 금지로 구분하기 위해 원본에서 먼저 찾는다.
FORBIDDEN_KEYS = frozenset({
    "holding", "holdings", "held", "quantity", "qty", "shares_held",
    "avg_price", "average_price", "purchase_price", "balance", "account",
    "votes", "vote_count", "vote_counts", "buy_votes", "sell_votes",
    "expert1_votes", "expert2_votes", "judges24", "position", "positions",
})


def has_forbidden_key(value: Any) -> bool:
    if isinstance(value, dict):
        return any(
            str(key).lower() in FORBIDDEN_KEYS or has_forbidden_key(child)
            for key, child in value.items()
        )
    if isinstance(value, list):
        return any(has_forbidden_key(child) for child in value)
    return False


def forbidden_information(raw: Any) -> bool:
    """공개 금지 키 또는 금지 문장(보유·평단·투표 수 등)이 있으면 True."""
    return has_forbidden_key(raw) or forbidden(raw)


def is_expired(item: dict[str, Any], now: datetime | None = None) -> bool:
    expires = item.get("expires_at")
    if not expires:
        return False
    return datetime.fromisoformat(expires) <= (now or datetime.now(KST))


def public_items(
    items: list[dict[str, Any]], *, now: datetime | None = None,
) -> list[dict[str, Any]]:
    """공개 가능 최신본: 활성 서비스, 만료 전, (서비스·종목·종류)별 가장 최근 1건."""
    now = now or datetime.now(KST)
    seen: set[tuple[Any, ...]] = set()
    out = []
    for item in items:  # 저장 조회가 as_of 내림차순이라 첫 건이 최신이다
        if not item.get("service_active", True) or is_expired(item, now):
            continue
        key = (item["service_id"], item.get("ticker"), item["kind"])
        if key in seen:
            continue
        seen.add(key)
        out.append({
            "service_id": item["service_id"],
            "source": item.get("service_name"),
            "external_id": item["external_id"],
            "version": item["version"],
            "ticker": item.get("ticker"),
            "kind": item["kind"],
            "as_of": item["as_of"],
            "expires_at": item.get("expires_at"),
            "received_at": item["received_at"],
            "payload": item["payload"],
        })
    return out
