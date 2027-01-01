"""스크리너의 거르기와 정렬이 이전 브라우저 계산과 같은지, 목록용 보기(view=list)의 항목과 크기.

screen_order.json 은 서버로 옮기기 전(커밋 cbe6577) signal-web/src/lib/judge-screen.ts 의 parseSelection,
evaluate, compareStocks 에 아래 screen 자료의 전체 응답과 LLM 요약 응답을 넣어 얻은 결과다.
값은 [확인 불가 종목 수, 순서대로 나열한 종목 번호] 이고, 종목 번호는 저장된 목록에서의 위치다.
"""
from __future__ import annotations

import json
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from random import Random
from typing import Any

import pytest
from app.main import app
from app.models.muse import KST
from app.services import web_data
from core.store import StoreError, connect, db_path
from core.store.ticker_values import TickerValues, fill_values
from fastapi.testclient import TestClient

from .conftest import store_damage, store_write

EXPECTED: dict[str, list[Any]] = json.loads(Path(__file__).with_name("screen_order.json").read_text())
COMMON = ["R1", "R5", "R3", "R4", "P01", "P02"]  # 여러 개를 함께 골라도 결과가 남게 자주 충족시킨다
IDS = [*COMMON, *(f"P{n:02}" for n in range(3, 24)), *(f"K{n:02}" for n in range(1, 51))]
DETAIL_ONLY = {
    "judges", "checklist", "supports", "resistances", "core_parts", "exclusions", "missing_inputs", "unknown",
    "plan_reason", "breakout_line", "votes24",
}
client = TestClient(app, raise_server_exceptions=False)


def _code(index: int) -> str:
    return f"{index:05}A"


def _stock(index: int, rng: Random) -> dict[str, Any]:
    def pick(*values: Any) -> Any:
        return values[int(rng.random() * len(values))]

    states = {id_: rng.random() for id_ in IDS}
    limits = {id_: (0.5, 0.7) if id_ in COMMON else (0.06, 0.1) for id_ in IDS}
    votes = {"buy": pick(3, 5, 7), "neutral": 1, "sell": pick(3, 5, 7), "hold": 1}
    return {
        "code": _code(index), "name": f"종목{index}", "market": pick("KOSPI", "KOSDAQ"),
        "price": pick(None, 5000, 10000, 10000.5, 300000), "pct_change": pick(None, -3.2, -0.5, 0, 0.5, 4.25),
        "score": pick(None, 0, 40, 59, 60, 61, 75, 100), "verdict": "분할매수", "stage": 1, "stage_name": "대기",
        "stage_sub": "1-C 방향 없음",
        "matched": [id_ for id_ in IDS if states[id_] < limits[id_][0]],
        "unknown": [id_ for id_ in IDS if limits[id_][0] <= states[id_] < limits[id_][1]],
        "votes24": pick(None, votes, votes), "masters": pick(None, *[{**votes, "representative": "의견 갈림"}] * 4),
        "plan": pick(None, {"entry": 70123, "stop": 67123, "target": 76123, "rr": 2.0, "trade_allowed": True}),
        "input_hash": "0" * 64, "base_date": "2026-12-30",
        "checklist": [{"label": "기준 장대양봉", "ok": None}] * 3, "supports": [{"price": 9720, "strength": 22}] * 3,
        "resistances": [{"price": 10720, "strength": 22}] * 3,
        "judges": [{"no": n, "name": "시장 분석가", "group": "기초 분석", "verdict": "매수", "confidence": 75,
                    "reason": "거래량이 늘고 이동평균선 위에 있어 상승 추세가 이어진다" * 3} for n in range(1, 25)],
    }


def _save(root: Path, count: int) -> None:
    """요약은 통과, 탈락, 만료, 신뢰도 없음, 값 없음, 이력 손상이 섞인다."""
    rng = Random(4)
    stocks = [_stock(index, rng) for index in range(count)]
    store_write(root, "judge_screen", {
        "generated_at": "2026-12-30T16:10:00+09:00", "universe": {"definition": "거래량 상위 500", "count": count},
        "algorithms": [{
            "id": id_, "kind": "condition", "name": f"{id_} 조건 이름", "desc": "조건의 정확한 기준을 적은 설명" * 3,
            "tag": "수급", "group": "개별 조건", "computable": True, "evidence": None, "exit": None,
            "matched_count": sum(id_ in stock["matched"] for stock in stocks),
            "unknown_count": sum(id_ in stock["unknown"] for stock in stocks),
        } for id_ in IDS],
        "stocks": stocks, "failed": [{"code": "99999A", "name": "실패", "reason": "일봉 조회 실패"}],
    })
    now = datetime.now(KST)
    with closing(connect(db_path(base_dir=root))) as conn:
        for index in range(count):
            kind, confidence = index % 7, (None, 40, 60, 60.5, 75)[int(rng.random() * 5)]
            if kind == 6:
                continue
            judged_at = now - timedelta(days=10 if kind == 5 else 0)
            fill_values(conn, _code(index), TickerValues(
                passed=kind != 4, confidence=confidence, entry=10000, stop=9600, target=10800,
                judged_at=judged_at, expires_at=judged_at + timedelta(days=1),
            ))
    for index in range(0, count, 50):
        store_write(root, "llm_judgments", {}, _code(index))
        store_damage(root, "llm_judgments", "{", _code(index))


