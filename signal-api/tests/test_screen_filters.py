"""스크리너 서버 조건 평가·프리셋·정렬 (이슈 5)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from app.main import app
from app.services import web_data
from app.services.judge_screen import evaluate, filter_stocks, is_qualified
from httpx import ASGITransport, AsyncClient

from tests.conftest import store_write

STOCKS: list[dict[str, Any]] = [
    {"code": "000001", "name": "가", "score": 90, "price": 10000, "pct_change": 2.0,
     "matched": ["R1", "P01"], "unknown": [],
     "masters": {"buy_dominant": True}, "votes24": {"buy_dominant": False}},
    {"code": "000002", "name": "나", "score": 70, "price": 5000, "pct_change": -1.0,
     "matched": ["P01"], "unknown": ["R1"],
     "masters": {"buy_dominant": False}, "votes24": {"buy_dominant": True}},
    {"code": "000003", "name": "다", "score": 50, "price": 30000, "pct_change": 5.0,
     "matched": ["P02"], "unknown": [],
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


def test_qualified_default_criterion() -> None:
    stocks = [
        {"code": "core-r1", "score": 40, "matched": ["R1"], "unknown": []},
        {"code": "core-r5", "score": None, "matched": ["R5"], "unknown": []},
        {"code": "core-r3", "score": 10, "matched": ["R3"], "unknown": []},
        {"code": "core-r4", "score": 10, "matched": ["R4"], "unknown": []},
        {"code": "score-60", "score": 60, "matched": [], "unknown": []},
        {"code": "score-59", "score": 59.9, "matched": ["P01"], "unknown": []},
        {"code": "s1-only", "score": 40, "matched": ["S1", "S6", "S7"], "unknown": []},
        {"code": "core-unknown", "score": 40, "matched": [], "unknown": ["R1"]},
        {"code": "no-score", "score": None, "matched": [], "unknown": []},
    ]
    assert [is_qualified(s) for s in stocks] == [True] * 5 + [False] * 4
    result = filter_stocks(stocks, qualified=True)
    assert set(_codes(result)) == {"core-r1", "core-r5", "core-r3", "core-r4", "score-60"}
    assert result["qualified_only"] is True and result["total"] == 9 and result["filtered"] == 5
    # 조건 검색(qualified 미적용)은 기준 미달 종목도 전체에서 찾는다.
    assert _codes(filter_stocks(stocks, ids=["S1"])) == ["s1-only"]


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
        "algorithms": [{"id": "R1"}, {"id": "P01"}, {"id": "P02"}], "failed": [],
        "stocks": [{**s, "plan": {"entry": 1, "stop": 1, "target": 1}} for s in STOCKS],
    }
    store_write(tmp_path, "judge_screen", body)
    return tmp_path


async def test_judge_screen_api_filtered_and_etag(data_dir: Path) -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        plain = await c.get("/api/judge-screen")
        qualified = await c.get("/api/judge-screen?view=list&qualified=true")
        qualified_full = await c.get("/api/judge-screen?qualified=true")
        qualified_false = await c.get("/api/judge-screen?qualified=false")
        invalid_only = await c.get("/api/judge-screen?view=list&qualified=true&a=INVALID")
        searched = await c.get("/api/judge-screen?view=list&qualified=true&a=P02")
        filtered = await c.get("/api/judge-screen?a=R1,P01&mode=and&sort=score")
        cached = await c.get(
            "/api/judge-screen?a=R1,P01&mode=and&sort=score",
            headers={"If-None-Match": filtered.headers["etag"]},
        )
    # 파라미터 없는 응답은 기존 계약 그대로다.
    assert [s["code"] for s in plain.json()["stocks"]] == ["000001", "000002", "000003"]
    assert "filtered" not in plain.json()
    # 기본 목록은 핵심 조합 충족 또는 점수 60 이상만이다.
    assert [s["code"] for s in qualified.json()["stocks"]] == ["000001", "000002"]
    assert qualified.json()["qualified_only"] is True
    assert [s["code"] for s in qualified_full.json()["stocks"]] == ["000001", "000002"]
    # qualified=false 단독은 기존 전체 응답 계약(본문·ETag)을 유지한다.
    assert qualified_false.content == plain.content
    assert qualified_false.headers["etag"] == plain.headers["etag"]
    # 유효하지 않은 조건 ID만 있으면 기본 제한으로 돌아간다.
    assert [s["code"] for s in invalid_only.json()["stocks"]] == ["000001", "000002"]
    # 조건을 선택한 검색은 qualified=true 가 붙어 있어도 전체 종목 대상이다.
    assert [s["code"] for s in searched.json()["stocks"]] == ["000003"]
    assert searched.json()["qualified_only"] is False
    assert [s["code"] for s in filtered.json()["stocks"]] == ["000001"]
    assert filtered.json()["unknown_count"] == 1
    assert filtered.headers["etag"] != plain.headers["etag"]
    assert cached.status_code == 304


async def test_qualified_search_with_invalid_and_valid_id(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    stocks = [
        {"code": "000001", "name": "가", "score": 90, "matched": ["R1"], "unknown": []},
        {"code": "000002", "name": "나", "score": 40, "matched": ["S1"], "unknown": []},
    ]
    store_write(tmp_path, "judge_screen", {
        "generated_at": "2026-12-31T15:30:00+09:00", "universe": {"count": 2},
        "algorithms": [{"id": "R1"}, {"id": "S1"}], "failed": [], "stocks": stocks,
    })
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        mixed = await c.get("/api/judge-screen?view=list&qualified=true&a=INVALID,S1")
    # 유효한 S1 검색은 기준 미달 종목도 전체에서 찾는다.
    assert [s["code"] for s in mixed.json()["stocks"]] == ["000002"]
    assert mixed.json()["qualified_only"] is False


@pytest.fixture
def search_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    # 공개 변환은 배치의 매수·매도 수로 buy_dominant를 계산한다.
    stocks = [
        {**STOCKS[0], "masters": {"buy": 7, "sell": 5}, "votes24": {"buy": 11, "sell": 13}},
        {**STOCKS[1], "score": 60, "matched": [], "unknown": [],
         "masters": {"buy": 5, "sell": 7}, "votes24": {"buy": 13, "sell": 11}},
        {**STOCKS[2], "score": 40, "matched": ["S1"],
         "masters": {"buy": 8, "sell": 4}, "votes24": {"buy": 15, "sell": 9}},
        {"code": "000004", "name": "라", "score": 40, "matched": [], "unknown": [],
         "masters": {"buy": 6, "sell": 6}, "votes24": {"buy": 12, "sell": 12}},
    ]
    store_write(tmp_path, "judge_screen", {
        "generated_at": "2026-12-31T15:30:00+09:00", "universe": {"count": len(stocks)},
        "algorithms": [{"id": "R1"}, {"id": "P01"}, {"id": "S1"}], "failed": [], "stocks": stocks,
    })

    def summaries(codes: list[str]) -> dict[str, Any]:
        return {code: {"code": code, "status": "valid" if code == "000003" else "invalid"} for code in codes}

    monkeypatch.setattr(web_data, "llm_summaries", summaries)


async def test_qualified_ai_pass_searches_all_stocks(search_data: None) -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        default = await c.get("/api/judge-screen?view=list&qualified=true")
        passed = await c.get("/api/judge-screen?view=list&qualified=true&ai_pass=true")
        s1 = await c.get("/api/judge-screen?view=list&qualified=true&a=S1")
    assert _codes(default.json()) == ["000001", "000002"]
    body = passed.json()
    assert body["qualified_only"] is False
    assert _codes(body) == ["000003"]
    assert body["stocks"][0]["llm"]["status"] == "valid"
    assert _codes(s1.json()) == ["000003"] and s1.json()["qualified_only"] is False


@pytest.mark.parametrize(("query", "expected"), [
    ("mode=or", ["000001", "000002"]),
    ("sort=price&direction=asc", ["000002", "000001"]),
])
async def test_qualified_mode_or_sort_keeps_default(
    search_data: None, query: str, expected: list[str],
) -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        response = await c.get(f"/api/judge-screen?view=list&qualified=true&{query}")
    body = response.json()
    assert body["qualified_only"] is True
    assert (body["total"], body["filtered"]) == (4, 2)
    assert _codes(body) == expected


@pytest.mark.parametrize("qualified", ["true", "false"])
async def test_qualified_alone_if_none_match(data_dir: Path, qualified: str) -> None:
    url = f"/api/judge-screen?qualified={qualified}"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        first = await c.get(url if qualified == "true" else "/api/judge-screen")
        assert first.status_code == 200
        cached = await c.get(url, headers={"If-None-Match": first.headers["etag"]})
    assert cached.status_code == 304
    assert cached.content == b""
    assert cached.headers["etag"] == first.headers["etag"]


@pytest.mark.parametrize(("preset", "expected"), [
    ("score", ["000001", "000002"]),
    ("masters", ["000001", "000003"]),
    ("votes24", ["000002", "000003"]),
])
async def test_qualified_preset_searches_all_stocks(
    search_data: None, preset: str, expected: list[str],
) -> None:
    url = f"/api/judge-screen?view=list&preset={preset}"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        plain = await c.get(url)
        qualified = await c.get(f"{url}&qualified=true")
    assert _codes(plain.json()) == expected
    body = qualified.json()
    assert body["qualified_only"] is False
    assert _codes(body) == expected
