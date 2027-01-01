"""외부 서비스 등록·인증·토큰 교체·폐기 (이슈 3)."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from app.main import app
from httpx import ASGITransport, AsyncClient

ADMIN = "admin-token-for-test"


@pytest.fixture(autouse=True)
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SIGNAL_API_ADMIN_TOKEN", ADMIN)
    monkeypatch.delenv("SIG_BORA_INGEST_TOKEN", raising=False)
    return tmp_path


def client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _register(name: str = "Muse", **overrides):
    body = {"name": name, "scopes": ["read", "write"],
            "allowed_kinds": ["news", "market_commentary"], **overrides}
    async with client() as c:
        return await c.post("/api/external/services", json=body,
                            headers={"X-Admin-Token": ADMIN})


async def test_register_issues_token_once_and_stores_hash_only(env: Path) -> None:
    response = await _register()
    assert response.status_code == 201
    body = response.json()
    assert body["service_id"].startswith("svc_")
    assert body["token"]
    # DB 에는 해시만 있고 원문은 없다.
    conn = sqlite3.connect(env / "sigbora.sqlite3")
    stored = conn.execute("SELECT token_hash FROM external_services").fetchone()[0]
    assert stored != body["token"] and len(stored) == 64
    # 목록·상세 조회에는 토큰이 다시 나오지 않는다.
    async with client() as c:
        listed = await c.get("/api/external/services", headers={"X-Admin-Token": ADMIN})
    assert listed.status_code == 200
    assert "token" not in listed.json()["services"][0]
    assert listed.json()["services"][0]["has_token"] is True


async def test_register_requires_admin_and_unique_name() -> None:
    async with client() as c:
        denied = await c.post("/api/external/services", json={"name": "x"})
    assert denied.status_code == 401
    assert (await _register()).status_code == 201
    assert (await _register()).status_code == 409


async def test_self_info_and_other_service_forbidden() -> None:
    first = (await _register("Muse")).json()
    second = (await _register("피클")).json()
    async with client() as c:
        me = await c.get("/api/external/services/me",
                         headers={"Authorization": f"Bearer {first['token']}"})
        other = await c.get(f"/api/external/services/{second['service_id']}",
                            headers={"Authorization": f"Bearer {first['token']}"})
    assert me.status_code == 200 and me.json()["name"] == "Muse"
    assert other.status_code == 403


async def test_pickle_can_register_with_scopes_and_kinds() -> None:
    response = await _register(
        "피클", scopes=["read"], allowed_kinds=["recommendation"], active=True,
    )
    assert response.status_code == 201
    assert response.json()["scopes"] == ["read"]
    assert response.json()["allowed_kinds"] == ["recommendation"]


async def test_rotate_and_revoke_token() -> None:
    service = (await _register()).json()
    headers = {"Authorization": f"Bearer {service['token']}"}
    async with client() as c:
        rotated = await c.post(
            f"/api/external/services/{service['service_id']}/token",
            headers={"X-Admin-Token": ADMIN},
        )
        old = await c.get("/api/external/services/me", headers=headers)
        new = await c.get(
            "/api/external/services/me",
            headers={"Authorization": f"Bearer {rotated.json()['token']}"},
        )
        revoked = await c.delete(
            f"/api/external/services/{service['service_id']}/token",
            headers={"X-Admin-Token": ADMIN},
        )
        after = await c.get(
            "/api/external/services/me",
            headers={"Authorization": f"Bearer {rotated.json()['token']}"},
        )
    assert rotated.status_code == 200 and rotated.json()["token"] != service["token"]
    assert old.status_code == 401
    assert new.status_code == 200
    assert revoked.status_code == 200
    assert after.status_code == 401


async def test_patch_scopes_and_deactivate() -> None:
    service = (await _register()).json()
    async with client() as c:
        patched = await c.patch(
            f"/api/external/services/{service['service_id']}",
            json={"scopes": ["read"], "active": False},
            headers={"X-Admin-Token": ADMIN},
        )
        me = await c.get("/api/external/services/me",
                         headers={"Authorization": f"Bearer {service['token']}"})
    assert patched.status_code == 200
    assert patched.json()["scopes"] == ["read"] and patched.json()["active"] is False
    assert me.status_code == 401  # 비활성 서비스 토큰 거부


async def test_unknown_field_rejected() -> None:
    async with client() as c:
        response = await c.post(
            "/api/external/services", json={"name": "x", "token": "mine"},
            headers={"X-Admin-Token": ADMIN},
        )
    assert response.status_code == 422
