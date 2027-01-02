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
    body = response.json()
    assert body["stocks"][0].pop("unknown") == ["S1", "S6", "S7"]
    assert all(a["unknown_count"] == 1 and not a["computable"] for a in body["algorithms"][-3:])
    del body["algorithms"][-3:]
    assert body == {**BODY, "algorithms": [{"id": "R1", "matched_count": 1, "isCore": True, "axis": "trend"}], "status": "ok"}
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


async def test_scan_core_filters_and_cache(data_dir: Path) -> None:
    stocks = [
        {**BODY["stocks"][0], "base_date": "2026-12-28"},
        {"code": "000020", "matched": [], "base_date": "2026-12-24", "intraday_excluded": True},
        {"code": "000030", "matched": [], "base_date": "2026-12-24"},
    ]
    store_write(data_dir, "judge_screen", {**BODY, "stocks": stocks})
    before = await _get()
    scan = {"target_date": "2026-12-28", "signals": [
        {"ticker": "000010", "strategy": {"id": strategy}}
        for strategy in ("strategy_one_1h_v2_r2", "strategy_six_channel_grid", "strategy_six_channel_grid_w")
    ] + [{"ticker": "000020", "strategy": {"id": "strategy_seven_cfi"}}]}
    store_write(data_dir, "signals", scan)
    response = await _get()
    assert response.headers["etag"] != before.headers["etag"]
    body = response.json()
    assert {a["id"]: a["matched_count"] for a in body["algorithms"]} == {"R1": 1, "S1": 1, "S6": 1, "S7": 1}
    assert body["stocks"][2]["unknown"] == ["S1", "S6", "S7"]
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        both = await client.get("/api/judge-screen?a=R1,S6")
        assert [s["code"] for s in both.json()["stocks"]] == ["000010"]
        either = await client.get("/api/judge-screen?a=S1,S7&mode=or")
        assert {s["code"] for s in either.json()["stocks"]} == {"000010", "000020"}
        assert either.json()["unknown_count"] == 1


async def test_holiday_scan_matches_last_session_only(data_dir: Path) -> None:
    store_write(data_dir, "judge_screen", {**BODY, "generated_at": "2027-01-01T21:10:00+09:00", "stocks": [
        {**BODY["stocks"][0], "base_date": "2026-12-30"},
        {"code": "000020", "base_date": "2026-12-29", "intraday_excluded": True, "matched": []},
    ]})
    store_write(data_dir, "signals", {"target_date": "2027-01-01", "signals": [
        {"ticker": "000010", "strategy": {"id": "strategy_six_channel_grid"}},
    ]})
    current, old = (await _get()).json()["stocks"]
    assert current["matched"] == ["S6", "R1"]
    assert old["unknown"] == ["S1", "S6", "S7"]
