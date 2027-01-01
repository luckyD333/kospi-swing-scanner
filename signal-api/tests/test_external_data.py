"""외부 종목 조회: 저장 데이터만, 보유·투표 수 제외 (이슈 3)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import requests
from app.main import app
from httpx import ASGITransport, AsyncClient

ADMIN = "admin-token-for-test"
CODE = "005930"


@pytest.fixture(autouse=True)
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIGNAL_API_ADMIN_TOKEN", ADMIN)
    monkeypatch.delenv("SIGNAL_API_CACHE_ROOT", raising=False)

    def blocked(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("외부 호출 금지")

    monkeypatch.setattr(requests.sessions.Session, "request", blocked)
    data = tmp_path / "data"
    data.mkdir()
    (data / "judge_screen.json").write_text(json.dumps({
        "generated_at": "2026-12-31T09:00:00+09:00", "universe": {"count": 1},
        "algorithms": [], "failed": [],
        "stocks": [{
            "code": CODE, "name": "삼성전자", "market": "KOSPI", "price": 71200,
            "pct_change": 1.5, "score": 88, "stage": 3, "stage_name": "진입",
            "verdict": "매수", "matched": ["R1"], "unknown": [], "exclusions": [],
            "plan": {"entry": 70000, "stop": 67000, "target": 76000, "trade_allowed": True},
            "votes24": {"buy": 15, "sell": 5}, "masters": {"representative": "매수"},
            "base_date": "2026-12-31",
        }],
    }, ensure_ascii=False), encoding="utf-8")
    (data / "market_snapshot.json").write_text(json.dumps({
        "generated_at": "2026-12-31T09:00:00+09:00",
        "tickers": {CODE: {
            "ticker": CODE, "name": "삼성전자", "current_price": 71200, "change_pct": 1.5,
            "volume": 1000, "market_cap_krw": 400_000_000_000_000,
            "fundamentals": {"per": 12.3, "high_52w": 80000, "low_52w": 50000},
            "flow": {"foreign_ratio_pct": 55.1},
        }},
    }, ensure_ascii=False), encoding="utf-8")
    cache = tmp_path / ".cache" / "1D"
    cache.mkdir(parents=True)
    pd.DataFrame(
        {"open": [70000.0, 71000.0], "high": [71500.0, 72000.0],
         "low": [69500.0, 70500.0], "close": [71000.0, 71200.0],
         "volume": [900.0, 1000.0]},
        index=pd.to_datetime(["2026-12-30", "2026-12-31"]),
    ).to_parquet(cache / f"{CODE}.parquet")
    judge_cache = data / "judge_cache"
    judge_cache.mkdir()
    (judge_cache / f"{CODE}.json").write_text(json.dumps({
        "trend": {"fetched_at": "2026-12-31T09:00:00+09:00", "data": [
            {"bizdate": "20261231", "foreignerPureBuyQuant": "100",
             "organPureBuyQuant": "50", "individualPureBuyQuant": "-150",
             "foreignerHoldRatio": "55.10"},
        ]},
        "integration": {"fetched_at": "2026-12-31T09:00:00+09:00", "data": {
            "totalInfos": [{"code": "per", "value": "12.3"}, {"code": "pbr", "value": "1.4"}],
        }},
        "news": {"fetched_at": "2026-12-31T09:00:00+09:00", "data": [
            {"items": [{"title": "실적 발표", "body": "본문", "officeName": "연합뉴스",
                        "datetime": "202612310900"}]},
        ]},
        "disclosure": {"fetched_at": "2026-12-31T09:00:00+09:00", "data": [
            {"title": "주요사항보고서", "datetime": "2026-12-31T08:00:00+09:00"},
        ]},
    }, ensure_ascii=False), encoding="utf-8")
    return tmp_path


def client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _headers() -> dict[str, str]:
    async with client() as c:
        response = await c.post(
            "/api/external/services",
            json={"name": "Muse", "scopes": ["read"], "allowed_kinds": ["news"]},
            headers={"X-Admin-Token": ADMIN},
        )
    return {"Authorization": f"Bearer {response.json()['token']}"}


def _keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value).union(*(_keys(v) for v in value.values())) if value else set()
    if isinstance(value, list):
        return set().union(*(_keys(v) for v in value)) if value else set()
    return set()


async def test_stocks_list_and_search() -> None:
    headers = await _headers()
    async with client() as c:
        listed = await c.get("/api/external/stocks?market=KOSPI&q=삼성", headers=headers)
        denied = await c.get("/api/external/stocks")
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["ticker"] == CODE
    assert denied.status_code == 401


async def test_detail_excludes_votes_and_plan_prices() -> None:
    headers = await _headers()
    async with client() as c:
        response = await c.get(f"/api/external/stocks/{CODE}", headers=headers)
    body = response.json()
    assert response.status_code == 200
    assert body["judgment"]["buy_dominant"] is True
    assert not ({"buy", "sell", "entry", "stop", "target", "quantity", "balance"}
                & _keys(body))


async def test_candles_from_saved_parquet() -> None:
    headers = await _headers()
    async with client() as c:
        response = await c.get(
            f"/api/external/stocks/{CODE}/candles?timeframe=1D&limit=1", headers=headers,
        )
        missing = await c.get("/api/external/stocks/000010/candles", headers=headers)
    assert response.json()["bars"] == [{
        "date": "2026-12-31", "open": 71000, "high": 72000, "low": 70500,
        "close": 71200, "volume": 1000,
    }]
    assert missing.json()["bars"] == [] and missing.json()["missing"]


async def test_inputs_flow_financials_news_disclosure() -> None:
    headers = await _headers()
    async with client() as c:
        response = await c.get(f"/api/external/stocks/{CODE}/inputs", headers=headers)
    body = response.json()
    assert response.status_code == 200
    assert body["financials"]["per"] == 12.3
    assert body["news"][0]["title"] == "실적 발표"
    assert body["disclosures"][0]["title"] == "주요사항보고서"
    # 수급은 저장 캐시가 신선할 때만 채워지고, 아니면 missing 사유가 남는다.
    assert body["flow"] is not None or body["missing"]
