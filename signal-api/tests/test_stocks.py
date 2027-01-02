"""종목 목록, 상세, 최종 값 수정, 종목 뉴스 API. 임시 데이터 폴더만 쓴다."""
from __future__ import annotations

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from app.main import app
from app.models.muse import KST
from core.dates import next_pre_open
from core.store import connect, db_path
from core.store.external import ExternalStore
from core.store.ticker_info import replace_ticker_list
from core.store.ticker_values import TickerValues, fill_values
from fastapi.testclient import TestClient

from .conftest import SAMPLE_SIGNALS, store_damage, store_write
from .llm_helpers import FILTER, judgment

JUDGED, FAILED, ETF, SIGNAL, HELD = "005930", "000660", "0000J0", "006340", "035720"
client = TestClient(app, raise_server_exceptions=False)
FIRST = {"passed": True, "confidence": 71.5, "entry": 70000, "stop": 67000, "target": 76000, "reason": "수급 개선"}


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("MUSE_DATA_DIR", "SIGBORA_DB_PATH", "SIGNAL_API_ADMIN_TOKEN", "SIG_BORA_INGEST_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    store_write(tmp_path, "judge_screen", {
        "generated_at": "2026-12-30T16:10:00+09:00", "universe": {"count": 2}, "algorithms": [],
        "stocks": [{
            "code": JUDGED, "name": "삼성전자", "market": "KOSPI", "price": 71200, "pct_change": 1.5,
            "score": 88, "verdict": "매수", "stage": 3, "stage_name": "진입", "matched": ["R1"],
            "plan": {"entry": 70123, "stop": 67123, "target": 76123, "trade_allowed": True},
            "votes24": {"buy": 15, "neutral": 4, "sell": 5}, "masters": {"buy": 7, "sell": 2, "representative": "매수"},
            "base_date": "2026-12-30",
        }],
        "failed": [{"code": FAILED, "name": "SK하이닉스", "reason": "일봉 없음"}],
    })
    store_write(tmp_path, "signals", SAMPLE_SIGNALS)
    store_write(tmp_path, "market_snapshot", {"generated_at": "2026-12-30T16:20:00+09:00", "tickers": {
        code: {"ticker": code, "name": "", "current_price": price, "change_pct": 0.5, "volume": 1000,
               "market_cap_krw": 10**12, "fundamentals": {"per": 12.3}, "flow": {"foreign_ratio_pct": 55.1}}
        for code, price in {JUDGED: 71000, FAILED: 0, ETF: 10500, SIGNAL: 17160, HELD: 40000}.items()
    }})
    with closing(connect(db_path(base_dir=tmp_path))) as conn:
        replace_ticker_list(conn, [
            {"code": "111111", "name": "지난 판정 종목", "market": "KOSPI", "type": "stock"},
            {"code": ETF, "name": "KODEX 예시", "market": "KOSPI", "type": "etf"},
        ])
    return tmp_path


