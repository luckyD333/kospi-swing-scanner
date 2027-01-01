"""최종 가격이 없는 종목은 종목을 고른 출처의 가격을 출처 이름과 함께 보여 준다."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from app.main import app
from app.models.muse import KST
from fastapi.testclient import TestClient

from .conftest import store_write
from .llm_helpers import FILTER, PRICE, TOKEN, judgment

PICK, SIGNAL, SCREEN, NONE, BROKEN = "000010", "000020", "000030", "000040", "000050"
client = TestClient(app)
HEADERS = {"X-Sig-Bora-Token": TOKEN}


def _plan(entry: int, target: str = "target") -> dict[str, int]:
    return {"entry": entry, "stop": entry - 100, target: entry + 200}


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """배치 문서와 외부에서 받은 값은 운영처럼 서로 다른 폴더에 둔다."""
    batch, received = tmp_path / "batch", tmp_path / "received"
    batch.mkdir()
    received.mkdir()
    monkeypatch.delenv("SIGBORA_DB_PATH", raising=False)
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(batch))
    monkeypatch.setenv("MUSE_DATA_DIR", str(received))
    monkeypatch.setenv("SIG_BORA_INGEST_TOKEN", TOKEN)
    now = datetime.now(KST)
    codes = {PICK: _plan(3000), SIGNAL: _plan(3000), SCREEN: _plan(3000), NONE: None, BROKEN: _plan(50)}
    store_write(batch, "judge_screen", {
        "generated_at": now.isoformat(), "universe": {}, "algorithms": [], "failed": [],
        "stocks": [{"code": code, "name": code, "score": 80, "plan": plan, "exclusions": []}
                   for code, plan in codes.items()],
    })
    store_write(batch, "signals", {"generated_at": now.isoformat(), "signals": [
        {"ticker": SIGNAL, "signal_status": "STALE", "ranking": {"rank": 1}, "trade_plan": _plan(1000, "target_1")},
        {"ticker": SIGNAL, "ranking": {"rank": 3}, "trade_plan": _plan(1500, "target_1")},
        {"ticker": SIGNAL, "ranking": {"rank": 2}, "trade_plan": _plan(2000, "target_1")},
        {"ticker": PICK, "ranking": {"rank": 4}, "trade_plan": _plan(2000, "target_1")},
    ]})
    pick = {"rank": 1, "code": PICK, "name": "가나", "score": 82.5, "win_prob": 45, "reason": "거래량 증가",
            **_plan(1000)}
    body = {"generated_at": (now - timedelta(minutes=5)).isoformat(), "picks": [pick]}
    assert client.post("/api/muse-results", json=body, headers=HEADERS).status_code == 201
    return received


def _summary(code: str) -> dict[str, Any]:
    row, = client.get(f"/api/llm-judgments/summary?codes={code}").json()["judgments"]
    return row


def _clear_values(data: Path) -> None:
    import sqlite3

    with sqlite3.connect(data / "sigbora.sqlite3") as conn:
        conn.execute("DELETE FROM ticker_values")


@pytest.mark.parametrize(("code", "entry", "source"), [
    (PICK, 1000, "recommendation"), (SIGNAL, 2000, "strategy"), (SCREEN, 3000, "screener"), (NONE, None, None),
    (BROKEN, None, None),
], ids=["추천 우선", "진행 중인 높은 순위 신호", "스크리너", "가격 없음", "순서가 틀린 가격"])
def test_source_price_fills_missing_final_price(data: Path, code: str, entry: int | None, source: str | None) -> None:
    _clear_values(data)
    row = _summary(code)
    assert (row["status"], row["entry"], row["price_source"]) == ("pending", entry, source)
    listed = {stock["code"]: stock["llm"] for stock in client.get("/api/judge-screen?view=list").json()["stocks"]}
    assert listed[code] == row
    main = client.get(f"/api/llm-judgments/{code}").json().get("representative")
    if entry is None:
        assert main is None
    else:
        assert (main["status"], main["prices"]["entry"], main["price_source"]) == ("pending", entry, source)


def _judge(code: str, **changes: Any) -> None:
    now = datetime.now(KST)
    payload = judgment(code, judged_at=now.isoformat(), expires_at=(now + timedelta(hours=1)).isoformat(), **changes)
    result, = client.post("/api/llm-judgments/batch", json={"judgments": [payload]}, headers=HEADERS).json()["results"]
    assert result["status"] == "stored"


def test_rejected_judgment_without_price_shows_source_price() -> None:
    _judge(SIGNAL, filter={**FILTER, "passed": False, "win_prob": 30}, price=None)
    row = _summary(SIGNAL)
    assert (row["status"], row["confidence"], row["entry"], row["price_source"]) == ("excluded", 30, 2000, "strategy")
    _judge(SIGNAL, id="priced", filter={**FILTER, "passed": False, "win_prob": 30}, price=PRICE)
    row = _summary(SIGNAL)
    assert (row["status"], row["price_confidence"], row["entry"], row["price_source"]) == ("excluded", 55, 10000, "final")


def test_prices_cleared_by_old_rule_come_back(data: Path) -> None:
    """탈락하면 가격을 비우던 때에 저장한 최종 값도 판정 이력에 가격이 있으면 보여 준다."""
    import sqlite3

    _judge(NONE, price={**PRICE, "win_prob": 40})
    with sqlite3.connect(data / "sigbora.sqlite3") as conn:
        conn.execute("UPDATE ticker_values SET entry = NULL, stop = NULL, target = NULL")
    row = _summary(NONE)
    assert (row["status"], row["price_confidence"], row["entry"], row["price_source"]) == ("skip", 40, 10000, "final")


def test_home_includes_recommendation_from_received_folder() -> None:
    items = client.get("/api/catalog").json()["items"]
    sources = {item["ticker"]: item["sources"] for item in items}
    assert "AI 추천" in sources[PICK], json.dumps(sources, ensure_ascii=False)
