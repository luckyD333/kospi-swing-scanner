"""등록 명령으로 받은 서비스 토큰을 기존 전용 주소 8개와 require_token 이 받는지 확인한다."""
from __future__ import annotations

import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from app.api.layers import ENDPOINT_LAYERS
from app.main import app, token_rejected
from app.services.external_auth import TokenRejected, require_token
from core.store.external import ExternalStore
from fastapi import Depends, FastAPI
from httpx import ASGITransport, AsyncClient, Response

from .llm_helpers import TOKEN
from .test_muse_market import PAYLOAD

REPO = Path(__file__).resolve().parents[2]
READS = ["/api/llm-judgments/targets", "/api/llm-state/000010", "/api/plan-candidates"]
WRITES = ["/api/muse-results", "/api/muse-market", "/api/llm-judgments",
          "/api/llm-judgments/batch", "/api/plan-judgments"]
ENDPOINTS = [("GET", path) for path in READS] + [("POST", path) for path in WRITES]
UNAUTHORIZED = (401, {"error": "unauthorized"})

probe = FastAPI()
probe.add_exception_handler(TokenRejected, token_rejected)


@probe.get("/read", dependencies=[Depends(require_token("read"))])
@probe.get("/write", dependencies=[Depends(require_token("write"))])
def _probe() -> dict[str, bool]:
    return {"ok": True}


@pytest.fixture(autouse=True)
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("MUSE_DATA_DIR", "SIGBORA_DB_PATH", "SIGNAL_API_ADMIN_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SIG_BORA_INGEST_TOKEN", TOKEN)
    return tmp_path


def register(name: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "scripts/register_external_service.py", name],
        cwd=REPO, capture_output=True, text=True, check=False,
    )


def token_with(root: Path, **changes) -> str:
    """등록한 뒤 관리자가 권한이나 활성 여부를 바꾼 서비스의 토큰."""
    store = ExternalStore(root)
    token = store.register_service("limited")
    store.update_service(store.list_services()[0]["service_id"], changes)
    return token


async def call(method: str, path: str, headers: dict | None = None, target=app, **kwargs) -> Response:
    async with AsyncClient(transport=ASGITransport(app=target), base_url="http://test") as client:
        return await client.request(method, path, headers=headers, **kwargs)


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_registered_name_works_without_restart_and_reregistering_replaces_token(root: Path) -> None:
    assert (await call("GET", "/read", bearer("x"), probe)).status_code == 401
    first = register("probe-svc")
    assert first.returncode == 0
    token = first.stdout.strip()
    assert (first.stdout.count(token), token in first.stderr) == (1, False)
    assert str(root / "sigbora.sqlite3") in first.stderr
    for path in root.iterdir():
        assert token.encode() not in path.read_bytes()

    stored = await call("POST", "/api/muse-market", bearer(token), json=PAYLOAD)
    assert stored.status_code == 200
    assert (await call("GET", "/read", bearer(token), probe)).status_code == 200

    second = register("probe-svc").stdout.strip()
    assert second != token
    for path in ("/read", "/write"):
        assert (await call("GET", path, bearer(token), probe)).status_code == 401
        assert (await call("GET", path, bearer(second), probe)).status_code == 200
    assert len(ExternalStore(root).list_services()) == 1


async def test_reregistering_restores_active_and_scopes_and_keeps_service_id(root: Path) -> None:
    token_with(root, active=False, scopes=["read"])
    before = ExternalStore(root).list_services()[0]
    token = register("limited").stdout.strip()
    (after,) = ExternalStore(root).list_services()
    assert after["service_id"] == before["service_id"]
    assert (await call("GET", "/write", bearer(token), probe)).status_code == 200