def service(data: Path, name: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {ExternalStore(data).register_service(name)}"}


@pytest.fixture
def muse(data: Path) -> dict[str, str]:
    return service(data, "muse-any")


def patch(headers: dict[str, str], version: int, code: str = JUDGED, **changes: Any) -> Any:
    return client.patch(f"/api/stocks/{code}", json={"version": version, **changes}, headers=headers)


def final(code: str = JUDGED) -> dict[str, Any]:
    return client.get(f"/api/stocks/{code}").json()["final"]


def store_expired(data: Path, reason: str | None = None) -> None:
    past = datetime.now(KST) - timedelta(days=10)
    with closing(connect(db_path(base_dir=data))) as conn:
        fill_values(conn, JUDGED, TickerValues(
            passed=True, confidence=60, entry=70000, stop=67000, target=76000, reason=reason,
            judged_at=past, expires_at=past + timedelta(days=1),
        ))


# -- 조회 ------------------------------------------------------------------
def test_list_has_judged_failed_and_etf_only() -> None:
    response = client.get("/api/stocks")
    body = response.json()
    assert response.headers["cache-control"] == "no-store"
    assert body["generated_at"] == "2026-12-30T16:10:00+09:00" and body["total"] == 3
    judged, failed, etf = body["items"]
    empty = {
        "version": 0, "passed": None, "confidence": None, "score": None, "entry": None, "stop": None, "target": None,
        "reason": None, "judged_at": None, "expires_at": None, "expired": False, "prices_valid": False,
    }
    assert judged == {
        "code": JUDGED, "name": "삼성전자", "market": "KOSPI", "type": "stock", "price": 71200, "pct_change": 1.5,
        "judgment": {"score": 88, "verdict": "매수", "stage": 3, "stage_name": "진입", "base_date": "2026-12-30"},
        "final": empty,
    }
    assert (failed["code"], failed["type"], failed["price"], failed["judgment"]) == (FAILED, "stock", None, None)
    assert (etf["code"], etf["name"], etf["type"], etf["price"]) == (ETF, "KODEX 예시", "etf", 10500)


@pytest.mark.parametrize(("query", "codes"), [
    ("type=stock", [JUDGED, FAILED]), ("type=etf", [ETF]), (f"codes={ETF.lower()},{JUDGED},999999", [JUDGED, ETF]),
    (f"type=etf&codes={JUDGED}", []), (f"codes={SIGNAL},{HELD}", []),
])
def test_list_filters_by_type_and_codes(query: str, codes: list[str]) -> None:
    assert [item["code"] for item in client.get(f"/api/stocks?{query}").json()["items"]] == codes


@pytest.mark.parametrize(("query", "codes"), [
    ("min_confidence=60", ["000001", "000003", "000004", "000005"]),
    ("min_confidence=60.5", ["000004", "000005"]),
    ("min_confidence=0", ["000001", "000002", "000003", "000004", "000005"]),
    ("ai_pass=true", ["000001", "000002", "000005", "000006"]),
    ("ai_pass=false", ["000003", "000004", "000007"]),
    ("sort=confidence", ["000004", "000005", "000001", "000003", "000002", "000006", "000007"]),
    ("sort=confidence&direction=asc", ["000002", "000001", "000003", "000005", "000004", "000006", "000007"]),
    ("ai_pass=true&min_confidence=60&sort=confidence&codes=000001,000002,000005", ["000005", "000001"]),
])
def test_list_filters_and_sorts_by_final_values(data: Path, query: str, codes: list[str]) -> None:
    """000003 은 탈락, 000004 는 만료, 000006 은 신뢰도 없이 통과, 000007 은 최종 값이 없다."""
    names = [f"{n:06}" for n in range(1, 8)]
    store_write(data, "judge_screen", {
        "generated_at": "2026-12-30T16:10:00+09:00", "failed": [],
        "stocks": [{"code": code, "name": code, "market": "KOSPI", "price": 1000} for code in names],
    })
    now = datetime.now(KST)
    with closing(connect(db_path(base_dir=data))) as conn:
        for code, confidence in zip(names, (60, 40, 60, 90, 75, None), strict=False):
            judged_at = now - timedelta(days=10 if code == "000004" else 0)
            fill_values(conn, code, TickerValues(
                passed=code != "000003", confidence=confidence, judged_at=judged_at,
                expires_at=judged_at + timedelta(days=1),
            ))
    body = client.get(f"/api/stocks?type=stock&{query}").json()
    assert [item["code"] for item in body["items"]] == codes and body["total"] == len(codes)


@pytest.mark.parametrize("query", [
    "min_confidence=-1", "min_confidence=101", "min_confidence=nan", "sort=price", "direction=up", "ai_pass=maybe",
])
def test_list_rejects_invalid_filters(query: str) -> None:
    response = client.get(f"/api/stocks?{query}")
    assert response.status_code == 422 and response.json()["error"]


def test_detail_follows_public_rules() -> None:
    response = client.get(f"/api/stocks/{JUDGED}")
    body = response.json()
    assert response.headers["cache-control"] == "no-store"
    assert body["info"]["fundamentals"]["per"] == 12.3 and body["info"]["market_cap_krw"] == 10**12
    assert body["judgment"]["matched"] == ["R1"] and body["judgment"]["plan"]["trade_allowed"] is True
    assert body["judgment"]["plan"]["entry"] is None
    assert body["judgment"]["votes24"] == {"buy_dominant": True}
    assert not any(price in response.text for price in ("70123", "67123", "76123"))


def test_detail_of_codes_outside_universe(data: Path) -> None:
    signal = client.get(f"/api/stocks/{SIGNAL}")
    assert (signal.status_code, signal.json()["name"], signal.json()["price"]) == (200, "대원전선", 17160)
    assert not any(price in signal.text for price in ("15050", "14673", "15501", "15802"))
    # 시세만 있는 종목은 보유 종목일 수 있다
    for code in (HELD, "999999"):
        response = client.get(f"/api/stocks/{code}")
        assert (response.status_code, response.json()) == (404, {"error": "stock_not_found"})
    now = datetime.now(KST)
    with closing(connect(db_path(base_dir=data))) as conn:
        fill_values(conn, "999999", TickerValues(passed=False, judged_at=now, expires_at=now + timedelta(days=1)))
    assert final("999999")["version"] == 1


def test_no_data_yet_and_damaged_data(data: Path, tmp_path_factory: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    store_damage(data, "judge_screen", "{")
    response = client.get("/api/stocks")
    assert (response.status_code, response.json()) == (503, {"error": "storage_failed"})
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path_factory.mktemp("empty")))
    assert client.get("/api/stocks").json() == {"generated_at": None, "total": 0, "items": []}


