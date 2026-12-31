"""홈 카탈로그 서버 필터·정렬: 기존 프론트 결과와 같은 순서 (이슈 5)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from app.main import app
from app.services.catalog import build_catalog, filter_catalog
from httpx import ASGITransport, AsyncClient


def _signal(code: str, name: str, *, rank: int, strength: float, price: float,
            decision: float | None = None, regret: float | None = None,
            status: str = "VALID", pool: str = "STOCK", product: str | None = None):
    return {
        "ticker": code, "name": name,
        "strategy": {"id": "strategy_one_d_v2", "label": "S1", "timeframe": "1D"},
        "live_quote": {"current_price": price, "change_pct": 1.0},
        "ranking": {"rank": rank, "signal_strength": strength,
                    "decision": {"final_score": decision, "regret_score": regret}},
        "signal_status": status, "pool": pool, "product_type": product,
        "trade_plan": {"derived": {"reward_1_pct": 5.0}},
    }


SIGNALS = {"generated_at": "2026-12-31T15:30:00+09:00", "signals": [
    _signal("000001", "가", rank=2, strength=80, price=10000, decision=90, regret=70),
    _signal("000002", "나", rank=1, strength=60, price=5000),
    _signal("000003", "다", rank=3, strength=99, price=3000, status="TARGET_REACHED"),
    _signal("000004", "라ETF", rank=4, strength=70, price=20000,
            pool="ETN_ETF", product="ETF"),
]}
MUSE = {"latest": {"generated_at": "2026-12-31T15:30:00+09:00", "picks": [
    {"code": "000002", "name": "나", "price": 5000, "pct_change": 1.0,
     "score": 85, "stage": "진입", "rank": 1},
    {"code": "000005", "name": "마", "price": 7000, "pct_change": 2.0,
     "score": 80, "stage": "관심", "rank": 2},
]}}
SCREEN = {"generated_at": "2026-12-31T15:30:00+09:00", "status": "ok", "stocks": [
    {"code": "000005", "name": "마", "price": 7000, "pct_change": 2.0, "score": 75,
     "stage": 2, "stage_name": "준비", "verdict": "관심", "exclusions": [],
     "plan": {"trade_allowed": True}},
    {"code": "000006", "name": "바", "price": 9000, "pct_change": 0.5, "score": 95,
     "stage": 3, "stage_name": "진입", "verdict": "매수", "exclusions": ["과열"],
     "plan": {"trade_allowed": False}},
    {"code": "000007", "name": "사", "price": 11000, "pct_change": 0.1, "score": 60,
     "stage": 1, "stage_name": "관심", "verdict": "관망", "exclusions": [],
     "plan": {"trade_allowed": True}},
]}
LLM = {"000001": {"status": "valid", "confidence": 88.0},
       "000005": {"status": "valid", "confidence": 70.0}}


def _catalog() -> dict[str, Any]:
    return build_catalog(SIGNALS, MUSE, SCREEN, LLM)


def _codes(result: dict[str, Any]) -> list[str]:
    return [item["ticker"] for item in result["items"]]


def test_join_merges_sources_and_hides_target_reached() -> None:
    catalog = _catalog()
    codes = [item["ticker"] for item in catalog["items"]]
    # 전략(가·나·라) + AI(마) 병합, 목표 도달(다)·차단 스크리너(바)·70점 미만(사) 제외
    assert codes == ["000001", "000002", "000004", "000005"]
    merged = next(i for i in catalog["items"] if i["ticker"] == "000002")
    assert merged["sources"] == ["전략 신호", "AI 추천"]
    assert [i["ticker"] for i in catalog["hidden_items"]] == ["000003"]


def test_visibility_blocked_and_expired_filters() -> None:
    catalog = _catalog()
    assert _codes(filter_catalog(catalog, target_reached=True)) == ["000003"]
    assert _codes(filter_catalog(catalog, expired=True)) == ["000003"]
    # 차단 종목은 홈에 없고, 제외 사유 있는 스크리너 종목도 70점 이상만 들어온다
    assert filter_catalog(catalog, blocked=True)["items"] == []


def test_filters_source_asset_ai_score() -> None:
    catalog = _catalog()
    assert _codes(filter_catalog(catalog, source="ai")) == ["000002", "000005"]
    assert _codes(filter_catalog(catalog, asset="ETF")) == ["000004"]
    assert _codes(filter_catalog(catalog, asset="stock")) == ["000001", "000002", "000005"]
    assert _codes(filter_catalog(catalog, ai_pass=True)) == ["000001", "000005"]
    assert _codes(filter_catalog(catalog, source="ai", min_score=82)) == ["000002"]


def test_ranking_composite_and_confidence() -> None:
    catalog = _catalog()
    # 추천순: 가(종합 81.5) > 라(신호 70) > 나(60) > 마(값 없음, AI 출처)
    assert _codes(filter_catalog(catalog, sort="composite")) == [
        "000001", "000004", "000002", "000005",
    ]
    assert _codes(filter_catalog(catalog, sort="ai"))[:2] == ["000001", "000005"]


def test_sorting_signal_decision_opportunity_price() -> None:
    catalog = _catalog()
    assert _codes(filter_catalog(catalog, sort="signal"))[0] == "000001"
    assert _codes(filter_catalog(catalog, sort="decision"))[0] == "000001"
    assert _codes(filter_catalog(catalog, sort="opportunity"))[0] == "000001"
    assert _codes(filter_catalog(catalog, sort="price")) == [
        "000002", "000005", "000001", "000004",
    ]


@pytest.fixture()
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    (tmp_path / "signals.json").write_text(json.dumps(SIGNALS, ensure_ascii=False))
    (tmp_path / "muse_results.json").write_text(json.dumps(
        {"history": [{**MUSE["latest"], "picks": [
            {**pick, "entry": 1, "stop": 1, "target": 1} for pick in MUSE["latest"]["picks"]
        ]}]}, ensure_ascii=False))
    (tmp_path / "judge_screen.json").write_text(json.dumps(
        {**SCREEN, "universe": {"count": 3}, "algorithms": [], "failed": []},
        ensure_ascii=False))
    return tmp_path


async def test_catalog_api_default_and_filtered(data_dir: Path) -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        default = await c.get("/api/catalog")
        filtered = await c.get("/api/catalog?source=ai&sort=price")
    assert default.status_code == 200
    assert default.json()["total"] == 4
    assert [i["ticker"] for i in filtered.json()["items"]] == ["000002", "000005"]
    assert filtered.json()["available_sources"]
