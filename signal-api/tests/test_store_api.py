"""signal-api 수신·조회가 SQLite와 호환 파일 이중 기록을 실제로 쓰는지 확인한다."""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import app.api.market as market_module
import app.api.signals as signals_module
import pytest
from app.main import app
from app.services.market_loader import MarketLoader
from app.services.signal_loader import SignalLoader
from httpx import ASGITransport, AsyncClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from core.store import Store
from tests.llm_helpers import CODE, TOKEN, judgment, set_now

SCREEN = {
    "schema_version": "1.0",
    "generated_at": "2026-12-28T16:45:00+09:00",
    "universe": {"count": 1},
    "algorithms": [],
    "stocks": [{"code": CODE, "name": "가나", "score": 80}],
    "failed": [],
}


@pytest.fixture(autouse=True)
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv("MUSE_DATA_DIR", raising=False)
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SIG_BORA_INGEST_TOKEN", TOKEN)
    return tmp_path


async def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def _count(data_dir: Path, table: str) -> int:
    conn = sqlite3.connect(data_dir / "sigbora.sqlite3")
    try:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    finally:
        conn.close()


async def test_judge_screen_DB만으로_조회(data_dir: Path) -> None:
    store = Store(data_dir)
    store.write("judge_screen", SCREEN, indent=None)
    store.compat_path("judge_screen").unlink()
    async with await _client() as client:
        response = await client.get("/api/judge-screen")
    assert response.status_code == 200
    body = response.json()
    assert [a["id"] for a in body.pop("algorithms")] == ["S1", "S6", "S7"]
    assert body["stocks"][0].pop("unknown") == ["S1", "S6", "S7"]
    assert {**body, "algorithms": []} == {**SCREEN, "status": "ok"}
    assert response.headers["etag"]


_EMPTY_SCREEN = {
    "status": "empty", "generated_at": None, "universe": None,
    "algorithms": [], "stocks": [], "failed": [],
}

SIGNALS = {"schema_version": "2.0", "generated_at": "2026-12-28T16:45:00+09:00", "signals": []}


def _seed(data_dir: Path) -> None:
    store = Store(data_dir)
    store.write("judge_screen", SCREEN, indent=None)
    store.write("signals", SIGNALS, indent=None)


async def _query(data_dir: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[int, dict, int, dict]:
    monkeypatch.setattr(signals_module, "_loader", SignalLoader(data_dir / "signals.json"))
    async with await _client() as client:
        screen = await client.get("/api/judge-screen")
        signals = await client.get("/api/signals")
    return screen.status_code, screen.json(), signals.status_code, signals.json()


async def test_DB가_없으면_호환_파일이_남아도_자료_없음(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed(data_dir)
    db = Store(data_dir).db_path
    assert (await _query(data_dir, monkeypatch))[0::2] == (200, 200)
    db.unlink()
    assert (data_dir / "judge_screen.json").exists() and (data_dir / "signals.json").exists()
    screen_status, screen_body, signal_status, signal_body = await _query(data_dir, monkeypatch)
    assert (screen_status, screen_body) == (200, _EMPTY_SCREEN)
    assert (signal_status, signal_body["detail"]["error"]) == (503, "signals_not_generated")
    assert not db.exists(), "조회가 DB 파일을 만들지 않는다"


async def test_빈_DB는_자료_없음과_같다(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed(data_dir)
    db = Store(data_dir).db_path
    db.unlink()
    db.touch()
    screen_status, screen_body, signal_status, signal_body = await _query(data_dir, monkeypatch)
    assert (screen_status, screen_body) == (200, _EMPTY_SCREEN)
    assert (signal_status, signal_body["detail"]["error"]) == (503, "signals_not_generated")
    assert db.stat().st_size == 0, "조회가 빈 DB에 스키마를 쓰지 않는다"


MARKET = {
    "generated_at": "2026-12-28T16:45:00+09:00",
    "source": {"collected_at": "2026-12-28T16:45:00+09:00"},
    "market_indices": {"kospi": {"value": 4000.0, "change_pct": 0.1}},
    "tickers": {},
}


async def test_시장_스냅샷은_다른_호환_파일이_남아도_DB_값으로_응답(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = Store(data_dir)
    store.write("market_snapshot", MARKET, indent=None)
    store.compat_path("market_snapshot").write_text(
        json.dumps({**MARKET, "market_indices": {"kospi": {"value": 1.0, "change_pct": -9.9}}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(market_module, "_loader", MarketLoader(data_dir / "market_snapshot.json"))
    async with await _client() as client:
        response = await client.get("/api/market")
    assert response.status_code == 200
    assert response.json() == {"market_indices": MARKET["market_indices"]}


async def test_llm_판정_수신이_DB와_파일에_함께(
    data_dir: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    set_now(monkeypatch, "2026-12-28T16:45:00+09:00")
    async with await _client() as client:
        posted = await client.post(
            "/api/llm-judgments", json=judgment(), headers={"X-Sig-Bora-Token": TOKEN},
        )
        assert posted.status_code == 201
        assert _count(data_dir, "llm_judgments") == 1
        assert _count(data_dir, "llm_latest") == 1
        history_file = data_dir / "llm_judgments" / f"{CODE}.json"
        assert json.loads(history_file.read_text())["history"][0]["judgment"]["id"] == f"u-{CODE}"
        # 호환 파일을 지워도 DB에서 같은 대표 판정을 준다.
        history_file.unlink()
        (data_dir / "llm_judgments" / "latest" / f"{CODE}.json").unlink()
        summary = await client.get(f"/api/llm-judgments/summary?codes={CODE}")
    assert summary.status_code == 200
    assert summary.json()["judgments"][0]["code"] == CODE
    assert summary.json()["unavailable"] == []


async def test_muse_market_수신이_DB와_파일에_함께(data_dir: Path) -> None:
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    generated = datetime.now(ZoneInfo("Asia/Seoul")) - timedelta(hours=1)
    payload = {
        "generated_at": generated.isoformat(timespec="seconds"),
        "source": "muse",
        "kind": "premarket",
        "title": "시황",
        "body_markdown": "본문",
        "news_items": [],
    }
    async with await _client() as client:
        posted = await client.post(
            "/api/muse-market", json=payload, headers={"X-Sig-Bora-Token": TOKEN},
        )
        assert posted.status_code == 200
        assert _count(data_dir, "muse_market") == 1
        (data_dir / "muse_market.json").unlink()
        response = await client.get("/api/muse-market")
    assert response.status_code == 200
    assert response.json()["latest"]["title"] == "시황"
