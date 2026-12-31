"""공개 추가 정보 조회: 최신본·만료·출처 표시 (이슈 4)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from app.main import app
from httpx import ASGITransport, AsyncClient

ADMIN = "admin-token-for-test"


@pytest.fixture(autouse=True)
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SIGNAL_API_ADMIN_TOKEN", ADMIN)
    return tmp_path


def client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _send(token: str, body: dict[str, Any]) -> None:
    async with client() as c:
        response = await c.post("/api/external/information", json=body,
                                headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 201


async def _token() -> str:
    async with client() as c:
        response = await c.post(
            "/api/external/services",
            json={"name": "Muse", "scopes": ["read", "write"],
                  "allowed_kinds": ["recommendation", "market_commentary"]},
            headers={"X-Admin-Token": ADMIN},
        )
    return response.json()["token"]


def _rec(external_id: str, score: int, expires: str | None = None) -> dict[str, Any]:
    body = {
        "schema_version": 1, "external_id": external_id, "ticker": "005930",
        "kind": "recommendation", "as_of": "2026-12-31T15:30:00+09:00",
        "payload": {"grade": "관심", "score": score, "confidence": 0.8, "reason": "근거"},
    }
    if expires:
        body["expires_at"] = expires
    return body


async def test_public_latest_with_source_and_as_of() -> None:
    token = await _token()
    await _send(token, _rec("a", 80))
    await _send(token, _rec("b", 90))  # 같은 종류 최신 1건만 공개
    async with client() as c:
        response = await c.get("/api/information?ticker=005930")
    items = response.json()["items"]
    assert len(items) == 1
    assert items[0]["source"] == "Muse"
    assert items[0]["as_of"] == "2026-12-31T15:30:00+09:00"
    assert items[0]["payload"]["score"] == 90


async def test_expired_not_public() -> None:
    token = await _token()
    body = _rec("a", 80, expires="2020-01-02T09:00:00+09:00")
    body["as_of"] = "2020-01-01T15:30:00+09:00"
    await _send(token, body)
    async with client() as c:
        response = await c.get("/api/information?ticker=005930")
    assert response.json()["items"] == []


async def test_market_commentary_public_without_ticker() -> None:
    token = await _token()
    await _send(token, {
        "schema_version": 1, "external_id": "m1", "kind": "market_commentary",
        "as_of": "2026-12-31T15:30:00+09:00",
        "payload": {"market": "KOSPI", "title": "마감 시황", "body": "상승 마감"},
    })
    await _send(token, _rec("a", 80))
    async with client() as c:
        response = await c.get("/api/information?kind=market_commentary")
    items = response.json()["items"]
    assert len(items) == 1 and items[0]["ticker"] is None
