"""종목 상세 P0 서버 계약: 시세 스냅샷, 판정 원본/최종 값 분리, 공시 보류·승계, 유효 상태 우선순위."""
from __future__ import annotations

import json
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any
from unittest.mock import Mock

import pytest
from app.main import app
from app.public_text import forbidden
from fastapi.testclient import TestClient

from core.store import connect, db_path
from core.store.ticker_values import patch_values, read_values

from .conftest import store_write
from .llm_helpers import TOKEN, judgment, set_now

CODE = "000010"
client = TestClient(app, raise_server_exceptions=False)
HEADERS = {"X-Sig-Bora-Token": TOKEN}
NOW = "2026-12-28T17:00:00+09:00"  # 월요일 장 마감 뒤


@pytest.fixture(autouse=True)
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv("MUSE_DATA_DIR", raising=False)
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SIG_BORA_INGEST_TOKEN", TOKEN)
    set_now(monkeypatch, NOW)
    for module in ("app.services.stocks", "app.api.stocks", "app.services.deep_analysis"):
        monkeypatch.setattr(f"{module}.datetime", _clock(NOW))
    return tmp_path


def _clock(value: str) -> type[datetime]:
    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(value).astimezone(tz)

    return FixedClock


def set_clock(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    set_now(monkeypatch, value)
    for module in ("app.services.stocks", "app.api.stocks", "app.services.deep_analysis"):
        monkeypatch.setattr(f"{module}.datetime", _clock(value))


def screen(root: Path, *, trade_allowed: bool = True, legacy: bool = False) -> None:
    stock: dict[str, Any] = {
        "code": CODE, "name": "가나", "market": "KOSPI", "price": 9900, "pct_change": -1.0,
        "score": 88, "verdict": "매수", "stage": 3, "stage_name": "진입", "matched": ["R1"], "unknown": [],
        "plan": {"entry": 9800, "stop": 9400, "target": 10600, "trade_allowed": trade_allowed},
        "base_date": "2026-12-24",
    }
    if not legacy:
        stock |= {
            "price_as_of": "2026-12-24T15:30:00+09:00", "price_source": "confirmed_close",
            "change_pct_verified": True,
        }
    store_write(root, "judge_screen", {
        "generated_at": "2026-12-28T16:50:00+09:00", "algorithms": [], "stocks": [stock],
        "failed": [{"code": "000020", "name": "실패종목", "reason": "일봉 없음"}],
    })


def market(root: Path, *, legacy: bool = False) -> None:
    ticker: dict[str, Any] = {
        "ticker": CODE, "name": "가나", "current_price": 10100, "change_pct": 0.0, "volume": 1000,
        "fundamentals": {"per": 12.3}, "flow": {"foreign_ratio_pct": 55.1},
    }
    if not legacy:
        ticker |= {"quoted_at": "2026-12-28T16:40:00+09:00", "quote_source": "live_quote"}
    store_write(root, "market_snapshot", {
        "generated_at": "2026-12-28T16:55:00+09:00",
        "tickers": {CODE: ticker, "000020": {**ticker, "ticker": "000020", "current_price": 5000}},
    })


def judge_cache(root: Path, disclosures: list[dict[str, Any]], fetched_at: str = NOW) -> None:
    folder = root / "judge_cache"
    folder.mkdir(exist_ok=True)
    (folder / f"{CODE}.json").write_text(json.dumps({
        "disclosure": {"data": disclosures, "fetched_at": fetched_at},
        "news": {"data": [], "fetched_at": fetched_at},
    }))


def state(disclosures: list[dict[str, Any]] | None = None, **stock: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "code": CODE,
        "quote": {"price": 10000, "change_pct": 1.0, "as_of": "2026-12-28T15:30:00+09:00"},
        **stock,
    }
    if disclosures is not None:
        body["disclosures"] = disclosures
    return {"stock": body}


def post(payload: dict[str, Any]) -> Any:
    return client.post("/api/llm-judgments", json=payload, headers=HEADERS)


def detail(code: str = CODE) -> dict[str, Any]:
    response = client.get(f"/api/llm-judgments/{code}?view=detail")
    assert response.status_code == 200, response.text
    return response.json()


# -- 시세 스냅샷 -----------------------------------------------------------
def test_quote_snapshot_uses_observed_time_not_batch_time(root: Path) -> None:
    screen(root)
    market(root)
    body = client.get(f"/api/stocks/{CODE}?view=detail").json()
    # 배치 생성 시각(16:50/16:55)이 더 늦어도 실제 관측 시각이 최신인 live 시세를 쓴다. 실제 보합 0은 유지한다.
    assert body["quoteSnapshot"] == {
        "price": 10100, "changePct": 0.0, "asOf": "2026-12-28T16:40:00+09:00",
        "session": "after_close", "source": "live_quote", "timeBasis": "observed",
        "afterHours": None, "nxt": None,
    }
    assert body["judgment"]["code"] == CODE


def test_quote_snapshot_legacy_unverified_is_not_provided(root: Path) -> None:
    screen(root, legacy=True)
    market(root, legacy=True)
    body = client.get(f"/api/stocks/{CODE}?view=detail").json()
    # 생성 시각만 있고 합성 0일 수 있는 구형 자료는 최신 시세로 제공하지 않는다.
    assert body["quoteSnapshot"]["price"] is None
    assert body["quoteSnapshot"]["changePct"] is None
    assert body["quoteSnapshot"]["asOf"] is None
    assert body["quoteSnapshot"]["source"] is None
    assert body["quoteSnapshot"]["afterHours"] is None and body["quoteSnapshot"]["nxt"] is None


def test_stock_detail_view_judgment_null_and_404(root: Path) -> None:
    screen(root)
    market(root)
    response = client.get("/api/stocks/000020?view=detail")
    assert response.status_code == 200
    assert response.json()["judgment"] is None
    assert response.json()["quoteSnapshot"]["price"] == 5000
    assert client.get("/api/stocks/999999?view=detail").status_code == 404
    # 기존 조회 계약에는 quoteSnapshot 을 강제하지 않는다.
    assert "quoteSnapshot" not in client.get(f"/api/stocks/{CODE}").json()


# -- 판정 원본과 최종 값 분리 ----------------------------------------------
def test_detail_separates_representative_final_and_reference(root: Path) -> None:
    screen(root)
    market(root)
    judge_cache(root, [])
    assert post(judgment(state=state([]), id="rep-1")).status_code == 201

    body = detail()
    rep, final = body["representativeJudgment"], body["finalValue"]
    assert rep["inputPrice"] == 10000
    assert rep["inputAsOf"] == "2026-12-28T15:30:00+09:00"
    assert rep["judgedAt"] == "2026-12-28T16:30:00+09:00"
    assert rep["prices"] == {"entry": 10000, "stop": 9600, "target": 10800, "chaseLimit": 10100}
    assert rep["resultStatus"] == "valid" and rep["held"] is False
    assert rep["disclosureStatus"] == "reflected" and rep["fundamentalsInjected"] is False
    assert final["priceOrigin"] == "llm" and final["representativeLinked"] is True
    assert final["prices"]["chaseLimit"] == 10100 and final["expired"] is False
    assert body["referencePlan"] == {
        "prices": {"entry": 9800, "stop": 9400, "target": 10600, "chaseLimit": None},
        "priceSource": "screener",
    }
    assert body["validity"]["status"] == "valid" and body["validity"]["planEnabled"] is True
    assert body["disclosureObservation"]["status"] == "empty"

    # 최종 값 가격만 PATCH 하면 대표 원본의 입력가·가격은 그대로고 출처가 갈린다.
    version = read_values(db_path(base_dir=root), datetime.fromisoformat(NOW), [CODE])[CODE]["version"]
    with closing(connect(db_path(base_dir=root))) as conn:
        patch_values(conn, CODE, version, {"entry": 10050}, datetime.fromisoformat(NOW))
    body = detail()
    assert body["representativeJudgment"]["inputPrice"] == 10000
    assert body["representativeJudgment"]["prices"]["entry"] == 10000
    assert body["finalValue"]["prices"]["entry"] == 10050
    assert body["finalValue"]["priceOrigin"] == "patch"
    assert body["finalValue"]["representativeLinked"] is False
    assert body["finalValue"]["prices"]["chaseLimit"] is None  # entry 로 만들지 않는다
    assert body["validity"]["planEnabled"] is False


def test_fundamentals_injected_flag_from_state(root: Path) -> None:
    screen(root)
    market(root)
    judge_cache(root, [])
    fundamentals = {"per": 12.3, "pbr": None, "latest_year": "2025.12", "as_of": "2026-12-28T16:00:00+09:00"}
    assert post(judgment(state=state([], fundamentals=fundamentals), id="rep-fin")).status_code == 201
    assert detail()["representativeJudgment"]["fundamentalsInjected"] is True
    summary = client.get(f"/api/llm-judgments/summary?codes={CODE}").json()["judgments"][0]
    assert summary["fundamentals_injected"] is True and summary["held"] is False


# -- 공시 보류와 승계 ------------------------------------------------------
A = {"title": "유상증자결정", "published_at": "2026-12-28T17:30:00+09:00"}
B = {"title": "단기차입금증가결정", "published_at": "2026-12-28T17:40:00+09:00"}


def _raw(doc: dict[str, str]) -> dict[str, str]:
    return {"title": doc["title"], "datetime": doc["published_at"]}


def test_disclosure_hold_inheritance_and_release(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    screen(root)
    market(root)
    judge_cache(root, [])
    assert post(judgment(state=state([]), id="rep-1")).status_code == 201

    set_clock(monkeypatch, "2026-12-28T18:00:00+09:00")
    judge_cache(root, [_raw(A), _raw(B), {"title": "일반 공시", "datetime": "2026-12-28T17:50:00+09:00"}],
                "2026-12-28T18:00:00+09:00")
    body = detail()
    rep = body["representativeJudgment"]
    assert rep["held"] is True
    assert {d["title"] for d in rep["unreviewedDisclosures"]} == {A["title"], B["title"]}
    assert rep["disclosureStatus"] == "unreviewed"
    assert body["validity"]["status"] == "disclosure_unreviewed"
    assert body["validity"]["planEnabled"] is False
    assert body["finalValue"]["expired"] is True  # 조기 만료도 함께 적용된다
    summary = client.get(f"/api/llm-judgments/summary?codes={CODE}").json()["judgments"][0]
    assert summary["held"] is True and summary["disclosure_status"] == "unreviewed"

    # 캐시가 사라져도 보류는 풀리지 않는다.
    (root / "judge_cache" / f"{CODE}.json").unlink()
    body = detail()
    assert body["representativeJudgment"]["held"] is True
    assert {d["title"] for d in body["representativeJudgment"]["unreviewedDisclosures"]} == {A["title"], B["title"]}
    assert body["disclosureObservation"]["status"] == "unavailable"

    # A만 반영한 재판정(batch)은 B를 승계하고 실행 가능한 최종 값으로 활성화되지 않는다.
    set_clock(monkeypatch, "2026-12-28T18:15:00+09:00")
    judge_cache(root, [_raw(A), _raw(B)], "2026-12-28T18:15:00+09:00")
    batch = client.post("/api/llm-judgments/batch", headers=HEADERS, json={"judgments": [
        judgment(state=state([A]), id="rep-2", judged_at="2026-12-28T18:10:00+09:00",
                 expires_at="2026-12-29T16:30:00+09:00"),
    ]})
    assert batch.status_code == 200 and batch.json()["results"][0]["status"] == "stored"
    body = detail()
    assert [d["title"] for d in body["representativeJudgment"]["unreviewedDisclosures"]] == [B["title"]]
    assert body["representativeJudgment"]["held"] is True
    assert body["finalValue"]["expired"] is True
    assert body["validity"]["planEnabled"] is False

    # A·B 모두 반영한 재판정에서만 해제된다. 중복 전송과 늦은 과거 판정은 상태를 바꾸지 않는다.
    set_clock(monkeypatch, "2026-12-28T18:25:00+09:00")
    judge_cache(root, [_raw(A), _raw(B)], "2026-12-28T18:25:00+09:00")
    rep3 = judgment(state=state([A, B]), id="rep-3", judged_at="2026-12-28T18:20:00+09:00",
                    expires_at="2026-12-29T16:30:00+09:00")
    assert post(rep3).status_code == 201
    body = detail()
    assert body["representativeJudgment"]["held"] is False
    assert body["representativeJudgment"]["disclosureStatus"] == "reflected"
    assert body["finalValue"]["expired"] is False
    assert body["validity"]["planEnabled"] is True
    assert post(rep3).json()["duplicate"] is True
    assert post(judgment(state=state([]), id="rep-old", judged_at="2026-12-28T17:00:00+09:00",
                         expires_at="2026-12-29T16:30:00+09:00")).status_code == 201
    body = detail()
    assert body["representativeJudgment"]["judgedAt"] == "2026-12-28T18:20:00+09:00"
    assert body["representativeJudgment"]["held"] is False


def test_hold_without_input_disclosures_keeps_previous(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    screen(root)
    market(root)
    judge_cache(root, [])
    assert post(judgment(state=state([]), id="rep-1")).status_code == 201
    set_clock(monkeypatch, "2026-12-28T18:00:00+09:00")
    judge_cache(root, [_raw(A)], "2026-12-28T18:00:00+09:00")
    assert detail()["representativeJudgment"]["held"] is True
    # 공시 입력 자체가 없는 재판정은 반영 여부를 검증할 수 없어 보류를 유지한다.
    set_clock(monkeypatch, "2026-12-28T18:15:00+09:00")
    assert post(judgment(state=state(None), id="rep-2", judged_at="2026-12-28T18:10:00+09:00",
                         expires_at="2026-12-29T16:30:00+09:00")).status_code == 201
    assert detail()["representativeJudgment"]["held"] is True


# -- 유효 상태 우선순위 ------------------------------------------------------
def test_validity_blocked_beats_held_and_expired(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    screen(root, trade_allowed=False)
    market(root)
    judge_cache(root, [])
    assert post(judgment(state=state([]), id="rep-1")).status_code == 201
    set_clock(monkeypatch, "2026-12-28T18:00:00+09:00")
    judge_cache(root, [_raw(A)], "2026-12-28T18:00:00+09:00")
    body = detail()
    assert body["validity"]["blocked"] is True
    assert body["validity"]["held"] is True and body["validity"]["expired"] is True
    assert body["validity"]["status"] == "blocked"
    assert body["validity"]["planEnabled"] is False


def test_validity_invalid_and_expired_both_preserved(root: Path) -> None:
    screen(root)
    market(root)
    judge_cache(root, [])
    payload = judgment(state=state([]), id="rep-invalid", filter=None)
    assert post(payload).status_code == 201
    body = detail()
    rep = body["representativeJudgment"]
    assert rep["resultStatus"] == "invalid" and rep["hasDataError"] is True
    assert body["validity"]["status"] == "data_error"
    assert body["validity"]["planEnabled"] is False


# -- panel 재무 플래그 --------------------------------------------------------
def test_panel_fundamentals_injected_normalization(root: Path) -> None:
    people = [{"name": f"분석가 {i}", "verdict": "중립", "reason": "거래량 감소"} for i in range(24)]
    payload = {"generated_at": "2026-12-28T10:00:00+09:00", "summary": "관망", "risks": "거래량 감소",
               "agreement": "추세 유지", "disagreement": "수급", "masters": people[:12], "experts": people[12:]}
    path = f"/api/stocks/{CODE}/analysis"
    assert client.post(path, headers=HEADERS, json=payload).status_code == 201
    assert client.get(path).json()["fundamentalsInjected"] is False  # 구형 전송본
    newer = {**payload, "generated_at": "2026-12-28T11:00:00+09:00", "fundamentalsInjected": True}
    assert client.post(path, headers=HEADERS, json=newer).status_code == 201
    assert client.get(path).json()["fundamentalsInjected"] is True
    assert client.post(path, headers=HEADERS, json=payload).status_code == 409  # 오래된 전송


# -- isCore ------------------------------------------------------------------
def test_is_core_seven_of_eighty(root: Path) -> None:
    from app.services.web_data import screen_with_scan

    from core.engine.judge.definitions import ALL_SCREEN_DEFS

    screen(root)
    body = screen_with_scan({
        "generated_at": "2026-12-28T16:50:00+09:00",
        "algorithms": [{"id": d.id, "kind": "core", "exit": "x"} for d in ALL_SCREEN_DEFS],
        "stocks": [],
    })
    algorithms = body["algorithms"]
    assert len(algorithms) == 80
    assert {row["id"] for row in algorithms if row["isCore"]} == {"R1", "R5", "R3", "R4", "S1", "S6", "S7"}


# -- 실시간 공시 관측 ----------------------------------------------------------
def test_realtime_disclosure_observation(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import deep_analysis

    screen(root)
    market(root)
    judge_cache(root, [])
    assert post(judgment(state=state([]), id="rep-1")).status_code == 201
    set_clock(monkeypatch, "2026-12-28T18:00:00+09:00")
    collector = Mock()
    general = [{"title": f"일반 공시 {i}", "datetime": "2026-12-28T16:00:00+09:00"} for i in range(5)]
    collector.fetch_item.return_value = [*general, _raw(A)]  # 6번째 중요 공시도 관측한다
    monkeypatch.setattr(deep_analysis, "create_judge_collector", lambda **kwargs: collector)
    monkeypatch.setattr(deep_analysis, "_html", lambda url: "")
    response = client.get(f"/api/stocks/{CODE}/analysis/disclosure")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert len(body["data"]) == 5
    assert body["data"][0]["title"] == A["title"] and body["data"][0]["importance"]
    assert body["observation"]["held"] is True
    assert body["observation"]["disclosureStatus"] == "unreviewed"
    assert detail()["representativeJudgment"]["held"] is True

    collector.fetch_item.return_value = None
    response = client.get(f"/api/stocks/{CODE}/analysis/disclosure")
    assert response.status_code == 503
    assert response.json()["observation"]["status"] == "unavailable"


# -- 금지 데이터 ---------------------------------------------------------------
def test_detail_responses_have_no_forbidden_data(root: Path) -> None:
    screen(root)
    market(root)
    judge_cache(root, [])
    assert post(judgment(state=state([]), id="rep-1")).status_code == 201
    bodies = [
        detail(),
        client.get(f"/api/stocks/{CODE}?view=detail").json(),
        client.get(f"/api/llm-judgments/{CODE}").json(),
        client.get(f"/api/llm-judgments/summary?codes={CODE}").json(),
    ]
    for body in bodies:
        assert not forbidden(body)
        text = json.dumps(body, ensure_ascii=False)
        for banned in ("price_judgment_id", '"state"', "target_2", "평단", "잔고", "투표수"):
            assert banned not in text


def test_initial_restore_keeps_price_origin() -> None:
    """초기 복원의 합성 순서(추천→판정, 판정→추천)에서도 가격 출처가 유지된다."""
    from app.models.llm_judgment import StoredLlmJudgment, StoredResult
    from app.services.final_values import _merged
    from app.services.llm_representative import judgment_values

    from core.store.ticker_values import Recommendation

    row = StoredLlmJudgment(
        judgment=judgment(state=state([]), id="rep-restore"),
        result=StoredResult(passed=True, reasons=[], prices={
            "entry": 10000, "stop": 9600, "target": 10800, "chaseLimit": 10100,
        }, rr=2.0, excludeCode=None),
        received_at=NOW,
    )
    own = judgment_values(row)
    assert own.price_origin == "llm" and own.price_judgment_id == "rep-restore"
    # 추천이 나중이고 가격을 바꾸면 Muse 출처, 가격 없는 추천이면 판정 출처 유지
    later = Recommendation(
        judged_at=datetime.fromisoformat("2026-12-28T16:40:00+09:00"),
        entry=10100, stop=9700, target=10900,
    )
    assert _merged(own, later).price_origin == "muse"
    scoreless = Recommendation(
        judged_at=datetime.fromisoformat("2026-12-28T16:40:00+09:00"), score=80,
    )
    merged = _merged(own, scoreless)
    assert merged.price_origin == "llm" and merged.price_judgment_id == "rep-restore"
    # 판정이 나중이면 판정 가격이 최종 출처다
    earlier = Recommendation(
        judged_at=datetime.fromisoformat("2026-12-28T16:00:00+09:00"),
        entry=10100, stop=9700, target=10900,
    )
    assert _merged(own, earlier).price_origin == "llm"
