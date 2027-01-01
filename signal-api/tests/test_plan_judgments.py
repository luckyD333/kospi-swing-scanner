"""매매 계획 후보 조회, LLM shadow 판정 수신·조회, 원장 성과와의 연결."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from app.main import app
from core.store import Store
from httpx import ASGITransport, AsyncClient, Response

TOKEN = "test-token"
DAY = "2026-06-01"
URL = "/api/plan-judgments"


def _stock(code: str, allowed: bool | None = True, base_date: str = DAY) -> dict[str, Any]:
    return {
        "code": code, "name": "가나", "market": "KOSPI", "base_date": base_date, "price": 10000,
        "score": 70, "stage": 4, "stage_name": "돌파", "exclusions": [],
        "votes24": {"buy": 9, "neutral": 9, "sell": 5, "hold": 1},
        "masters": {"buy": 4}, "judges": [{"no": 1, "reason": "근거"}],
        "plan": None if allowed is None else {
            "entry": 10000, "stop": 9500, "target": 11000, "rr": 2.0, "trade_allowed": allowed,
            "block_reasons": [] if allowed else ["손익비 1 미만"],
        },
    }


def _write_history(root: Path, *stocks: dict[str, Any], day: str = DAY) -> None:
    path = root / "judge_history" / f"{day}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({
        "date": day, "generated_at": f"{day}T16:10:00+09:00", "stocks": list(stocks),
    }, ensure_ascii=False), encoding="utf-8")


def _set_now(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(value).astimezone(tz)

    monkeypatch.setattr("app.api.plan_judgments.datetime", FixedClock)


@pytest.fixture(autouse=True)
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv("MUSE_DATA_DIR", raising=False)
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SIG_BORA_INGEST_TOKEN", TOKEN)
    _set_now(monkeypatch, f"{DAY}T17:00:00+09:00")
    _write_history(
        tmp_path, _stock("000010"), _stock("000020", False), _stock("000030", None),
        _stock("000040", base_date="2026-05-29"),
    )
    return tmp_path


async def _get(url: str, token: str | None = None) -> Response:
    headers = {} if token is None else {"X-Sig-Bora-Token": token}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.get(url, headers=headers)


async def _post(body: Any, token: str | None = TOKEN) -> Response:
    headers = {} if token is None else {"X-Sig-Bora-Token": token}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.post(URL, json=body, headers=headers)


async def _hashes() -> dict[str, str]:
    body = (await _get(f"/api/plan-candidates?date={DAY}", TOKEN)).json()
    return {c["code"]: c["input_hash"] for c in body["candidates"]}


async def _judgment(code: str = "000010", **changes: Any) -> dict[str, Any]:
    return {
        "code": code, "decision": "approve", "reason": "거래량을 동반한 돌파", "judged_at": f"{DAY}T16:40:00+09:00",
        "model": "test-model", "prompt_version": "plan-v1", "input_hash": (await _hashes()).get(code, "0" * 64),
        **changes,
    }


def _payload(*rows: dict[str, Any], day: str = DAY) -> dict[str, Any]:
    return {"date": day, "judgments": list(rows)}


async def test_candidates_include_blocked_plans_without_votes(root: Path) -> None:
    _write_history(root, _stock("999999", base_date="2026-05-29"), day="2026-05-29")
    response = await _get("/api/plan-candidates", TOKEN)
    body = response.json()
    assert (response.status_code, response.headers["cache-control"]) == (200, "no-cache")
    assert (body["status"], body["date"], body["deadline"]) == ("ok", DAY, "2026-06-02T09:00:00+09:00")
    assert [(c["code"], c["plan"]["trade_allowed"], c["plan"]["block_reasons"]) for c in body["candidates"]] == [
        ("000010", True, []), ("000020", False, ["손익비 1 미만"]),
    ]
    for candidate in body["candidates"]:
        assert not {"votes24", "masters", "judges"} & set(candidate)
        # 문서에 적은 계산 방법과 서버 값이 같아야 한다
        expected = candidate.pop("input_hash")
        fields = ("code", "base_date", "score", "verdict", "stage", "stage_sub", "plan")
        body = {key: candidate[key] for key in fields}
        text = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        assert hashlib.sha256(text.encode()).hexdigest() == expected
    assert (await _get("/api/plan-candidates?date=2026-05-28", TOKEN)).json()["status"] == "empty"


async def test_quote_change_keeps_hash_and_plan_change_does_not(root: Path) -> None:
    before, stock = (await _hashes())["000010"], _stock("000010")
    _write_history(root, {**stock, "price": 10350, "pct_change": 3.5})
    assert (await _hashes())["000010"] == before
    _write_history(root, {**stock, "plan": {**stock["plan"], "stop": 9400}})
    assert (await _hashes())["000010"] != before


async def test_store_and_read(root: Path) -> None:
    response = await _post(_payload(await _judgment(), await _judgment("000020", decision="reject")))
    assert response.status_code == 201
    assert (response.json()["stored_count"], response.json()["history_count"]) == (2, 2)
    stored = json.loads((root / "plan_judgments" / f"{DAY}.json").read_text(encoding="utf-8"))
    assert (stored["date"], len(stored["history"])) == (DAY, 2)

    response = await _get(URL)
    body = response.json()
    assert response.headers["cache-control"] == "no-cache"
    assert (body["status"], body["shadow"], body["date"], body["dates"]) == ("ok", True, DAY, [DAY])
    assert {j["code"]: j["decision"] for j in body["judgments"]} == {"000010": "approve", "000020": "reject"}
    assert body["judgments"][0]["received_at"] and "history" not in body


async def test_latest_judgment_wins_and_history_is_kept() -> None:
    late = await _judgment(decision="reduce", judged_at=f"{DAY}T16:50:00+09:00")
    await _post(_payload(late))
    await _post(_payload(await _judgment()))
    again = (await _post(_payload(late))).json()
    assert (again["stored_count"], again["duplicate_count"], again["history_count"]) == (0, 1, 2)
    body = (await _get(f"{URL}?date={DAY}")).json()
    assert [j["decision"] for j in body["judgments"]] == ["reduce"], "수신 순서가 아니라 판정 시각이 기준"
    assert [j["decision"] for j in body["history"]] == ["reduce", "approve"]


@pytest.mark.parametrize("changes", [{"decision": "reject"}, {"reason": "저항이 가까움"}], ids=["판정", "근거"])
async def test_same_key_with_other_content_is_conflict(root: Path, changes: dict[str, Any]) -> None:
    """같은 판정 키의 내용이 바뀌면 조용히 버리지 않고 요청 전체를 거부한다. 새 judged_at 이면 정정으로 받는다."""
    first = await _judgment()
    await _post(_payload(first))
    path = root / "plan_judgments" / f"{DAY}.json"
    before = path.read_bytes()
    response = await _post(_payload(await _judgment("000020"), {**first, **changes}))
    assert (response.status_code, response.json()) == (409, {"error": "judgment_conflict", "codes": ["000010"]})
    assert path.read_bytes() == before

    fixed = {**first, **changes, "judged_at": f"{DAY}T16:45:00+09:00"}
    assert (await _post(_payload(fixed))).json()["history_count"] == 2


async def test_auth(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    payload = _payload(await _judgment())
    for token in (None, "wrong"):
        assert (await _post(payload, token)).status_code == 401
    monkeypatch.delenv("SIG_BORA_INGEST_TOKEN")
    assert (await _post(payload)).json() == {"error": "muse_ingest_not_configured"}
    assert not (root / "plan_judgments").exists()


@pytest.mark.parametrize("changes", [
    {"entry": 9900}, {"target": 12000}, {"decision": "buy"}, {"reason": " "}, {"reason": "가" * 501},
    {"judged_at": DAY}, {"model": ""}, {"prompt_version": ""}, {"input_hash": "abc"}, {"code": "12345"},
], ids=str)
async def test_schema_rejects(root: Path, changes: dict[str, Any]) -> None:
    assert (await _post(_payload(await _judgment(**changes)))).status_code == 422
    assert not (root / "plan_judgments").exists()


async def test_rejects_duplicate_codes_and_bad_dates() -> None:
    row = await _judgment()
    assert (await _post(_payload(row, row))).status_code == 422
    for day in ("20260601", "2026-02-30", "../2026-06-01"):
        assert (await _post(_payload(row, day=day))).status_code == 422
        assert (await _get(f"{URL}?date={day}")).status_code == 422


@pytest.mark.parametrize("reason", ["보유 중이라 승인", "매수 15명으로 승인", "평단 아래라 거부", "찬성 4/6"])
async def test_public_text_blocks_whole_request(root: Path, reason: str) -> None:
    response = await _post(_payload(await _judgment("000020"), await _judgment(reason=reason)))
    assert response.status_code == 422
    assert response.json() == {"error": "forbidden_public_text", "codes": ["000010"]}
    assert not (root / "plan_judgments").exists()


@pytest.mark.parametrize(("code", "changes", "error"), [
    ("000030", {}, "outside_plan_candidates"),
    ("000040", {}, "outside_plan_candidates"),
    ("000010", {"input_hash": "0" * 64}, "input_hash_mismatch"),
    ("000010", {"judged_at": f"{DAY}T17:06:00+09:00"}, "judged_at_in_future"),
], ids=["계획 없음", "기준일 다름", "해시 불일치", "미래 시각"])
async def test_rejects_judgment_of_other_input(code: str, changes: dict[str, Any], error: str) -> None:
    response = await _post(_payload(await _judgment(code, **changes)))
    assert (response.status_code, response.json()) == (422, {"error": error, "codes": [code]})


async def test_window_closes_at_next_open(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = _payload(await _judgment())
    _set_now(monkeypatch, "2026-06-02T09:00:00+09:00")
    assert (await _post(payload)).json() == {"error": "judgment_window_closed"}
    _set_now(monkeypatch, "2026-06-02T08:59:59+09:00")
    assert (await _post(payload)).status_code == 201


async def test_missing_or_corrupt_files(root: Path) -> None:
    assert (await _get(URL)).json() == {
        "status": "empty", "shadow": True, "date": None, "dates": [], "judgments": [],
    }
    payload = _payload(await _judgment())
    assert (await _post({**payload, "date": "2026-05-29"})).json() == {"error": "candidates_not_found"}

    path = root / "plan_judgments" / f"{DAY}.json"
    path.parent.mkdir()
    path.write_text("{", encoding="utf-8")
    for response in (await _get(URL), await _post(payload)):
        assert (response.status_code, response.json()) == (503, {"error": "plan_judgments_malformed"})
    assert path.read_text(encoding="utf-8") == "{", "손상 파일을 덮어쓰지 않는다"

    (root / "judge_history" / f"{DAY}.json").write_text("{}", encoding="utf-8")
    for response in (await _get("/api/plan-candidates", TOKEN), await _post(payload)):
        assert (response.status_code, response.json()) == (503, {"error": "judge_history_malformed"})


async def test_uses_muse_data_dir(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MUSE_DATA_DIR", str(root / "muse"))
    assert (await _post(_payload(await _judgment()))).status_code == 201
    assert (root / "muse" / "plan_judgments" / f"{DAY}.json").exists()


def _write_ledger(root: Path, hashes: dict[str, str]) -> None:
    base = {"name": "가나", "signal_date": DAY, "block_reasons": [], "entry": 10000, "stop": 9500, "target": 11000}
    trades = [{
        **base, "code": code, "trade_allowed": True, "input_hash": digest, "fill_date": "2026-06-02",
        "fill_price": 10000, "exit_date": "2026-06-04", "exit_price": price, "holding_days": 2,
        "reason": "target" if price > 10000 else "stop", "return_pct": (price / 10000 - 1) * 100 - 0.3,
    } for code, digest, price in (
        ("000010", hashes["000010"], 11000), ("000010", "f" * 64, 9500), ("000050", "e" * 64, 9500),
    )]
    (root / "plan_ledger.json").write_text(json.dumps({
        "schema_version": "1.0", "started_at": DAY, "last_run_date": "2026-06-05", "missing_dates": [],
        "active": [], "trades": trades, "unfilled": {"allowed": 0, "blocked": 1}, "void": {"allowed": 0, "blocked": 0},
        "dropped": [{"code": "000020", "signal_date": DAY, "trade_allowed": False,
                     "input_hash": hashes["000020"], "status": "unfilled"}],
    }))


async def test_performance_is_split_by_decision(root: Path) -> None:
    _write_ledger(root, await _hashes())
    before = (await _get("/api/plan-performance")).json()
    assert (before["decision_status"], before["decision_summary"]) == ("empty", None)

    await _post(_payload(await _judgment(), await _judgment("000020", decision="reject")))
    body = (await _get("/api/plan-performance")).json()
    assert body["decision_status"] == "ok"
    allowed = body["decision_summary"]["allowed"]
    assert (allowed["approve"]["trade_count"], allowed["approve"]["avg_return_pct"]) == (1, pytest.approx(9.7))
    assert allowed["none"]["trade_count"] == 2, "해시가 다른 계획은 무판정"
    assert body["decision_summary"]["blocked"]["reject"]["unfilled_count"] == 1
    assert sorted(t["decision"] or "" for t in body["recent_trades"]) == ["", "", "approve"]
    assert body["summary"] == before["summary"], "판정은 기존 집계를 바꾸지 않는다"

    # 다시 판정하면 캐시가 아니라 새 판정을 쓴다
    await _post(_payload(await _judgment(decision="reduce", judged_at=f"{DAY}T16:55:00+09:00")))
    body = (await _get("/api/plan-performance")).json()
    assert body["decision_summary"]["allowed"]["reduce"]["trade_count"] == 1


async def test_corrupt_judgments_do_not_hide_performance(root: Path) -> None:
    _write_ledger(root, await _hashes())
    (root / "plan_judgments").mkdir()
    (root / "plan_judgments" / f"{DAY}.json").write_text("[]", encoding="utf-8")
    response = await _get("/api/plan-performance")
    body = response.json()
    assert (response.status_code, body["decision_status"], body["decision_summary"]) == (200, "malformed", None)
    assert body["summary"]["allowed"]["trade_count"] == 3


async def test_public_get_hides_forbidden_reason_in_old_history(root: Path) -> None:
    assert (await _post(_payload(await _judgment()))).status_code == 201
    store = Store(root)
    saved = store.read("plan_judgments", DAY)
    saved["history"][0]["reason"] = "2차 목표가 +10%"  # 검사 규칙을 추가하기 전에 저장한 판정
    store.write("plan_judgments", saved, DAY)
    body = (await _get(f"{URL}?date={DAY}")).json()
    assert [row["reason"] for row in body["judgments"] + body["history"]] == ["", ""]