def test_register_uses_db_path_variable_and_rejects_blank_name(
    root: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SIGBORA_DB_PATH", str(root / "other.sqlite3"))
    blank = register("  ")
    assert (blank.returncode, blank.stdout) == (2, "")
    assert not (root / "other.sqlite3").exists()
    assert register("probe-svc").returncode == 0
    assert (root / "other.sqlite3").exists()
    assert not (root / "sigbora.sqlite3").exists()


@pytest.mark.parametrize(("method", "path"), ENDPOINTS)
async def test_existing_endpoints_accept_both_tokens_in_both_headers(
    root: Path, method: str, path: str,
) -> None:
    service = ExternalStore(root).register_service("probe-svc")
    expected = await call(method, path, {"X-Sig-Bora-Token": TOKEN})
    assert expected.status_code not in (401, 403)
    for headers in (bearer(TOKEN), {"X-Sig-Bora-Token": service}, bearer(service)):
        response = await call(method, path, headers)
        assert (response.status_code, response.json().keys()) == (expected.status_code, expected.json().keys())


@pytest.mark.parametrize(("method", "path"), ENDPOINTS)
async def test_existing_endpoints_reject_bad_tokens(
    root: Path, monkeypatch: pytest.MonkeyPatch, method: str, path: str,
) -> None:
    other = "write" if method == "GET" else "read"
    limited = token_with(root, scopes=[other])
    for headers in ({}, bearer("wrong"), {"X-Sig-Bora-Token": "wrong"}):
        response = await call(method, path, headers)
        assert (response.status_code, response.json()) == UNAUTHORIZED
    response = await call(method, path, bearer(limited))
    assert (response.status_code, response.json()) == (403, {"error": "scope_forbidden"})

    # 공용 토큰을 설정하지 않은 서버는 서비스 토큰이어도 503 이다.
    service = ExternalStore(root).register_service("probe-svc")
    monkeypatch.delenv("SIG_BORA_INGEST_TOKEN")
    response = await call(method, path, bearer(service))
    assert (response.status_code, response.json()) == (503, {"error": "muse_ingest_not_configured"})


@pytest.mark.parametrize("shared", [TOKEN, None])
async def test_dependency_checks_shared_token_and_scopes(
    root: Path, monkeypatch: pytest.MonkeyPatch, shared: str | None,
) -> None:
    if shared is None:
        monkeypatch.delenv("SIG_BORA_INGEST_TOKEN")
    reader = token_with(root, scopes=["read"])
    assert (await call("GET", "/read", {"X-Sig-Bora-Token": TOKEN}, probe)).status_code == (200 if shared else 401)
    assert (await call("GET", "/read", {"X-Sig-Bora-Token": reader}, probe)).status_code == 200
    denied = await call("GET", "/write", bearer(reader), probe)
    assert (denied.status_code, denied.json()) == (403, {"error": "scope_forbidden"})
    for headers in ({}, bearer(""), {"X-Sig-Bora-Token": ""}, {"X-Sig-Bora-Token": "토큰".encode()}):
        response = await call("GET", "/read", headers, probe)
        assert (response.status_code, response.json()) == UNAUTHORIZED


async def test_inactive_or_revoked_service_is_unauthorized(root: Path) -> None:
    inactive = token_with(root, active=False)
    assert (await call("GET", "/read", bearer(inactive), probe)).status_code == 401
    store = ExternalStore(root)
    revoked = store.register_service("limited")
    assert (await call("GET", "/read", bearer(revoked), probe)).status_code == 200
    store.revoke_token(store.list_services()[0]["service_id"])
    assert (await call("GET", "/read", bearer(revoked), probe)).status_code == 401


async def test_token_check_does_not_wait_for_batch_writing_db(root: Path) -> None:
    token = ExternalStore(root).register_service("probe-svc")
    batch = sqlite3.connect(root / "sigbora.sqlite3", isolation_level=None)
    batch.execute("BEGIN IMMEDIATE")
    try:
        assert (await call("GET", "/read", bearer(token), probe)).status_code == 200
    finally:
        batch.execute("ROLLBACK")
        batch.close()


async def test_service_token_does_not_open_admin_endpoints(root: Path) -> None:
    token = ExternalStore(root).register_service("probe-svc")
    for headers in (bearer(token), {"X-Admin-Token": token}, {"X-Sig-Bora-Token": token}):
        assert (await call("GET", "/api/external/services", headers)).status_code == 401
        assert (await call("POST", "/api/external/services", headers, json={"name": "x"})).status_code == 401


@pytest.mark.parametrize("headers", [bearer(TOKEN), {"X-Sig-Bora-Token": TOKEN}])
async def test_shared_token_opens_every_external_endpoint(headers: dict) -> None:
    # 빈 본문, 없는 종목, 없는 판정 파일은 인증을 통과한 뒤의 오류라 여기서 보지 않는다.
    denied = {"unauthorized", "forbidden", "scope_forbidden", "admin_not_configured", "muse_ingest_not_configured"}
    for (method, path), layer in ENDPOINT_LAYERS.items():
        if layer != "external":
            continue
        url = path.format(ticker="000010", code="000010", service_id="svc_none")
        response = await call(method, url, headers, json={} if method in ("POST", "PATCH") else None)
        assert response.json().get("error") not in denied, (method, path, response.text)
    me = await call("GET", "/api/external/services/me", headers)
    assert (me.status_code, me.json()["service_id"]) == (200, "svc_shared")


async def test_shared_token_does_not_replace_separate_admin_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIGNAL_API_ADMIN_TOKEN", "separate-admin")
    for headers in (bearer(TOKEN), {"X-Sig-Bora-Token": TOKEN}):
        assert (await call("GET", "/api/external/services", headers)).status_code == 401
