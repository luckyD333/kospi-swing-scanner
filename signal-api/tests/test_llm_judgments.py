"""LLM 필터·가격 판정의 수신, 서버 검증, 종목별 공개 조회."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from app.main import app
from httpx import ASGITransport, AsyncClient, Response

TOKEN = "test-token"
CODE = "000010"
URL = "/api/llm-judgments"
FILTER = {"action": "limit_pullback", "win_prob": 58, "excludeCode": None}
PRICE = {"entry": 10009, "stop": 9591, "target": 10800, "chaseLimit": 10100, "win_prob": 55}
ADJUSTED = {"entry": 10000, "stop": 9600, "target": 10800, "chaseLimit": 10100}
SKIP = {"action": "skip", "win_prob": 30, "excludeCode": "market_headwind"}


@pytest.fixture(autouse=True)
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv("MUSE_DATA_DIR", raising=False)
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SIG_BORA_INGEST_TOKEN", TOKEN)
    return tmp_path


def _payload(**changes: Any) -> dict[str, Any]:
    changes.setdefault("state", {"stock": {"code": changes.get("code", CODE)}})
    return {
        "id": "req-1", "code": CODE, "name": "가나", "source": "final", "style": "swing",
        "filter": FILTER, "price": PRICE,
        "reason": "거래량을 동반한 돌파", "state_summary": "20일선 위에서 외국인 보유율 상승",
        "judged_at": "2026-06-01T10:05:00+09:00", "model": "test-model", "prompt_version": "filter-price-v1",
        **changes,
    }


def _strategy(strategy: str, timeframe: str, **changes: Any) -> dict[str, Any]:
    return _payload(**{
        "id": f"{strategy}-{timeframe}", "source": "strategy", "strategy": strategy, "timeframe": timeframe, **changes,
    })


async def _post(body: Any, token: str | None = TOKEN) -> Response:
    headers = {} if token is None else {"X-Sig-Bora-Token": token}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.post(URL, json=body, headers=headers)


async def _get(code: str = CODE) -> Response:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.get(f"{URL}/{code}")


async def test_store_and_read_public_fields(root: Path) -> None:
    response = await _post(_payload())
    body = response.json()
    assert response.status_code == 201
    assert (body["status"], body["id"], body["duplicate"], body["history_count"]) == ("stored", "req-1", False, 1)
    assert (body["passed"], body["reject_reasons"], body["prices"]) == (True, [], ADJUSTED)

    response = await _get()
    assert (response.status_code, response.headers["cache-control"]) == (200, "no-cache")
    body = response.json()
    assert (body["status"], body["code"], body["name"]) == ("ok", CODE, "가나")
    (row,) = body["judgments"]
    assert (row["source"], row["passed"], row["prices"]) == ("final", True, ADJUSTED)
    assert row["reason"] == "거래량을 동반한 돌파"
    # 추천과 모의 계좌 파일은 만들지 않는다 (SQLite DB는 이중 기록 대상이다)
    assert sorted(path.name for path in root.iterdir()) == ["llm_judgments", "sigbora.sqlite3"]


@pytest.mark.parametrize(("changes", "reasons", "win_prob", "action", "exclude_code"), [
    ({"filter": SKIP}, ["filter_skip"], 30, "skip", "market_headwind"),
    ({"filter": {**FILTER, "win_prob": 49}}, ["filter_win_prob_low"], 49, "limit_pullback", None),
    ({"price": None}, ["price_missing"], 58, "limit_pullback", None),
    ({"price": {**PRICE, "win_prob": 40}}, ["price_win_prob_low"], 40, "limit_pullback", None),
    ({"price": {**PRICE, "stop": 9000}}, ["stop_cap_exceeded", "rr_insufficient"], 55, "skip", "rr_insufficient"),
    (
        {"style": "day", "price": {**PRICE, "stop": 9500, "target": 11000}},
        ["stop_cap_exceeded"], 55, "limit_pullback", None,
    ),
    ({"price": {**PRICE, "entry": "10000"}}, ["price_invalid:entry"], 58, "limit_pullback", None),
    ({"filter": {**FILTER, "win_prob": "90"}}, ["filter_invalid:win_prob"], None, None, None),
    ({"filter": None}, ["filter_invalid:response"], None, None, None),
], ids=["skip", "필터 승률", "가격 없음", "가격 승률", "손절폭·손익비", "단타 손절폭", "문자열 가격", "문자열 승률", "필터 없음"])
async def test_rejected_judgment_is_stored_as_rejected(
    changes: dict[str, Any], reasons: list[str], win_prob: float | None, action: str | None, exclude_code: str | None,
) -> None:
    """서버가 다시 검증한 결과로 탈락을 정한다. 쓸 수 있는 가격을 보냈으면 탈락과 함께 공개한다."""
    response = await _post(_payload(**changes))
    body = response.json()
    assert (response.status_code, body["passed"], body["reject_reasons"]) == (201, False, reasons)
    unpriced = reasons[0].startswith("price_missing") or reasons[0].startswith("price_invalid")
    assert (body["prices"] is None) == unpriced
    (public,) = (await _get()).json()["judgments"]
    assert (public["passed"], public["reject_reasons"], public["prices"]) == (False, reasons, body["prices"])
    assert (public["win_prob"], public["action"], public["excludeCode"]) == (win_prob, action, exclude_code)


@pytest.mark.parametrize("changes", [
    {"passed": True}, {"result": {"passed": True}}, {"rr": 3.0},
    {"filter": {**SKIP, "passed": True}}, {"price": {**PRICE, "filter_passed": True}},
], ids=str)
async def test_sender_cannot_claim_pass(root: Path, changes: dict[str, Any]) -> None:
    assert (await _post(_payload(**changes))).status_code == 422
    assert not (root / "llm_judgments").exists()


@pytest.mark.parametrize("field", [
    "holding", "avg_price", "quantity", "account", "votes", "expert1_votes", "judges24", "votes_detail",
])
@pytest.mark.parametrize("place", ["", "filter", "price"])
async def test_private_and_vote_fields_are_rejected(root: Path, field: str, place: str) -> None:
    body = _payload()
    if place:
        body[place] = {**body[place], field: 1}
    else:
        body[field] = 1
    assert (await _post(body)).status_code == 422
    assert not (root / "llm_judgments").exists()


@pytest.mark.parametrize("field", ["reason", "state_summary", "name", "strategy"])
@pytest.mark.parametrize("text", ["보유 중이라 유지", "평단 아래라 제외", "매수 15명으로 통과", "찬성 4/6"])
async def test_private_text_is_rejected(root: Path, field: str, text: str) -> None:
    response = await _post(_payload(**{field: text}))
    assert (response.status_code, response.json()) == (422, {"error": "forbidden_public_text"})
    assert not (root / "llm_judgments").exists()


@pytest.mark.parametrize("changes", [
    {"code": "../abc"}, {"code": "12345"}, {"id": " "}, {"source": "other"}, {"style": "long"}, {"reason": ""},
    {"reason": "가" * 501}, {"judged_at": "2026-06-01"}, {"timeframe": "일봉"}, {"model": ""},
    {"source": "strategy"}, {"source": "strategy", "strategy": "strategy_one_d_v2"}, {"filter": "skip"},
], ids=str)
async def test_schema_rejects(root: Path, changes: dict[str, Any]) -> None:
    assert (await _post(_payload(**changes))).status_code == 422
    assert not (root / "llm_judgments").exists()


async def test_future_judgment_is_rejected() -> None:
    response = await _post(_payload(judged_at="2999-01-01T09:00:00+09:00"))
    assert (response.status_code, response.json()) == (422, {"error": "judged_at_in_future"})


async def test_auth(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for token in (None, "wrong"):
        assert (await _post(_payload(), token)).status_code == 401
    monkeypatch.delenv("SIG_BORA_INGEST_TOKEN")
    response = await _post(_payload())
    assert (response.status_code, response.json()) == (503, {"error": "muse_ingest_not_configured"})
    assert not (root / "llm_judgments").exists()


async def test_retry_is_stored_once_and_conflict_keeps_original(root: Path) -> None:
    rejected = _payload(price={**PRICE, "target": 10100})
    first = (await _post(rejected)).json()
    assert (first["passed"], first["reject_reasons"]) == (False, ["rr_insufficient"])
    path = root / "llm_judgments" / f"{CODE}.json"
    before = path.read_bytes()
    again = (await _post(rejected)).json()
    assert again == {**first, "duplicate": True}
    # 탈락한 요청의 id 로 가격만 바꿔 통과시킬 수 없다
    conflict = await _post(_payload(price={**PRICE, "target": 12000}))
    assert (conflict.status_code, conflict.json()) == (409, {"error": "judgment_conflict"})
    assert path.read_bytes() == before


async def test_concurrent_posts_keep_every_judgment(root: Path) -> None:
    responses = await asyncio.gather(*(_post(_payload(id=f"req-{i % 5}")) for i in range(10)))
    assert {response.status_code for response in responses} == {201}
    assert sum(response.json()["duplicate"] for response in responses) == 5
    stored = json.loads((root / "llm_judgments" / f"{CODE}.json").read_text(encoding="utf-8"))
    assert sorted(row["judgment"]["id"] for row in stored["history"]) == [f"req-{i}" for i in range(5)]


async def test_failed_write_keeps_previous_file(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    await _post(_payload())
    path = root / "llm_judgments" / f"{CODE}.json"
    before = path.read_bytes()

    def fail(*args: Any) -> None:
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr("os.replace", fail)
        with pytest.raises(OSError):
            await _post(_payload(id="req-2"))
    assert path.read_bytes() == before
    assert not list(path.parent.glob("*.tmp")) and not list(path.parent.glob(".*.tmp"))
    assert (await _post(_payload(id="req-2"))).json()["history_count"] == 2


async def test_latest_per_source_with_final_first() -> None:
    """출처·전략·시간봉마다 판정 시각이 가장 늦은 1건을 주고, 최종 추천은 오래됐어도 맨 앞에 둔다."""
    for body in (
        _payload(id="final-new", reason="새 최종", judged_at="2026-06-01T09:45:00+09:00"),
        _payload(id="final-old", reason="이전 최종", judged_at="2026-06-01T08:45:00+09:00"),
        _strategy("strategy_one_d_v2", "1D", judged_at="2026-06-01T10:00:00+09:00"),
        _strategy("strategy_one_1h_v2", "1h", judged_at="2026-06-01T12:00:00+09:00"),
        _strategy("strategy_six_channel_grid", "1D", judged_at="2026-06-01T11:00:00+09:00"),
        _strategy("strategy_one_d_v2", "1D", id="retry", filter=SKIP, judged_at="2026-06-01T13:00:00+09:00"),
    ):
        assert (await _post(body)).status_code == 201
    judgments = (await _get()).json()["judgments"]
    assert [(j["source"], j["strategy"], j["timeframe"], j["passed"]) for j in judgments] == [
        ("final", None, None, True),
        ("strategy", "strategy_one_d_v2", "1D", False),
        ("strategy", "strategy_one_1h_v2", "1h", True),
        ("strategy", "strategy_six_channel_grid", "1D", True),
    ]
    assert judgments[0]["reason"] == "새 최종", "수신 순서가 아니라 판정 시각이 기준"


async def test_empty_and_invalid_ticker() -> None:
    assert (await _get()).json() == {"status": "empty", "code": CODE, "name": None, "judgments": []}
    assert (await _get("abc")).status_code == 422


async def test_code_is_case_insensitive() -> None:
    await _post(_payload(code="0046a0"))
    for code in ("0046a0", "0046A0"):
        body = (await _get(code)).json()
        assert (body["code"], len(body["judgments"])) == ("0046A0", 1)


@pytest.mark.parametrize("text", ["{", "[]", '{"code": "000020", "history": []}'])
async def test_corrupt_file_is_not_overwritten(root: Path, text: str) -> None:
    path = root / "llm_judgments" / f"{CODE}.json"
    path.parent.mkdir()
    path.write_text(text, encoding="utf-8")
    for response in (await _get(), await _post(_payload())):
        assert (response.status_code, response.json()) == (503, {"error": "llm_judgments_malformed"})
    assert path.read_text(encoding="utf-8") == text


# ---- 승인 계약: 필터(passed·win_prob·reason), 가격(action·*Price·chaseLimit·excludeCode·reason·win_prob) ----

APPROVED_FILTER = {"passed": True, "win_prob": 70, "reason": "필터 근거"}
APPROVED_PRICE = {
    "action": "enter_now", "entryPrice": 10009, "chaseLimit": 10100, "stopPrice": 9591, "targetPrice": 10800,
    "excludeCode": None, "reason": "가격 근거", "win_prob": 55,
}
STATE = {
    "schema_version": "1.1", "timeframe": "10m", "missing": [],
    # 뉴스 원문은 공개하지 않으므로 공개 문장 검사 대상이 아니다
    "stock": {"code": CODE, "news": [{"title": "국민연금, 지분 100만주 보유"}]},
}


def _approved(filter_changes: dict[str, Any] | None = None, **price_changes: Any) -> dict[str, Any]:
    body = _payload(
        filter={**APPROVED_FILTER, **(filter_changes or {})}, price={**APPROVED_PRICE, **price_changes}, state=STATE,
    )
    del body["reason"]
    return body


def _stored(root: Path) -> list[dict[str, Any]]:
    return json.loads((root / "llm_judgments" / f"{CODE}.json").read_text(encoding="utf-8"))["history"]


async def test_approved_responses_and_state_are_kept_privately(root: Path) -> None:
    """P1-5, P1-9, P1-13, P1-14"""
    body = _approved()
    response = await _post(body)
    assert (response.status_code, response.json()["passed"], response.json()["prices"]) == (201, True, ADJUSTED)
    assert "state" not in response.json()
    (row,) = _stored(root)
    assert {key: row["judgment"][key] for key in ("filter", "price", "state")} == {
        "filter": APPROVED_FILTER, "price": APPROVED_PRICE, "state": STATE,
    }
    assert row["result"]["passed"] is True

    response = await _get()
    (public,) = response.json()["judgments"]
    assert set(public) == {
        "source", "strategy", "timeframe", "style", "passed", "reject_reasons", "prices", "win_prob", "action",
        "excludeCode", "reason", "state_summary", "judged_at",
        "input_price", "input_as_of", "result_status", "has_data_error", "expired", "delayed",
        "held", "held_at", "disclosure_status", "fundamentals_injected",
    }
    assert (public["win_prob"], public["action"]) == (55, "enter_now")
    assert (public["reason"], public["state_summary"]) == ("가격 근거", body["state_summary"])
    assert "국민연금" not in response.text


@pytest.mark.parametrize("code", [
    "overheated_chase", "market_headwind", "low_liquidity", "disclosure_risk", "rr_insufficient", "support_unclear",
    "other",
])
async def test_price_skip_is_rejected_with_its_code(code: str) -> None:
    """P0-4, P1-6"""
    body = (await _post(_approved(action="skip", excludeCode=code))).json()
    assert (body["passed"], body["reject_reasons"], body["prices"]["entry"]) == (False, ["price_skip"], 10000)
    (public,) = (await _get()).json()["judgments"]
    assert (public["action"], public["excludeCode"], public["reason"]) == ("skip", code, "가격 근거")


async def test_insufficient_rr_is_recorded_as_skip_with_original(root: Path) -> None:
    """P1-8"""
    await _post(_approved(targetPrice=10100))
    (row,) = _stored(root)
    assert (row["result"]["action"], row["result"]["excludeCode"]) == ("skip", "rr_insufficient")
    assert row["judgment"]["price"] == {**APPROVED_PRICE, "targetPrice": 10100}
    (public,) = (await _get()).json()["judgments"]
    assert (public["action"], public["excludeCode"], public["prices"]["target"]) == ("skip", "rr_insufficient", 10100)


async def test_filter_rejection_shows_filter_values() -> None:
    """P1-9, P1-14"""
    await _post({**_approved({"passed": False, "win_prob": 30}), "price": None})
    (public,) = (await _get()).json()["judgments"]
    assert (public["passed"], public["reject_reasons"]) == (False, ["filter_skip"])
    assert (public["win_prob"], public["reason"]) == (30, "필터 근거")


async def test_chase_limit_is_checked_before_tick_adjustment() -> None:
    """P1-7"""
    body = (await _post(_approved(chaseLimit=10005))).json()
    assert body["reject_reasons"] == ["chase_limit_below_entry"]


@pytest.mark.parametrize("text", ["현재 100주 갖고 있어", "24인 중 15인이 매수 의견"])
@pytest.mark.parametrize("place", ["reason", "state_summary", "filter", "price"])
async def test_holding_and_vote_sentences_are_rejected(root: Path, place: str, text: str) -> None:
    """P0-3"""
    body = _approved()
    body[place] = {**body[place], "reason": text} if place in ("filter", "price") else text
    response = await _post(body)
    assert (response.status_code, response.json()) == (422, {"error": "forbidden_public_text"})
    assert not (root / "llm_judgments").exists()


@pytest.mark.parametrize(("changes", "error"), [
    ({"state": {**STATE, "holding": 100}}, "invalid_state"),
    ({"state": {**STATE, "stock": {"code": CODE, "avg_price": 9000}}}, "invalid_state"),
    ({"state_summary": None}, "state_summary_required"),
], ids=["보유 수량", "평단", "상태 요약 없음"])
async def test_state_and_summary_are_checked(root: Path, changes: dict[str, Any], error: str) -> None:
    """P1-13, P1-14"""
    response = await _post({**_approved(), **changes})
    assert (response.status_code, response.json()) == (422, {"error": error})
    assert not (root / "llm_judgments").exists()


async def test_retry_with_other_state_conflicts(root: Path) -> None:
    """P1-13"""
    assert (await _post(_approved())).json()["duplicate"] is False
    assert (await _post(_approved())).json()["duplicate"] is True
    changed = await _post({**_approved(), "state": {**STATE, "timeframe": "1D"}})
    assert (changed.status_code, changed.json()) == (409, {"error": "judgment_conflict"})
    assert len(_stored(root)) == 1


@pytest.mark.parametrize("price", [{**APPROVED_PRICE, "entry": 10000}, {**APPROVED_PRICE, "quantity": 100}], ids=str)
async def test_unknown_or_mixed_price_fields_are_rejected(price: dict[str, Any]) -> None:
    """P1-5"""
    assert (await _post({**_approved(), "price": price})).status_code == 422


async def test_uses_muse_data_dir(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MUSE_DATA_DIR", str(root / "muse"))
    assert (await _post(_payload())).status_code == 201
    assert (root / "muse" / "llm_judgments" / f"{CODE}.json").exists()
