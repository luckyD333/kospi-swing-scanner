"""스크리너 서버 조건 평가·프리셋·정렬 (이슈 5)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from app.main import app
from app.services.judge_screen import evaluate, filter_stocks
from httpx import ASGITransport, AsyncClient

STOCKS: list[dict[str, Any]] = [
    {"code": "000001", "name": "가", "score": 90, "price": 10000, "pct_change": 2.0,
     "matched": ["R1", "P01"], "unknown": [],
     "masters": {"buy_dominant": True}, "votes24": {"buy_dominant": False}},
    {"code": "000002", "name": "나", "score": 70, "price": 5000, "pct_change": -1.0,
     "matched": ["P01"], "unknown": ["R1"],
     "masters": {"buy_dominant": False}, "votes24": {"buy_dominant": True}},
    {"code": "000003", "name": "다", "score": 50, "price": 30000, "pct_change": 5.0,
     "matched": [], "unknown": [],
     "masters": {"buy_dominant": True}, "votes24": {"buy_dominant": True}},
]
LLM = {"000001": {"status": "valid", "confidence": 80.0},
       "000002": {"status": "valid", "confidence": 95.0}}


def _codes(result: dict[str, Any]) -> list[str]:
    return [s["code"] for s in result["stocks"]]


def test_conditions_and_or_and_unknown() -> None:
    assert evaluate(STOCKS[0], ["R1", "P01"], "and", None) is True
    assert evaluate(STOCKS[1], ["R1", "P01"], "and", None) is None  # 확인 불가
    assert evaluate(STOCKS[1], ["R1", "P01"], "or", None) is True
    result = filter_stocks(STOCKS, ids=["R1", "P01"], mode="and")
    assert _codes(result) == ["000001"] and result["unknown_count"] == 1


def test_preset_score_and_buy_dominant() -> None:
    assert _codes(filter_stocks(STOCKS, preset="score")) == ["000001", "000002"]
    assert _codes(filter_stocks(STOCKS, preset="masters")) == ["000001", "000003"]
    assert _codes(filter_stocks(STOCKS, preset="votes24")) == ["000002", "000003"]
    assert _codes(filter_stocks(STOCKS, min_score=80)) == ["000001"]


def test_sort_four_kinds_and_direction() -> None:
    assert _codes(filter_stocks(STOCKS, sort="score")) == ["000001", "000002", "000003"]
    assert _codes(filter_stocks(STOCKS, sort="price", descending=False)) == [
        "000002", "000001", "000003",
    ]
    assert _codes(filter_stocks(STOCKS, sort="pct_change")) == ["000003", "000001", "000002"]
    assert _codes(filter_stocks(STOCKS, sort="ai", llm=LLM)) == ["000002", "000001", "000003"]
    assert _codes(filter_stocks(STOCKS, ai_pass=True, llm=LLM)) == ["000001", "000002"]


@pytest.fixture()
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    body = {
        "generated_at": "2026-12-31T15:30:00+09:00", "universe": {"count": 3},
        "algorithms": [{"id": "R1"}, {"id": "P01"}], "failed": [],
        "stocks": [{**s, "plan": {"entry": 1, "stop": 1, "target": 1}} for s in STOCKS],
    }
    (tmp_path / "judge_screen.json").write_text(json.dumps(body, ensure_ascii=False))
    return tmp_path


async def test_judge_screen_api_filtered_and_etag(data_dir: Path) -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        plain = await c.get("/api/judge-screen")
        filtered = await c.get("/api/judge-screen?a=R1,P01&mode=and&sort=score")
        cached = await c.get(
            "/api/judge-screen?a=R1,P01&mode=and&sort=score",
            headers={"If-None-Match": filtered.headers["etag"]},
        )
    # 파라미터 없는 응답은 기존 계약 그대로다.
    assert [s["code"] for s in plain.json()["stocks"]] == ["000001", "000002", "000003"]
    assert "filtered" not in plain.json()
    assert [s["code"] for s in filtered.json()["stocks"]] == ["000001"]
    assert filtered.json()["unknown_count"] == 1
    assert filtered.headers["etag"] != plain.headers["etag"]
    assert cached.status_code == 304
