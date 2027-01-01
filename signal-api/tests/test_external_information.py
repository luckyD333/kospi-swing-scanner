"""추가 정보 수신: envelope·5종 payload·중복·버전·일괄·권한 (이슈 4)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from app.main import app
from httpx import ASGITransport, AsyncClient

ADMIN = "admin-token-for-test"
AS_OF = "2026-12-31T15:30:00+09:00"


@pytest.fixture(autouse=True)
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SIGNAL_API_ADMIN_TOKEN", ADMIN)
    return tmp_path


def client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _token(scopes=("read", "write"), kinds=None) -> str:
    async with client() as c:
        response = await c.post(
            "/api/external/services",
            json={"name": "Muse", "scopes": list(scopes),
                  "allowed_kinds": kinds or ["trade_plan", "price", "recommendation",
                                             "news", "market_commentary"]},
            headers={"X-Admin-Token": ADMIN},
        )
    return response.json()["token"]


def envelope(kind: str, payload: dict[str, Any], **overrides: Any) -> dict[str, Any]:
    body = {
        "schema_version": 1, "external_id": f"ext-{kind}-1", "ticker": "005930",
        "kind": kind, "as_of": AS_OF, "payload": payload,
    }
    body.update(overrides)
    return body


PAYLOADS = {
    "trade_plan": {"entry": 70000, "stop": 67000, "target": 76000,
                   "holding_days": 10, "reason": "추세 회복"},
    "price": {"price_type": "close", "price": 71200, "currency": "KRW"},
    "recommendation": {"grade": "관심", "score": 82, "confidence": 0.85, "reason": "거래량 증가"},
    "news": {"title": "실적 발표", "summary": "요약", "source": "연합뉴스",
             "url": "https://example.com/a", "published_at": AS_OF},
    "market_commentary": {"market": "KOSPI", "title": "마감 시황", "body": "지수 상승 마감"},
}


@pytest.mark.parametrize("kind", list(PAYLOADS))
async def test_schema_accepts_each_kind(kind: str) -> None:
    token = await _token()
    body = envelope(kind, PAYLOADS[kind])
    if kind == "market_commentary":
        del body["ticker"]  # 시장 전체 시황만 ticker 생략 허용
    async with client() as c:
        response = await c.post("/api/external/information", json=body,
                                headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 201
    assert response.json()["status"] == "stored"
    assert response.json()["item"]["kind"] == kind


async def test_schema_rejects_arbitrary_fields_and_missing_ticker() -> None:
    token = await _token()
    headers = {"Authorization": f"Bearer {token}"}
    async with client() as c:
        extra = await c.post(
            "/api/external/information",
            json=envelope("news", {**PAYLOADS["news"], "memo": "x"}), headers=headers,
        )
        no_ticker = envelope("news", PAYLOADS["news"])
        del no_ticker["ticker"]
        missing = await c.post("/api/external/information", json=no_ticker, headers=headers)
        bad_version = await c.post(
            "/api/external/information",
            json=envelope("news", PAYLOADS["news"], schema_version=2), headers=headers,
        )
    assert extra.status_code == 422
    assert missing.status_code == 422
    assert bad_version.status_code == 422


async def test_duplicate_and_version_history() -> None:
    token = await _token()
    headers = {"Authorization": f"Bearer {token}"}
    body = envelope("recommendation", PAYLOADS["recommendation"])
    changed = envelope("recommendation", {**PAYLOADS["recommendation"], "score": 90})
    async with client() as c:
        first = await c.post("/api/external/information", json=body, headers=headers)
        again = await c.post("/api/external/information", json=body, headers=headers)
        updated = await c.post("/api/external/information", json=changed, headers=headers)
        latest = await c.get("/api/external/information", headers=headers)
        history = await c.get("/api/external/information?history=true", headers=headers)
    assert first.json()["status"] == "stored"
    assert again.json()["status"] == "duplicate"
    assert updated.json()["status"] == "updated"
    assert updated.json()["item"]["version"] == 2
    assert len(latest.json()["items"]) == 1
    assert latest.json()["items"][0]["payload"]["score"] == 90
    assert len(history.json()["items"]) == 2


async def test_batch_and_atomic_validation() -> None:
    token = await _token()
    headers = {"Authorization": f"Bearer {token}"}
    items = [envelope("news", PAYLOADS["news"]),
             envelope("price", PAYLOADS["price"], external_id="ext-price-2")]
    async with client() as c:
        ok = await c.post("/api/external/information/batch",
                          json={"items": items}, headers=headers)
        bad = await c.post(
            "/api/external/information/batch",
            json={"items": [envelope("news", PAYLOADS["news"], external_id="ext-news-9"),
                            envelope("news", {"title": "x"}, external_id="ext-news-10")]},
            headers=headers,
        )
        listed = await c.get("/api/external/information", headers=headers)
    assert ok.status_code == 201 and ok.json()["stored"] == 2
    assert bad.status_code == 422 and bad.json()["index"] == 1
    # 실패한 일괄의 첫 항목도 저장되지 않는다.
    assert {i["external_id"] for i in listed.json()["items"]} == {"ext-news-1", "ext-price-2"}


async def test_scope_and_kind_permissions() -> None:
    read_only = await _token(scopes=("read",))
    async with client() as c:
        denied = await c.post(
            "/api/external/information", json=envelope("news", PAYLOADS["news"]),
            headers={"Authorization": f"Bearer {read_only}"},
        )
    assert denied.status_code == 403


async def test_kind_not_allowed() -> None:
    token = await _token(kinds=["news"])
    async with client() as c:
        denied = await c.post(
            "/api/external/information",
            json=envelope("recommendation", PAYLOADS["recommendation"]),
            headers={"Authorization": f"Bearer {token}"},
        )
    assert denied.status_code == 403
    assert denied.json()["error"] == "kind_forbidden"


async def test_forbidden_public_information_rejected() -> None:
    token = await _token()
    headers = {"Authorization": f"Bearer {token}"}
    async with client() as c:
        key = await c.post(
            "/api/external/information",
            json=envelope("recommendation", {**PAYLOADS["recommendation"], "quantity": 10}),
            headers=headers,
        )
        text = await c.post(
            "/api/external/information",
            json=envelope("recommendation",
                          {**PAYLOADS["recommendation"], "reason": "평단 65000원 보유 중"}),
            headers=headers,
        )
    assert key.status_code == 422 and key.json()["error"] == "forbidden_public_text"
    assert text.status_code == 422 and text.json()["error"] == "forbidden_public_text"


async def test_history_is_own_service_only() -> None:
    token = await _token()
    async with client() as c:
        await c.post("/api/external/information",
                     json=envelope("news", PAYLOADS["news"]),
                     headers={"Authorization": f"Bearer {token}"})
        other = await c.post(
            "/api/external/services",
            json={"name": "피클", "scopes": ["read", "write"], "allowed_kinds": ["news"]},
            headers={"X-Admin-Token": ADMIN},
        )
        listed = await c.get(
            "/api/external/information",
            headers={"Authorization": f"Bearer {other.json()['token']}"},
        )
    assert listed.json()["items"] == []