@pytest.fixture(scope="module")
def saved(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("screen")
    _save(root, 240)
    return root


@pytest.fixture
def screen(saved: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("MUSE_DATA_DIR", "SIGBORA_DB_PATH"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(saved))
    return saved


def get(query: str) -> dict[str, Any]:
    response = client.get(f"/api/judge-screen?{query}")
    assert response.status_code == 200
    return response.json()


def order(body: dict[str, Any]) -> list[int]:
    return [int(stock["code"][:5]) for stock in body["stocks"]]


def test_expected_covers_every_condition_preset_and_sort() -> None:
    assert {f"a={id_}" for id_ in IDS} <= EXPECTED.keys()
    assert {f"preset={name}" for name in ("score", "masters", "votes24")} <= EXPECTED.keys()
    assert {f"sort={key}&direction={way}" for key in ("score", "price", "pct_change", "ai")
            for way in ("desc", "asc")} <= EXPECTED.keys()


@pytest.mark.parametrize("query", EXPECTED)
def test_order_matches_previous_browser_result(screen: Path, query: str) -> None:
    body = get(query)
    assert [body["unknown_count"], order(body)] == EXPECTED[query]


@pytest.mark.parametrize("query", ["", "a=R1,P01&mode=or&preset=score&sort=ai&direction=asc&ai_pass=true"])
def test_list_view_has_same_order_and_summaries(screen: Path, query: str) -> None:
    body, full = get(f"{query}&view=list"), get(query or "sort=score")
    assert order(body) == order(full) and body["llm_available"] is True
    assert {key: body[key] for key in full if key != "stocks"} == {k: v for k, v in full.items() if k != "stocks"}
    codes = ",".join(stock["code"] for stock in body["stocks"])
    summary = client.get(f"/api/llm-judgments/summary?codes={codes}").json()
    assert [stock["llm"] for stock in body["stocks"] if stock["llm"]] == summary["judgments"]
    assert [stock["code"] for stock in body["stocks"] if stock["llm"] is None] == summary["unavailable"]


def test_list_view_drops_detail_and_shows_prices(screen: Path) -> None:
    response = client.get("/api/judge-screen?view=list")
    body, detail = response.json(), get("")["stocks"][1]
    row = next(stock for stock in body["stocks"] if stock["code"] == detail["code"])
    assert not DETAIL_ONLY & row.keys()
    shared = row.keys() - {"plan", "masters", "llm"}
    assert {key: row[key] for key in shared} == {key: detail[key] for key in shared}
    # 통과하지 않은 종목의 가격도 준다. 계획의 가격은 최종 값이 없는 종목에만 쓴다
    prices = {
        (stock["llm"]["status"] == "pending", *(stock["llm"][key] for key in ("price_source", "entry", "stop", "target")))
        for stock in body["stocks"] if stock["llm"]
    }
    assert prices == {
        (False, "final", 10000, 9600, 10800), (True, "screener", 70123, 67123, 76123), (True, None, None, None, None),
    }
    assert {json.dumps(stock["plan"]) for stock in body["stocks"]} == {"null", '{"trade_allowed": true}'}
    cached = client.get("/api/judge-screen?view=list", headers={"If-None-Match": response.headers["etag"]})
    assert (cached.status_code, cached.content) == (304, b"")


def test_list_view_reports_unreadable_summaries(screen: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(codes: list[str]) -> dict[str, Any]:
        raise StoreError("조회 실패")

    def crash(codes: list[str]) -> dict[str, Any]:
        raise IndexError("거래일 계산 실패")

    for broken in (fail, crash, lambda codes: {}):
        monkeypatch.setattr(web_data, "llm_summaries", broken)
        body = get("view=list")
        assert body["llm_available"] is False and len(body["stocks"]) == 240
        assert {stock["llm"] for stock in body["stocks"]} == {None}


def test_unknown_view_is_rejected(screen: Path) -> None:
    response = client.get("/api/judge-screen?view=short")
    assert (response.status_code, response.json()) == (422, {"error": "invalid_filter"})
    assert client.get("/api/judge-screen?view=full").content == client.get("/api/judge-screen").content


def test_list_view_of_500_stocks_is_under_500kb(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    _save(tmp_path, 500)
    response = client.get("/api/judge-screen?view=list")
    assert len(response.json()["stocks"]) == 500 and len(response.content) <= 500_000