PRICE_KEYS = ("entry", "stop", "target")


@pytest.mark.parametrize("read", ["목록", "상세"])
def test_invalid_prices_are_shown_with_or_without_token(
    data: Path, muse: dict[str, str], monkeypatch: pytest.MonkeyPatch, read: str,
) -> None:
    monkeypatch.setenv("SIG_BORA_INGEST_TOKEN", "shared-token-for-test")
    readers = [muse, {"X-Sig-Bora-Token": muse["Authorization"][7:]}, {"X-Sig-Bora-Token": "shared-token-for-test"},
               {"Authorization": "Bearer shared-token-for-test"}]
    public = [{}, {"Authorization": "Bearer wrong"}, {"X-Sig-Bora-Token": "wrong"}]

    def shown(headers: dict[str, str]) -> dict[str, Any]:
        path = f"/api/stocks/{JUDGED}" if read == "상세" else f"/api/stocks?codes={JUDGED}"
        response = client.get(path, headers=headers)
        assert (response.status_code, response.headers["cache-control"]) == (200, "no-store")
        body = response.json()
        return body["final"] if read == "상세" else body["items"][0]["final"]

    def check(saved: dict[str, Any]) -> None:
        assert all(shown(headers) == saved for headers in (*readers, *public))

    valid = patch(muse, 0, **FIRST).json()["final"]
    check(valid)
    rejected = patch(muse, 1, passed=False).json()["final"]
    assert [rejected[key] for key in PRICE_KEYS] == [70000, 67000, 76000]
    check(rejected)
    assert patch(muse, 1, target=80000).json() == {"error": "version_conflict", "final": rejected}
    partial = patch(muse, 2, passed=True, stop=None).json()["final"]
    assert [partial[key] for key in PRICE_KEYS] == [70000, None, 76000]
    check(partial)


def test_expired_prices_are_shown(data: Path, muse: dict[str, str]) -> None:
    store_expired(data)
    current = client.get(f"/api/stocks/{JUDGED}", headers=muse).json()["final"]
    assert current["expired"] is True and None not in [current[key] for key in PRICE_KEYS]
    assert current == final()


def test_token_without_read_scope_gets_public_view(data: Path, muse: dict[str, str]) -> None:
    patch(muse, 0, **{**FIRST, "passed": False})
    store = ExternalStore(data)
    store.update_service(store.list_services()[0]["service_id"], {"scopes": ["write"]})
    assert client.get(f"/api/stocks/{JUDGED}", headers=muse).json()["final"] == final()
    assert final()["entry"] == 70000


# -- 최종 값 수정 ------------------------------------------------------------
def test_two_unknown_services_share_one_final_value(data: Path, muse: dict[str, str]) -> None:
    created = patch(muse, 0, **FIRST)
    assert created.status_code == 200 and created.headers["cache-control"] == "no-store"
    saved = created.json()["final"]
    now = datetime.now(KST)
    assert saved["expires_at"] == next_pre_open(now.date()).isoformat()

    probe = service(data, "probe-svc")
    edited = patch(probe, final()["version"], target=78000)
    assert edited.status_code == 200
    expected = {**saved, "version": 2, "target": 78000}
    assert edited.json() == {"code": JUDGED, "final": expected}
    assert final() == expected
    assert client.get("/api/stocks").json()["items"][0]["final"] == expected


