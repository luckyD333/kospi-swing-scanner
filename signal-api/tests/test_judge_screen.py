from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from app.main import app
from httpx import ASGITransport, AsyncClient, Response

from tests.conftest import store_damage, store_payload, store_write

BODY: dict[str, Any] = {
    "schema_version": "1.0",
    "generated_at": "2026-12-28T16:45:00+09:00",
    "universe": {"count": 1},
    "algorithms": [{"id": "R1", "matched_count": 1}],
    "stocks": [{"code": "000010", "name": "가나", "score": None, "matched": ["R1"]}],
    "failed": [],
}


@pytest.fixture(autouse=True)
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    return tmp_path


async def _get() -> Response:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.get("/api/judge-screen")


async def test_returns_stored_contents(data_dir: Path) -> None:
    store_write(data_dir, "judge_screen", BODY)
    response = await _get()
    assert response.status_code == 200
    assert response.json() == {**BODY, "status": "ok"}
    assert response.headers["cache-control"] == "no-cache"


async def test_returns_empty_status_when_missing() -> None:
    response = await _get()
    assert response.status_code == 200
    assert response.json() == {
        "status": "empty", "generated_at": None, "universe": None, "algorithms": [], "stocks": [], "failed": [],
    }
    assert response.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize("content", [
    b"", b"{", b"[]", b"null", b"\xff\xfe", b"[" * 100_000,
    json.dumps({k: v for k, v in BODY.items() if k != "stocks"}).encode(),
    json.dumps({**BODY, "stocks": {}}).encode(),
    json.dumps({**BODY, "universe": {"count": float("nan")}}).encode(),
    json.dumps(BODY).replace('"score": null', '"score": 1e400').encode(),
    json.dumps(BODY).replace('"score": null', '"score": -1e400').encode(),
    json.dumps({**BODY, "failed": [{"name": "\ud800"}]}).encode(),
], ids=[
    "빈 파일", "잘림", "배열", "null", "인코딩", "깊은 중첩", "필드 누락", "타입 오류", "NaN",
    "overflow", "음수 overflow", "짝 없는 surrogate",
])
async def test_returns_503_when_malformed(data_dir: Path, content: bytes) -> None:
    store_write(data_dir, "judge_screen", BODY)
    store_damage(data_dir, "judge_screen", content)
    response = await _get()
    assert response.status_code == 503
    assert response.json() == {"error": "judge_screen_malformed"}
    assert response.headers["cache-control"] == "no-cache"
    assert store_payload(data_dir, "judge_screen") == content


async def test_returns_503_when_db_broken(data_dir: Path) -> None:
    """DB 파일 자체가 깨져도 호환 파일이 손상됐을 때와 같은 상태 코드다."""
    db = store_write(data_dir, "judge_screen", BODY).with_name("sigbora.sqlite3")
    db.write_bytes(b"not a database" * 100)
    (data_dir / "judge_screen.json").unlink()
    response = await _get()
    assert response.status_code == 503
    assert response.json() == {"error": "judge_screen_malformed"}


async def test_revalidate_snapshot(data_dir: Path) -> None:
    store_write(data_dir, "judge_screen", BODY)
    tag = (await _get()).headers["etag"]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        headers = {"If-None-Match": tag}
        same = await client.get("/api/judge-screen", headers=headers)
        assert same.status_code == 304 and same.content == b""
        store_write(data_dir, "judge_screen", {**BODY, "stocks": []})
        updated = await client.get("/api/judge-screen", headers=headers)
        assert updated.headers["etag"] != tag and updated.json()["stocks"] == []
        store_damage(data_dir, "judge_screen", "invalid")
        assert (await client.get("/api/judge-screen", headers=headers)).status_code == 503
