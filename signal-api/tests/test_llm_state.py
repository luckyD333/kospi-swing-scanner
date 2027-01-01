"""LLM 입력용 원시 상태 조회: 토큰 인증, 저장된 파일만 사용, 읽기 전용."""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import requests
from app.main import app
from httpx import ASGITransport, AsyncClient, Response

from tests.conftest import store_write

TOKEN = "test-token"
CODE = "000010"
NOW = "2026-12-28T16:45:00+09:00"
SAVED = "2026-12-28T16:20:00+09:00"


@pytest.fixture(autouse=True)
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(NOW).astimezone(tz)

    def blocked(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("외부 호출 금지")

    monkeypatch.setattr("app.api.llm_state.datetime", FixedClock)
    monkeypatch.setattr(requests.sessions.Session, "request", blocked)
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("SIGNAL_API_CACHE_ROOT", raising=False)
    monkeypatch.setenv("SIG_BORA_INGEST_TOKEN", TOKEN)
    (tmp_path / "data").mkdir()
    store_write(tmp_path / "data", "judge_screen", {
        "generated_at": SAVED, "failed": [],
        "stocks": [{
            "code": CODE, "name": "가나", "market": "KOSPI", "price": 10000, "pct_change": 1.2,
            "volume_rank": 12, "market_cap_rank": 34, "score": 88, "verdict": "매수",
            "plan": {"entry": 10000, "stop": 9500, "target": 11000, "rr": 2.0},
            "votes24": {"buy": 15}, "supports": [{"price": 9700, "strength": 12}], "resistances": [],
            "breakout_line": None,
        }],
    })
    _save_bar(tmp_path / ".cache", 10000.0)
    return tmp_path


def _save_bar(cache_root: Path, close: float) -> None:
    path = cache_root / "1D" / f"{CODE}.parquet"
    path.parent.mkdir(parents=True)
    pd.DataFrame(
        {"open": 9900.0, "high": 10100.0, "low": 9800.0, "close": close, "volume": 1234.0},
        index=pd.to_datetime(["2026-12-28"]),
    ).to_parquet(path)


async def _get(code: str = CODE, token: str | None = TOKEN) -> Response:
    headers = {} if token is None else {"X-Sig-Bora-Token": token}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.get(f"/api/llm-state/{code}", headers=headers)


def _keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value).union(*(_keys(child) for child in value.values()))
    if isinstance(value, list):
        return set().union(*(_keys(child) for child in value))
    return set()


def _files(root: Path) -> dict[Path, tuple[int, int]]:
    """남아 있는 파일의 크기와 수정 시각. SQLite 가 조회 중 잠깐 만들었다 지우는
    -shm, -wal 은 남지 않으므로 여기서 걸러지지 않고, 남으면 새 항목으로 잡힌다."""
    return {path: (path.stat().st_size, path.stat().st_mtime_ns) for path in root.rglob("*") if path.is_file()}


async def test_returns_raw_state_from_saved_files(root: Path) -> None:
    before = _files(root)
    response = await _get()
    state = response.json()
    assert (response.status_code, response.headers["cache-control"]) == (200, "no-store")
    assert state["generated_at"] == NOW
    assert state["stock"]["quote"] == {"price": 10000, "change_pct": 1.2, "as_of": SAVED}
    assert state["stock"]["levels"]["supports"] == [9700]
    assert state["stock"]["candles"]["bars"][-1]["close"] == 10000
    assert "stock.news" in {item["field"] for item in state["missing"]}
    assert not _keys(state) & {"score", "verdict", "plan", "stop", "target", "rr", "votes24"}
    assert _files(root) == before, "파일을 만들거나 바꾸지 않는다"


async def test_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    for token in (None, "wrong"):
        response = await _get(token=token)
        assert (response.status_code, response.json()) == (401, {"error": "unauthorized"})
    monkeypatch.delenv("SIG_BORA_INGEST_TOKEN")
    assert (await _get()).status_code == 503


@pytest.mark.parametrize("code", ["12345", "0000100", "00-010"])
async def test_invalid_ticker(code: str) -> None:
    response = await _get(code)
    assert (response.status_code, response.json()) == (422, {"error": "invalid_ticker"})
    assert (await _get(code, token=None)).status_code == 401


async def test_unknown_stock_reports_missing() -> None:
    state = (await _get("999999")).json()
    assert state["stock"] == {"code": "999999"}
    assert {"stock.quote", "stock.candles"} <= {item["field"] for item in state["missing"]}


async def _get_timeframe(timeframe: str) -> Response:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.get(
            f"/api/llm-state/{CODE}", params={"timeframe": timeframe}, headers={"X-Sig-Bora-Token": TOKEN},
        )


async def test_ten_minute_timeframe(root: Path) -> None:
    """P1-11"""
    index = pd.date_range("2026-12-28 09:00", periods=25, freq="min")
    path = root / ".cache" / "1m" / f"{CODE}.parquet"
    path.parent.mkdir()
    pd.DataFrame(
        {"open": 100.0, "high": 110.0, "low": 90.0, "close": 100.0, "volume": [10.0 * i for i in range(1, 26)]},
        index=index,
    ).to_parquet(path)
    saved_at = datetime.fromisoformat("2026-12-28T09:24:30+09:00").timestamp()
    os.utime(path, (saved_at, saved_at))
    state = (await _get_timeframe("10m")).json()
    candles = state["stock"]["candles"]
    assert (candles["timeframe"], candles["collected_at"]) == ("10m", "2026-12-28T09:24:30+09:00")
    assert [(bar["start"][11:16], bar["volume"], bar["confirmed"]) for bar in candles["bars"]] == [
        ("09:00", 100, True), ("09:10", 100, True), ("09:20", 50, False),
    ]
    assert {"field": "stock.candles", "reason": "10분봉 60개 중 3개만 있음"} in state["missing"]


async def test_timeframe_defaults_to_daily_and_rejects_others() -> None:
    """P1-11"""
    assert (await _get()).json()["stock"]["candles"]["timeframe"] == "1D"
    response = await _get_timeframe("5m")
    assert (response.status_code, response.json()) == (422, {"error": "invalid_timeframe"})


async def test_cache_root_can_be_set(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _save_bar(root / "other", 10050.0)
    monkeypatch.setenv("SIGNAL_API_CACHE_ROOT", str(root / "other"))
    assert (await _get()).json()["stock"]["candles"]["bars"][-1]["close"] == 10050