def test_reregistered_service_loses_old_token(data: Path) -> None:
    old = service(data, "probe-svc")
    new = service(data, "probe-svc")
    assert patch(old, 0, passed=True).status_code == 401
    assert patch(new, 0, passed=True).status_code == 200


def test_version_conflict_returns_current_value(muse: dict[str, str]) -> None:
    patch(muse, 0, **FIRST)
    patch(muse, 1, target=78000)
    current = final()
    response = patch(muse, 1, target=80000)
    assert (response.status_code, response.json()) == (409, {"error": "version_conflict", "final": current})
    assert final() == current


def test_only_one_concurrent_first_write_wins(data: Path, muse: dict[str, str]) -> None:
    other = service(data, "other")
    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(lambda args: patch(args[0], 0, passed=True, confidence=args[1]),
                                  [(muse, 10), (other, 20)]))
    assert sorted(response.status_code for response in responses) == [200, 409]
    winner = next(response for response in responses if response.status_code == 200)
    assert final() == winner.json()["final"]


def test_null_clears_only_that_element(muse: dict[str, str]) -> None:
    before = patch(muse, 0, **FIRST).json()["final"]
    after = patch(muse, 1, stop=None).json()["final"]
    assert after == {**before, "version": 2, "stop": None, "prices_valid": False}


@pytest.mark.parametrize("changes", [
    {}, {"target": 69000}, {"entry": 0}, {"entry": -1}, {"entry": 70000.5}, {"entry": "70000"}, {"entry": True},
    {"confidence": 100.1}, {"confidence": -1}, {"confidence": True}, {"score": 101}, {"passed": None},
    {"expires_at": "2020-01-02T08:10:00+09:00"}, {"expires_at": "2099-01-02T08:10:00"}, {"expires_at": None},
    {"unknown": 1}, {"reason": "가" * 501}, {"reason": "보유 수량 10주"},
    {"reason": "2차 목표가 120원"}, {"reason": "２ 차 목표가 120원"},
])
def test_invalid_change_leaves_value_untouched(muse: dict[str, str], changes: dict[str, Any]) -> None:
    before = patch(muse, 0, **FIRST).json()["final"]
    response = patch(muse, 1, **changes)
    assert response.status_code == 422 and response.json()["error"]
    assert final() == before


@pytest.mark.parametrize("body", [
    '{"passed": true}', '{"version": null, "passed": true}', '{"version": -1, "passed": true}',
    '{"version": 0, "passed": true, "confidence": NaN}', '{"version": 0, "passed": true, "score": 1e999}',
    '{"version": 0, "passed": true, "\\ud800": 1}', '{"version": 0, "passed": true, "reason": "\\ud800"}',
    '{"version": 0, "passed": true, "expires_at": "9999-12-31T23:59:59-10:00"}', "[]", "{",
])
def test_malformed_body_is_422(muse: dict[str, str], body: str) -> None:
    response = client.patch(
        f"/api/stocks/{JUDGED}", content=body, headers={**muse, "Content-Type": "application/json"},
    )
    assert (response.status_code, final()["version"]) == (422, 0)
    assert response.json()["error"]


def test_expired_value_is_treated_as_empty(data: Path, muse: dict[str, str]) -> None:
    store_expired(data)
    before = final()
    assert (before["expired"], before["confidence"]) == (True, 60)
    assert before["prices_valid"] is False
    assert patch(muse, 1, target=78000).status_code == 422
    assert final() == before
    after = patch(muse, 1, passed=True, target=78000).json()["final"]
    assert (after["version"], after["expired"], after["confidence"], after["entry"]) == (2, False, None, None)


def test_stored_second_target_is_hidden_even_with_valid_prices(data: Path, muse: dict[str, str]) -> None:
    now = datetime.now(KST)
    with closing(connect(db_path(base_dir=data))) as conn:
        fill_values(conn, JUDGED, TickerValues(
            **{**FIRST, "reason": "2차 목표가 82000원"}, judged_at=now, expires_at=now + timedelta(days=1),
        ))
    current = final()
    assert current == listed() and current["prices_valid"] and current["reason"] is None
    assert representative()["reason"] is None
    assert patch(muse, 0, score=80).json()["final"] == current
    assert patch(muse, 1, score=80).json()["final"]["reason"] is None


def test_price_sentence_is_kept_after_expiry(data: Path) -> None:
    reason = "수급이 좋아졌다. 70,000원에 매수한다."
    store_expired(data, reason=reason)
    assert final()["reason"] == reason
    assert client.get("/api/stocks").json()["items"][0]["final"]["reason"] == reason


@pytest.mark.parametrize(("method", "path"), [("PATCH", ""), ("POST", "/news"), ("GET", "/news")])
@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer wrong"}, {"X-Sig-Bora-Token": "wrong"}])
def test_bad_token_is_401_before_body_is_read(method: str, path: str, headers: dict[str, str]) -> None:
    response = client.request(method, f"/api/stocks/{JUDGED}{path}", content="{", headers=headers)
    assert (response.status_code, response.json()) == (401, {"error": "unauthorized"})
    assert final()["version"] == 0


def test_shared_token_scope_size_and_unknown_code(
    data: Path, muse: dict[str, str], monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert patch(muse, 0, HELD, passed=True).status_code == 404
    assert patch(muse, 0, "12345", passed=True).status_code == 422
    big = client.patch(f"/api/stocks/{JUDGED}", content=b" " * (1024 * 1024 + 1), headers=muse)
    assert (big.status_code, big.json()) == (413, {"error": "payload_too_large"})
    store = ExternalStore(data)
    store.update_service(store.list_services()[0]["service_id"], {"scopes": ["read"]})
    assert patch(muse, 0, passed=True).status_code == 403
    monkeypatch.setenv("SIG_BORA_INGEST_TOKEN", "shared-token-for-test")
    assert patch({"X-Sig-Bora-Token": "shared-token-for-test"}, 0, passed=True).status_code == 200


# -- 기존 LLM 판정과의 연결 ---------------------------------------------------
@pytest.fixture
def judging(muse: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
    """기존 수신 주소는 공용 토큰을 설정한 서버에서만 열린다."""
    monkeypatch.setenv("SIG_BORA_INGEST_TOKEN", "shared-token-for-test")
    return muse


def judge(headers: dict[str, str], **changes: Any) -> None:
    now = datetime.now(KST)
    quote = {"as_of": (now - timedelta(minutes=20)).isoformat(), "price": 71000}
    body = judgment(JUDGED, **{
        "judged_at": (now - timedelta(minutes=10)).isoformat(), "expires_at": (now + timedelta(days=30)).isoformat(),
        "state": {"stock": {"code": JUDGED, "live_quote": quote, "news": [], "disclosures": []}}, **changes,
    })
    assert client.post("/api/llm-judgments", json=body, headers=headers).status_code == 201


def change_market(data: Path, reason: str) -> None:
    """판정 뒤에 시세가 2% 넘게 움직였거나 새 뉴스, 새 공시가 나온 상태로 만든다."""
    now = datetime.now(KST)
    if reason == "price":
        store_write(data, "market_snapshot", {
            "generated_at": now.isoformat(), "tickers": {JUDGED: {"ticker": JUDGED, "current_price": 73000}},
        })
        return
    row = {"title": "새 소식", "datetime": (now - timedelta(minutes=1)).isoformat()}
    stored = {"fetched_at": now.isoformat(), "data": [{"items": [row]}] if reason == "news" else [row]}
    path = data / "judge_cache" / f"{JUDGED}.json"
    path.parent.mkdir()
    path.write_text(json.dumps({reason: stored}), encoding="utf-8")


def listed() -> dict[str, Any]:
    return client.get(f"/api/stocks?codes={JUDGED}").json()["items"][0]["final"]


def summary() -> dict[str, Any]:
    return client.get(f"/api/llm-judgments/summary?codes={JUDGED}").json()["judgments"][0]


def representative() -> dict[str, Any]:
    return client.get(f"/api/llm-judgments/{JUDGED}").json()["representative"]


def test_target_patched_after_llm_judgment_is_the_same_everywhere(data: Path, judging: dict[str, str]) -> None:
    pick = {"rank": 1, "code": JUDGED, "name": "삼성전자", "score": 82.5, "win_prob": 57, "reason": "거래량 증가"}
    recommended = {"generated_at": (datetime.now(KST) - timedelta(minutes=30)).isoformat(), "picks": [pick]}
    assert client.post("/api/muse-results", json=recommended, headers=judging).status_code == 201
    judge(judging)
    before = final()
    response = patch(service(data, "probe-svc"), before["version"], target=11200)
    assert response.status_code == 200
    expected = {**before, "version": before["version"] + 1, "target": 11200}
    assert response.json()["final"] == final() == listed() == expected
    assert (expected["entry"], expected["stop"], expected["confidence"]) == (10000, 9600, 70)

    assert (summary()["status"], summary()["confidence"], summary()["entry"]) == ("valid", 70, 10000)
    assert representative()["confidence"] == 70
    assert representative()["prices"] == {"entry": 10000, "stop": 9600, "target": 11200, "chaseLimit": 10000}
    row, = client.get("/api/muse-results").json()["latest"]["picks"]
    assert (row["entry"], row["stop"], row["target"], row["win_prob"]) == (10000, 9600, 11200, 70)


def test_stock_rejected_by_llm_becomes_valid_after_patch(data: Path, judging: dict[str, str]) -> None:
    judge(judging, filter={**FILTER, "passed": False, "win_prob": 20}, price=None)
    assert (summary()["status"], final()["passed"]) == ("excluded", False)
    prices = {"entry": 70000, "stop": 67000, "target": 76000}
    assert patch(service(data, "probe-svc"), final()["version"], passed=True, **prices).status_code == 200
    assert (summary()["status"], summary()["entry"]) == ("valid", 70000)
    assert representative()["status"] == "valid"
    assert representative()["prices"] == {**prices, "chaseLimit": 70000}
    assert final()["prices_valid"] is True


@pytest.mark.parametrize("reason", ["price", "news", "disclosure"])
@pytest.mark.parametrize("read", [listed, final], ids=["목록", "상세"])
def test_early_expiry_shows_before_old_address_is_called(
    data: Path, judging: dict[str, str], read: Any, reason: str,
) -> None:
    judge(judging)
    valid = read()
    assert (valid["prices_valid"], valid["entry"]) == (True, 10000)
    change_market(data, reason)
    expired = read()
    assert (expired["expired"], expired["prices_valid"], expired["confidence"]) == (True, False, 70)
    assert (expired["entry"], expired["stop"], expired["target"]) == (10000, 9600, 10800)
    assert expired["version"] == valid["version"] + 1
    assert (summary()["status"], representative()["status"]) == ("expired", "expired")
    assert representative()["expires_at"] == expired["expires_at"]
    assert final() == listed() == expired  # 기존 주소로 조회한 뒤에도 그대로다


def test_patch_does_not_merge_into_early_expired_value(data: Path, judging: dict[str, str]) -> None:
    judge(judging)
    version = final()["version"]
    change_market(data, "disclosure")
    response = patch(judging, version, target=11200)
    assert (response.status_code, response.json()["error"]) == (409, "version_conflict")
    current = response.json()["final"]
    assert (current["version"], current["expired"], current["target"]) == (version + 1, True, 10800)
    assert final() == current
    assert patch(judging, version + 1, target=11200).status_code == 422

    prices = {"entry": 70000, "stop": 67000, "target": 76000}
    assert patch(judging, version + 1, passed=True, **prices).status_code == 200
    assert (final()["prices_valid"], summary()["status"], summary()["entry"]) == (True, "valid", 70000)


# -- 뉴스 ------------------------------------------------------------------
def news(n: int = 1, **changes: Any) -> dict[str, Any]:
    return {"title": f"제목 {n}", "url": f"https://example.com/{n}",
            "published_at": f"2026-12-30T09:{n % 60:02d}:00+09:00", **changes}


def send(headers: dict[str, str], items: list[dict[str, Any]], code: str = JUDGED) -> Any:
    return client.post(f"/api/stocks/{code}/news", json={"items": items}, headers=headers)


def titles(headers: dict[str, str], query: str = "") -> list[str]:
    return [row["title"] for row in client.get(f"/api/stocks/{JUDGED}/news{query}", headers=headers).json()["items"]]


def test_news_is_latest_first_and_unique_by_url(muse: dict[str, str]) -> None:
    # 시간대가 달라도 실제 발행 시각으로 정렬한다
    url = "https://Example.com:443/3?q=%2F"
    late = news(3, url=url, published_at="2026-12-30T01:00:00Z", publisher="예시일보", summary="외국인 보유 비중과 증권 계좌 증가")
    response = send(muse, [news(1), late, news(2)])
    assert (response.status_code, response.json()) == (
        201, {"status": "stored", "code": JUDGED, "received_count": 3})
    assert titles(muse) == ["제목 3", "제목 2", "제목 1"] and titles(muse, "?limit=1") == ["제목 3"]
    send(muse, [news(1, title="고친 제목")])
    assert titles(muse) == ["제목 3", "제목 2", "고친 제목"]
    first = client.get(f"/api/stocks/{JUDGED}/news", headers=muse)
    assert first.headers["cache-control"] == "no-store"
    assert first.json()["items"][0] == {
        "title": "제목 3", "url": url, "published_at": "2026-12-30T01:00:00.000000+00:00",
        "publisher": "예시일보", "summary": "외국인 보유 비중과 증권 계좌 증가",
    }


@pytest.mark.parametrize("bad", [
    {"url": "https://?q=abc"}, {"url": "http:///path"}, {"url": "https://:443"},
    {"url": "javascript:alert(1)"}, {"url": "ftp://example.com/1"}, {"url": "https://" + "a" * 2000},
    {"title": ""}, {"title": " "}, {"title": "가" * 201}, {"summary": "가" * 2001}, {"unknown": 1},
    {"published_at": "2026-12-30T09:00:00"}, {"published_at": "2026-12-30"},
    {"published_at": "0001-01-01T00:00:00+09:00"},
])
def test_one_bad_news_item_rejects_all(muse: dict[str, str], bad: dict[str, Any]) -> None:
    assert send(muse, [news(1), news(2, **bad)]).status_code == 422
    assert titles(muse) == []


def test_news_count_limits_and_unknown_code(muse: dict[str, str]) -> None:
    items = [news(n, summary="가" * 2000) for n in range(100)]
    body = json.dumps({"items": items}, ensure_ascii=False).encode()
    json_type = {"Content-Type": "application/json"}
    assert client.post(f"/api/stocks/{JUDGED}/news", content=body, headers=muse | json_type).status_code == 201
    assert len(titles(muse)) == 100
    assert send(muse, [news(n) for n in range(101)]).status_code == 422
    assert send(muse, []).status_code == 422
    assert client.get(f"/api/stocks/{JUDGED}/news?limit=101", headers=muse).status_code == 422
    assert send(muse, [news(1)], HELD).status_code == 404


def test_database_failure_is_503(data: Path, muse: dict[str, str]) -> None:
    with closing(sqlite3.connect(db_path(base_dir=data))) as conn:
        conn.execute("DROP TABLE ticker_values")
        conn.execute("CREATE TABLE ticker_values (code TEXT)")
    response = patch(muse, 0, passed=True)
    assert (response.status_code, response.json()) == (503, {"error": "storage_failed"})


@pytest.mark.parametrize("headers", [{"Authorization": "Bearer nope"}, {"X-Sig-Bora-Token": "nope"}])
@pytest.mark.parametrize("path", ["/api/stocks", f"/api/stocks/{JUDGED}"], ids=["목록", "상세"])
def test_damaged_database_file_with_token_is_503(data: Path, path: str, headers: dict[str, str]) -> None:
    db_path(base_dir=data).write_bytes(b"not a database" * 100)
    response = client.get(path, headers=headers)
    assert (response.status_code, response.json()) == (503, {"error": "storage_failed"})


def test_panel_analysis(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIG_BORA_INGEST_TOKEN", "test-token")
    headers = {"Authorization": "Bearer test-token"}
    path = f"/api/stocks/{FAILED}/analysis"
    people = [{"name": f"분석가 {i}", "verdict": "중립", "reason": "거래량 감소"} for i in range(24)]
    payload = {"generated_at": "2026-01-01T10:00:00+09:00", "summary": "관망", "risks": "거래량 감소",
               "agreement": "추세 유지", "disagreement": "수급", "masters": people[:12], "experts": people[12:]}
    assert client.get(path).json() is None
    assert client.post(path, json=payload).status_code == 401
    assert client.post(path, headers=headers, json=payload).status_code == 201
    assert client.post(path, headers=headers, json={**payload, "experts": people[:12]}).status_code == 422
    assert client.post(path, headers=headers, json={**payload, "experts": people[:11]}).status_code == 422
    assert client.post(path, headers=headers, json={**payload, "generated_at": "2025-01-01T00:00:00Z"}).status_code == 409
    assert client.get(path).json() == {**payload, "fundamentalsInjected": False}
    evidence = {"kind": "disclosure", "published_at": "2026-01-01T09:00:00+09:00", "source": "DART",
                "url": "https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20260101000001",
                "title": "공급계약", "section": "계약 조건", "clause": "해지 가능", "impact": "매출 변동"}
    for url in ("javascript:alert(0)", "https://example.org@bad.example"):
        assert client.post(path, headers=headers, json={**payload, "evidence": [{**evidence, "url": url}]}).status_code == 422
    assert client.post(path, headers=headers, json={**payload, "evidence": [evidence]}).status_code == 201
    assert client.get(path).json()["evidence"] == [evidence]


def test_deep_analysis(monkeypatch: pytest.MonkeyPatch) -> None:
    from unittest.mock import Mock

    from app.services import deep_analysis

    collector = Mock()
    collector.fetch_basic.return_value = {"closePrice": "10,000", "fluctuationsRatio": "-1.3"}
    collector.fetch_chart.return_value = [{"localDate": "20261228", "closePrice": 10000, "openPrice": 9500,
                                          "highPrice": 10100, "lowPrice": 9400, "accumulatedTradingVolume": 2300}]
    items = {
        "trend": [{"bizdate": "20261228", "foreignerPureBuyQuant": "-1,200"}],
        "news": [{"items": [{"title": "기사", "officeId": "001", "articleId": "0001234567"}]}],
        "disclosure": [{"title": "계약 공시", "rcpNo": "20261228000001"}],
    }
    collector.fetch_item.side_effect = lambda kind, code: items[kind]
    monkeypatch.setattr(deep_analysis, "create_judge_collector", lambda **kwargs: collector)

    def html(url):
        if "n.news.naver.com" in url:
            return '<article id="dic_area">계약 기간이 연장됐다.</article>'
        if "viewer.do" in url:
            return "<table><tr><td>계약금액</td><td>10억원</td></tr></table>"
        return "viewDoc('20261228000001','11','0','0','200','dart3.xsd')"

    monkeypatch.setattr(deep_analysis, "_html", html)
    path = f"/api/stocks/{JUDGED}/analysis/"
    assert client.get(path + "quote").json()["data"]["change"] == -1.3
    assert client.get(path + "flow").json()["data"][0]["foreign"] == -1200
    assert client.get(path + "chart").json()["data"][0]["close"] == 10000
    assert client.get(path + "news").json()["data"][0]["clauses"] == ["계약 기간이 연장됐다."]
    assert client.get(path + "disclosure").json()["data"][0]["clauses"] == ["계약금액 10억원"]
    collector.fetch_basic.return_value = None
    assert client.get(path + "quote").status_code == 503
    items["disclosure"] = [{"title": "정정 공시", "body": "계약 조건 정정", "id": "https://example.org"}]
    item = client.get(path + "disclosure").json()["data"][0]
    assert not item["original"] and item["url"] is None


def test_public_snapshot_reads_saved_documents_without_network(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import deep_analysis

    monkeypatch.setattr(deep_analysis, "_html", lambda url: pytest.fail("저장본에서 원문 요청"))
    folder = data / "judge_cache"
    folder.mkdir(exist_ok=True)
    at = "2026-12-30T16:00:00+09:00"
    (folder / f"{JUDGED}.json").write_text(json.dumps({
        "trend": {"data": [{"bizdate": "20261230", "organPureBuyQuant": 140}], "fetched_at": at},
        "disclosure": {"data": [{"title": "정정 공시", "disclosureId": "244008885"}], "fetched_at": at},
    }))
    saved = client.get(f"/api/stocks/{JUDGED}/snapshot").json()
    assert saved["flow"]["data"][0]["institution"] == 140
    document = saved["disclosure"]["data"][0]
    assert document["url"].endswith(f"no=244008885&code={JUDGED}") and not document["original"]
