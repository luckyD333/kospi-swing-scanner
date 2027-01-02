"""core/llm_judgment: 응답 형식 검증, 호가 보정, 가격 규칙. 경계값은 fixtures/llm_prices.json 을 함께 쓴다."""
from __future__ import annotations

import asyncio
import json
import math
import re
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import httpx
import pytest

from core.llm_judgment import (
    EXCLUDE_CODES,
    JudgmentError,
    ValidationResult,
    parse_filter_judgment,
    parse_price_judgment,
    round_krx_tick,
    validate_judgment,
)
from core.store import Store

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((Path(__file__).parent / "fixtures" / "llm_prices.json").read_text(encoding="utf-8"))
FILTER = {"action": "enter_now", "win_prob": 60, "excludeCode": None}
PRICE = {"entry": 10000, "stop": 9600, "target": 10600, "win_prob": 60}


@pytest.mark.parametrize("case", CASES["ticks"], ids=lambda c: str(c["price"]))
def test_round_krx_tick(case: dict) -> None:
    down, up = round_krx_tick(case["price"], "down"), round_krx_tick(case["price"], "up")
    assert (down, up) == (case["down"], case["up"])
    assert type(down) is int and type(up) is int


@pytest.mark.parametrize("case", CASES["judgments"], ids=lambda c: c["name"])
def test_price_rules(case: dict) -> None:
    result = validate_judgment(
        {**FILTER, "win_prob": case["filter_win_prob"]},
        {**case["input"], "win_prob": case["price_win_prob"]},
        case["style"],
    )
    assert result.passed is case["passed"]
    assert list(result.reasons) == case["reasons"]
    assert asdict(result.prices) == case["prices"]


def test_rr_is_computed_from_adjusted_prices() -> None:
    raw = {"entry": 10009, "stop": 9591, "target": 10609, "win_prob": 60}
    assert validate_judgment(FILTER, raw, "swing").rr == 1.5
    assert validate_judgment(FILTER, {**PRICE, "stop": 10000}, "swing").rr is None


@pytest.mark.parametrize("bad", [None, "60", True, -0.1, 100.1, math.nan, math.inf, 10**400])
def test_win_prob_must_be_a_number_between_0_and_100(bad: object) -> None:
    for parse, raw in ((parse_filter_judgment, FILTER), (parse_price_judgment, PRICE)):
        with pytest.raises(JudgmentError) as caught:
            parse({**raw, "win_prob": bad})
        assert caught.value.fields == ("win_prob",)


def test_win_prob_is_required_and_accepts_both_ends() -> None:
    for parse, raw in ((parse_filter_judgment, FILTER), (parse_price_judgment, PRICE)):
        with pytest.raises(JudgmentError):
            parse({k: v for k, v in raw.items() if k != "win_prob"})
        assert [parse({**raw, "win_prob": p}).win_prob for p in (0, 100)] == [0, 100]


def test_exclude_codes_are_seven_and_only_valid_with_skip() -> None:
    assert len(set(EXCLUDE_CODES)) == 7
    for code in EXCLUDE_CODES:
        skipped = {"action": "skip", "win_prob": 30, "excludeCode": code}
        assert parse_filter_judgment(skipped).excludeCode == code
        with pytest.raises(JudgmentError):
            parse_filter_judgment({**skipped, "action": "enter_now"})
    for code in (None, "unknown", ["downtrend"]):
        with pytest.raises(JudgmentError) as caught:
            parse_filter_judgment({"action": "skip", "win_prob": 30, "excludeCode": code})
        assert caught.value.fields == ("excludeCode",)


@pytest.mark.parametrize("action", ["enter_now", "limit_pullback"])
def test_entry_actions_can_pass(action: str) -> None:
    assert validate_judgment({**FILTER, "action": action}, PRICE, "swing").passed


def test_skip_fails_with_its_code_and_keeps_prices() -> None:
    result = validate_judgment({"action": "skip", "win_prob": 80, "excludeCode": EXCLUDE_CODES[0]}, PRICE, "swing")
    assert (result.passed, result.reasons, result.excludeCode) == (False, ("filter_skip",), EXCLUDE_CODES[0])
    assert (result.prices.entry, result.prices.stop, result.prices.target) == (10000, 9600, 10600)


@pytest.mark.parametrize("price_raw", [
    None, [], {**PRICE, "entry": "10000"}, {**PRICE, "stop": 10000}, {**PRICE, "stop": -5}, {**PRICE, "target": 9000},
])
def test_skip_drops_unusable_prices(price_raw: object) -> None:
    result = validate_judgment({"action": "skip", "win_prob": 80, "excludeCode": "other"}, price_raw, "swing")
    assert (result.reasons, result.prices) == (("filter_skip",), None)


@pytest.mark.parametrize(("filter_raw", "price_raw", "reasons"), [
    (None, PRICE, ("filter_invalid:response",)),
    ("enter_now", PRICE, ("filter_invalid:response",)),
    ({}, PRICE, ("filter_invalid:action", "filter_invalid:win_prob")),
    ({**FILTER, "action": "buy"}, PRICE, ("filter_invalid:action",)),
    (FILTER, None, ("price_missing",)),
    (FILTER, [], ("price_invalid:response",)),
    (FILTER, {"win_prob": 60}, ("price_invalid:entry", "price_invalid:stop", "price_invalid:target")),
    (FILTER, {**PRICE, "stop": "9600"}, ("price_invalid:stop",)),
    (FILTER, {**PRICE, "chaseLimit": "10100"}, ("price_invalid:chaseLimit",)),
    ({**FILTER, "win_prob": 40}, None, ("filter_win_prob_low", "price_missing")),
])
def test_malformed_responses_fail(filter_raw: object, price_raw: object, reasons: tuple) -> None:
    result = validate_judgment(filter_raw, price_raw, "swing")
    assert (result.passed, result.reasons, result.prices is None) == (False, reasons, price_raw is not PRICE)


def test_unknown_style_is_a_caller_error() -> None:
    with pytest.raises(ValueError):
        validate_judgment(FILTER, PRICE, "scalp")


# ---- 승인 계약: 필터(passed·win_prob·reason), 가격(action·*Price·chaseLimit·excludeCode·reason·win_prob) ----

APPROVED_CODES = [
    "overheated_chase", "market_headwind", "low_liquidity", "disclosure_risk", "rr_insufficient", "support_unclear",
    "other",
]
APPROVED_FILTER = {"passed": True, "win_prob": 70, "reason": "필터 근거"}
APPROVED_PRICE = {
    "action": "limit_pullback", "entryPrice": 10000, "chaseLimit": 10100, "stopPrice": 9600, "targetPrice": 10800,
    "excludeCode": None, "reason": "가격 근거", "win_prob": 55,
}


def _approved(filter_changes: dict | None = None, **price_changes: object) -> ValidationResult:
    return validate_judgment(
        {**APPROVED_FILTER, **(filter_changes or {})}, {**APPROVED_PRICE, **price_changes}, "swing",
    )


def test_approved_contract_passes_with_price_judgment_as_final() -> None:
    """P1-5, P1-9: 승률과 근거는 더 높은 필터 값이 있어도 가격 판정의 값이다."""
    result = _approved()
    assert (result.passed, result.reasons, result.action, result.excludeCode) == (True, (), "limit_pullback", None)
    assert asdict(result.prices) == {"entry": 10000, "stop": 9600, "target": 10800, "chaseLimit": 10100}
    assert (result.win_prob, result.reason) == (55, "가격 근거")
    assert _approved({"win_prob": 51}, win_prob=80).win_prob == 80, "낮은 쪽이 아니라 가격 판정이 최종"


@pytest.mark.parametrize("changes", [{"passed": False}, {"win_prob": 49}], ids=["제외", "승률 미달"])
def test_filter_failure_shows_filter_values(changes: dict) -> None:
    """P1-9: 필터에서 탈락하면 가격 판정이 있어도 필터의 승률과 근거를 쓴다."""
    result = _approved(changes, win_prob=90)
    assert not result.passed
    assert (result.win_prob, result.reason) == (changes.get("win_prob", 70), "필터 근거")


@pytest.mark.parametrize("code", APPROVED_CODES)
def test_price_skip_never_passes_and_keeps_code(code: str) -> None:
    """P0-4, P1-6: 규칙을 모두 만족하는 가격이 있어도 skip 이면 탈락이다."""
    for prices in ({}, {"entryPrice": None, "chaseLimit": None, "stopPrice": None, "targetPrice": None}):
        result = _approved(action="skip", excludeCode=code, **prices)
        assert (result.passed, result.reasons, result.action, result.excludeCode, result.prices is None) == (
            False, ("price_skip",), "skip", code, bool(prices),
        )


def test_malformed_price_skip_still_fails_with_its_code() -> None:
    """P0-4"""
    result = _approved(action="skip", excludeCode="disclosure_risk", win_prob="55")
    assert (result.passed, result.reasons, result.action, result.excludeCode) == (
        False, ("price_invalid:win_prob",), "skip", "disclosure_risk",
    )


def test_exclude_code_lists_match_everywhere() -> None:
    """P1-6: core, 웹, 문서가 같은 7종을 쓴다."""
    assert sorted(EXCLUDE_CODES) == sorted(APPROVED_CODES)
    web = (ROOT / "signal-web/src/lib/llm-judgments.ts").read_text(encoding="utf-8")
    labels = re.search(r"const EXCLUDES[^{]*\{(.*?)\n\};", web, re.DOTALL).group(1)
    contract = (ROOT / "docs/llm-judgments.md").read_text(encoding="utf-8")
    table = contract.split("`excludeCode`는 다음 7종이다.")[1].split("\n\n")[1]
    prompt = (ROOT / "docs/llm-agent.md").read_text(encoding="utf-8")
    prompt = prompt.split("excludeCode (skip 이 아니면 null)\n")[1].split("\n\n")[0]
    for listed in (
        re.findall(r"^\s*(\w+):", labels, re.MULTILINE),
        re.findall(r"^\| `(\w+)`", table, re.MULTILINE),
        re.findall(r"^- (\w+):", prompt, re.MULTILINE),
    ):
        assert sorted(listed) == sorted(APPROVED_CODES)


def test_submitted_chase_limit_below_entry_fails_even_if_ticks_match() -> None:
    """P1-7: 10,005 와 10,009 는 둘 다 10,000 으로 보정된다."""
    result = _approved(entryPrice=10009, chaseLimit=10005)
    assert (result.prices.chaseLimit, result.prices.entry) == (10000, 10000)
    assert (result.passed, result.reasons) == (False, ("chase_limit_below_entry",))
    assert _approved(entryPrice=10005, chaseLimit=10005).passed


def test_insufficient_rr_becomes_skip_without_touching_the_response() -> None:
    """P1-8"""
    raw = {**APPROVED_PRICE, "action": "enter_now", "targetPrice": 10590}
    before = dict(raw)
    result = validate_judgment(APPROVED_FILTER, raw, "swing")
    assert (result.passed, result.reasons) == (False, ("rr_insufficient",))
    assert (result.action, result.excludeCode) == ("skip", "rr_insufficient")
    assert raw == before
    other = _approved(stopPrice=9100, targetPrice=12000)
    assert (other.reasons, other.action, other.excludeCode) == (("stop_cap_exceeded",), "limit_pullback", None)


@pytest.mark.parametrize(("filter_changes", "price_changes", "reasons"), [
    ({"passed": "true"}, {}, ("filter_invalid:passed",)),
    ({"reason": " "}, {}, ("filter_invalid:reason",)),
    ({}, {"action": "buy"}, ("price_invalid:action",)),
    ({}, {"entryPrice": "10000"}, ("price_invalid:entryPrice",)),
    ({}, {"excludeCode": "other"}, ("price_invalid:excludeCode",)),
    ({}, {"action": "skip", "excludeCode": "downtrend"}, ("price_invalid:excludeCode",)),
    ({}, {"action": "skip", "excludeCode": None}, ("price_invalid:excludeCode",)),
    ({}, {"reason": None}, ("price_invalid:reason",)),
])
def test_approved_contract_violations(filter_changes: dict, price_changes: dict, reasons: tuple) -> None:
    result = _approved(filter_changes, **price_changes)
    assert (result.passed, result.reasons) == (False, reasons)


# ---- 문서의 전송 예시를 signal-api 로 보내 저장·공개까지 확인한다 ----

API_URL = "/api/llm-judgments"


def _doc_example() -> dict:
    text = (ROOT / "docs/llm-agent.md").read_text(encoding="utf-8")
    return json.loads(re.search(r"```json\n(.*?)```", text, re.DOTALL).group(1))


@pytest.fixture
def call_api(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., httpx.Response]:
    monkeypatch.syspath_prepend(str(ROOT / "signal-api"))
    from app.main import app

    monkeypatch.delenv("MUSE_DATA_DIR", raising=False)
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SIG_BORA_INGEST_TOKEN", "test-token")

    def call(method: str, url: str, body: dict | None = None) -> httpx.Response:
        async def send() -> httpx.Response:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                return await client.request(method, url, json=body, headers={"X-Sig-Bora-Token": "test-token"})

        return asyncio.run(send())

    return call


def test_documented_payload_is_stored_and_published(call_api: Callable[..., httpx.Response], tmp_path: Path) -> None:
    """P1-5, P1-13, P1-14: 원문과 상태는 비공개로 저장하고, 근거와 상태 요약은 공개한다."""
    body = {**_doc_example(), "judged_at": "2026-06-01T10:05:00+09:00"}
    posted = call_api("POST", API_URL, body)
    assert (posted.status_code, posted.json()["passed"]) == (201, True)

    (stored,) = json.loads((tmp_path / "llm_judgments/005930.json").read_text(encoding="utf-8"))["history"]
    assert {key: stored["judgment"][key] for key in ("filter", "price", "state")} == {
        key: body[key] for key in ("filter", "price", "state")
    }
    assert stored["result"]["passed"] is True

    (public,) = call_api("GET", f"{API_URL}/005930").json()["judgments"]
    assert (public["reason"], public["state_summary"]) == (body["price"]["reason"], body["state_summary"])
    assert (public["win_prob"], public["action"]) == (55, "limit_pullback")
    assert not {"state", "filter", "price", "model"} & set(public)


@pytest.mark.parametrize(("text", "status"), [
    ("target20", 201),
    ("TARGET_2 12000", 422),
    ("현재 100주 갖고 있어", 422),
    ("1,000주를 가지고 있다", 422),
    ("24인 중 15인이 매수 의견", 422),
    ("24명 가운데 15명이 찬성", 422),
    ("외국인 보유율 상승", 201),
    ("원천 기술을 갖고 있는 기업", 201),
    ("RSI 30인 매수 구간", 201),
    ("52주 신고가 돌파", 201),
])
def test_public_text_check(call_api: Callable[..., httpx.Response], text: str, status: int) -> None:
    """P0-3: 공개 문장은 두 응답의 reason 까지 검사한다."""
    example = {**_doc_example(), "judged_at": "2026-06-01T10:05:00+09:00"}
    for i, body in enumerate((
        {**example, "state_summary": text},
        {**example, "reason": text},
        {**example, "price": {**example["price"], "reason": text}},
        {**example, "filter": {**example["filter"], "reason": text}},
    )):
        response = call_api("POST", API_URL, {**body, "id": f"req-{i}"})
        assert response.status_code == status, response.text
        if status == 422:
            assert response.json() == {"error": "forbidden_public_text"}


def test_final_top10_doc_keeps_recommendation_prices() -> None:
    """P0-2: 추천 가격에 LLM 가격을 넣으라는 매핑이 없고, 청산 가격 불변을 밝힌다."""
    text = (ROOT / "docs/muse-final-top10-llm.md").read_text(encoding="utf-8")
    (mapping,) = re.findall(r"^\| `entry`, `stop`, `target` \| (.*) \|$", text, re.MULTILINE)
    assert "LLM 가격을 넣지 않는다" in mapping
    assert "기존 AI 계좌의 청산 가격은 바뀌지 않는다" in text
    assert "POST /api/llm-judgments" in text


# ---- recheck 회귀 ----

LEGACY_FILTER = {"action": "enter_now", "win_prob": 60, "excludeCode": None}
LEGACY_PRICE = {"entry": 10000, "stop": 9600, "target": 10800, "win_prob": 55}


def _body(**changes: object) -> dict:
    return {**_doc_example(), "judged_at": "2026-06-01T10:05:00+09:00", **changes}


@pytest.mark.parametrize(("text", "status"), [
    ("현재 100주 매수한 상태", 422),
    ("100여 주를 매수해 둔 상태", 422),
    ("찬성은 총 15명, 반대는 총 9명", 422),
    ("찬성한 전문가는 모두 15명", 422),
    ("매수는 총 15명", 422),
    ("외국인이 100만 주를 샀고 나는 100주를 샀다", 422),
    ("외국인이 파는 동안 100주 샀다", 422),
    ("외국인이 판 물량을 100주 샀다", 422),
    ("개인적으로 100주 샀다", 422),
    ("외국인이 100만 주를 샀다", 201),
    ("외국인이 최근 3일간 100만 주를 순매수했다", 201),
    ("외국인과 기관이 각각 1,000,000주를 매수한 상태", 201),
    ("개인이 50만 주를 샀다", 201),
    ("100만 주를 매수한 외국인", 201),
    ("외국인 매수는 12/24 이후 둔화", 201),
    # 패턴을 바꾸기 전부터 막거나 허용하던 문장
    ("매수 15인", 422),
    ("15/24인 매수", 422),
    ("매수 9/24", 422),
    ("찬성 의견 4명", 422),
    ("백 주 정도 들고 간다", 422),
    ("기관이 100만주 매수했다", 201),
    ("외국인 매수 5일 연속", 201),
    ("매수 3/4분기 실적", 201),
    ("기관 매도 12/24 이후 둔화", 201),
])
def test_trades_are_private_unless_the_market_made_them(
    call_api: Callable[..., httpx.Response], text: str, status: int,
) -> None:
    """P0-3, 신규 P1-3"""
    response = call_api("POST", API_URL, _body(state_summary=text))
    assert response.status_code == status, response.text


@pytest.mark.parametrize(("state", "error"), [
    ({}, "invalid_state"),
    ({"schema_version": "1.1"}, "state_code_mismatch"),
    ({"stock": {}}, "state_code_mismatch"),
    ({"stock": {"code": "000660"}}, "state_code_mismatch"),
], ids=["빈 객체", "종목 없음", "코드 없음", "다른 종목"])
def test_state_must_describe_the_judged_stock(
    call_api: Callable[..., httpx.Response], tmp_path: Path, state: dict, error: str,
) -> None:
    """P1-13"""
    response = call_api("POST", API_URL, _body(state=state))
    assert (response.status_code, response.json()) == (422, {"error": error})
    assert not (tmp_path / "llm_judgments").exists()


def test_judgment_without_state_is_recorded_as_rejected(call_api: Callable[..., httpx.Response]) -> None:
    """P1-13: state 를 보내지 않으면 두 응답이 모두 맞아도 탈락이다. 가격은 표시한다."""
    without_state = {key: value for key, value in _body().items() if key != "state"}
    for body in (without_state, _body(id="null", state=None)):
        response = call_api("POST", API_URL, body)
        assert response.status_code == 201
        outcome = response.json()
        assert (outcome["passed"], outcome["reject_reasons"]) == (False, ["state_missing"])
        assert outcome["prices"]["entry"] == 10000
    (public,) = call_api("GET", f"{API_URL}/005930").json()["judgments"]
    assert (public["passed"], public["reject_reasons"]) == (False, ["state_missing"])
    assert public["prices"] == outcome["prices"]
    web = (ROOT / "signal-web/src/lib/llm-judgments.ts").read_text(encoding="utf-8")
    assert "state_missing:" in web, "웹이 사유를 한국어로 표시한다"


@pytest.mark.parametrize(("filter_raw", "price_raw"), [
    (LEGACY_FILTER, LEGACY_PRICE), (LEGACY_FILTER, APPROVED_PRICE), (APPROVED_FILTER, LEGACY_PRICE),
], ids=["이전 형식", "필터만 이전", "가격만 이전"])
def test_legacy_responses_need_a_reason(
    call_api: Callable[..., httpx.Response], filter_raw: dict, price_raw: dict,
) -> None:
    """P1-14"""
    response = call_api("POST", API_URL, _body(filter=filter_raw, price=price_raw))
    assert (response.status_code, response.json()) == (422, {"error": "reason_required"})


@pytest.mark.parametrize(("price_raw", "action"), [(LEGACY_PRICE, "enter_now"), (APPROVED_PRICE, "limit_pullback")])
def test_legacy_filter_with_a_reason_still_passes(
    call_api: Callable[..., httpx.Response], price_raw: dict, action: str,
) -> None:
    body = _body(filter=LEGACY_FILTER, price=price_raw, reason="지지선 확인")
    assert call_api("POST", API_URL, body).json()["passed"] is True
    (public,) = call_api("GET", f"{API_URL}/005930").json()["judgments"]
    assert (public["action"], public["reason"]) == (action, "지지선 확인")


def test_mixed_formats_cannot_pass_without_an_action(call_api: Callable[..., httpx.Response]) -> None:
    """신규 P1-1: passed 만 있는 필터와 action 없는 이전 가격을 섞으면 진입 판단이 어디에도 없다."""
    result = validate_judgment(APPROVED_FILTER, LEGACY_PRICE, "swing")
    assert (result.passed, result.reasons, result.prices) == (False, ("price_invalid:action",), None)
    body = _body(filter=APPROVED_FILTER, price=LEGACY_PRICE, reason="지지선 확인")
    assert call_api("POST", API_URL, body).json()["reject_reasons"] == ["price_invalid:action"]


@pytest.mark.parametrize(("filter_raw", "price_raw", "result", "shown"), [
    (LEGACY_FILTER, LEGACY_PRICE, {"passed": True, "reasons": []}, (55, "enter_now", None)),
    (
        LEGACY_FILTER, {**LEGACY_PRICE, "target": 10100}, {"passed": False, "reasons": ["rr_insufficient"]},
        (55, "skip", "rr_insufficient"),
    ),
    (
        {"action": "skip", "win_prob": 30, "excludeCode": "other"}, None,
        {"passed": False, "reasons": ["filter_skip"], "excludeCode": "other"}, (30, "skip", "other"),
    ),
    (None, None, {"passed": False, "reasons": ["filter_invalid:response"]}, (None, None, None)),
], ids=["통과", "손익비 미달", "필터 제외", "복원 불가"])
def test_ledger_rows_saved_before_the_fix_show_restored_values(
    call_api: Callable[..., httpx.Response], tmp_path: Path, filter_raw: dict | None, price_raw: dict | None,
    result: dict, shown: tuple,
) -> None:
    """신규 P1-2: 다른 판정이 추가되어 파일을 다시 쓴 뒤에도 복원한다."""
    prices = {"entry": 10000, "stop": 9600, "target": 10800, "chaseLimit": 10000} if result["passed"] else None
    path = tmp_path / "llm_judgments" / "005930.json"
    path.parent.mkdir()
    path.write_text(json.dumps({"code": "005930", "history": [{
        "judgment": {
            "id": "old", "code": "005930", "name": None, "source": "screener", "strategy": None, "timeframe": None,
            "style": "swing", "filter": filter_raw, "price": price_raw, "reason": None, "state_summary": None,
            "judged_at": "2026-05-29T10:00:00+09:00", "model": "m", "prompt_version": "v1",
        },
        "result": {"prices": prices, "rr": None, "excludeCode": None, **result},
        "received_at": "2026-05-29T10:00:01+09:00",
    }]}), encoding="utf-8")

    def old_row() -> dict:
        rows = call_api("GET", f"{API_URL}/005930").json()["judgments"]
        return next(row for row in rows if row["source"] == "screener")

    before = old_row()
    assert (before["win_prob"], before["action"], before["excludeCode"]) == shown
    assert (before["passed"], before["reject_reasons"], before["prices"]) == (
        result["passed"], result["reasons"], prices,
    )
    assert call_api("POST", API_URL, _body()).status_code == 201
    assert old_row() == before


# ---- 공개 문장과 투표 수 ----


@pytest.mark.parametrize("text", [
    "71,200원에 진입한다.", "매수는 71,200원에 대기한다.", "손절가는 6.8만으로 잡는다.", "목표는 7만 5천원이다.",
    "71,200원에서 분할 매수한다.", "매도는 80,000원에 나눠 한다.", "71,200원 이탈 시 손절한다.",
])
def test_price_sentences_are_removed(call_api: Callable[..., httpx.Response], text: str) -> None:
    from app.public_prices import strip_price_text

    assert strip_price_text(text) == ""
    assert strip_price_text(f"수급이 개선됐다. {text} 거래량도 늘었다.") == "수급이 개선됐다. 거래량도 늘었다."


@pytest.mark.parametrize("text", [
    "외국인 매수로 71,200원까지 올랐다.", "20일선 위에서 매수 우위다.", "코스피 2,600선 진입", "거래대금 1,200억에 진입했다.",
    "외국인이 100만 주를 매수했다.", "환율이 1,450원으로 올라 외국인 매도가 늘었다.",
])
def test_other_sentences_are_kept(call_api: Callable[..., httpx.Response], text: str) -> None:
    from app.public_prices import strip_price_text

    assert strip_price_text(text) == text


@pytest.mark.parametrize(("text", "status"), [
    ("내 매수가는 71,200원이다", 422),
    ("판정단 매수 15 · 중립 5 · 매도 2 · 유보 2", 422),
    ("매수 15 · 중립 5 · 매도 2 · 유보 2", 422),
    ("국내 매수가 늘었다", 201),
    ("RSI 매수 30 · 매도 70", 201),
    ("외국인 매수 5일 연속", 201),
])
def test_own_price_and_tally_are_rejected(
    call_api: Callable[..., httpx.Response], text: str, status: int,
) -> None:
    response = call_api("POST", API_URL, _body(state_summary=text))
    assert response.status_code == status, response.text
    if status == 422:
        assert response.json() == {"error": "forbidden_public_text"}


def test_muse_results_hide_vote_counts_but_store_them(
    call_api: Callable[..., httpx.Response], tmp_path: Path,
) -> None:
    counts = {
        "expert1_votes": 5, "expert2_votes": {"short": 3, "mid": 1, "long": None},
        "judges24": {"buy": 15, "neutral": 5, "sell": 2, "hold": 2},
    }
    members = {"judges24": [{"name": "최위원", "stance": "buy", "reason": None}]}
    Store(tmp_path).write("judge_screen", {
        "generated_at": "2026-12-28T15:30:00+09:00", "stocks": [{"code": "005930"}], "failed": [],
    }, indent=None)
    posted = call_api("POST", "/api/muse-results", {
        "generated_at": "2026-12-28T15:40:00+09:00",
        "picks": [{"rank": 1, "code": "005930", "name": "가나", "reason": "돌파", **counts, "votes_detail": members}],
    })
    assert posted.status_code == 201, posted.text
    (public,) = call_api("GET", "/api/muse-results").json()["latest"]["picks"]
    assert not set(counts) & set(public)
    assert public["votes_detail"]["judges24"] == members["judges24"]
    stored = json.loads((tmp_path / "muse_results.json").read_text(encoding="utf-8"))["history"][0]["picks"][0]
    assert {key: stored[key] for key in counts} == counts


# ---- 대표 판정의 만료, 사유, 저장 ----

CODE = "005930"
JUDGED_AT = "2026-12-28T16:30:00+09:00"  # 월요일. 다음 거래일 장전은 29일 08:10 이다
PRICED_REASON = "수급이 개선됐다. 71,200원에 진입한다."


@pytest.fixture
def clock(call_api: Callable[..., httpx.Response], monkeypatch: pytest.MonkeyPatch) -> Callable[[str], None]:
    def set_now(value: str) -> None:
        class FixedClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.fromisoformat(value).astimezone(tz)

        monkeypatch.setattr("app.api.llm_judgments.datetime", FixedClock)

    set_now("2026-12-28T16:45:00+09:00")
    return set_now


def _universe(code: str = CODE, **changes: object) -> dict:
    return {
        "id": f"u-{code}", "code": code, "name": "가나", "source": "universe", "timeframe": "1D", "style": "swing",
        "filter": APPROVED_FILTER, "price": APPROVED_PRICE, "reason": PRICED_REASON, "state_summary": PRICED_REASON,
        "state": {"stock": {"code": code, "quote": {"price": 10000, "as_of": "2026-12-28T16:20:00+09:00"}}},
        "judged_at": JUDGED_AT, "expires_at": "2026-12-31T16:30:00+09:00", "input_hash": "0" * 64,
        "model": "m", "prompt_version": "v2", **changes,
    }


def _strategy(**changes: object) -> dict:
    return _universe(id="s", source="strategy", strategy="strategy_one_d_v2", **changes)


def _batch(call_api: Callable[..., httpx.Response], *items: dict) -> list[dict]:
    return call_api("POST", f"{API_URL}/batch", {"judgments": list(items)}).json()["results"]


def _summary(call_api: Callable[..., httpx.Response], code: str = CODE) -> dict:
    return call_api("GET", f"{API_URL}/summary?codes={code}").json()["judgments"][0]


def _views(call_api: Callable[..., httpx.Response]) -> tuple[dict, dict, dict]:
    """(요약, 대표 판정, 전략 판정)"""
    detail = call_api("GET", f"{API_URL}/{CODE}").json()
    return _summary(call_api), detail["representative"], detail["judgments"][0]


def _assert_open(call_api: Callable[..., httpx.Response]) -> None:
    summary, main, strategy = _views(call_api)
    assert (summary["status"], summary["entry"], main["status"], main["prices"]["entry"]) == (
        "valid", 10000, "valid", 10000,
    )
    assert strategy["prices"]["entry"] == 10000
    assert main["reason"] == strategy["reason"] == strategy["state_summary"] == PRICED_REASON


def _assert_expired(call_api: Callable[..., httpx.Response]) -> None:
    summary, main, strategy = _views(call_api)
    """만료는 상태로만 알리고 가격과 근거는 그대로 보여 준다."""
    assert (summary["status"], main["status"]) == ("expired", "expired")
    assert summary["entry"] == main["prices"]["entry"] == strategy["prices"]["entry"] == 10000
    assert main["reason"] == strategy["reason"] == strategy["state_summary"] == PRICED_REASON


@pytest.mark.parametrize("expires_at", ["2026-12-31T16:30:00+09:00", None], ids=["늦은 만료", "만료 없음"])
def test_judgment_expires_at_the_next_pre_open(
    call_api: Callable[..., httpx.Response], clock: Callable[[str], None], tmp_path: Path, expires_at: str | None,
) -> None:
    assert [row["status"] for row in _batch(call_api, _universe(), _strategy())] == ["stored"] * 2
    path = tmp_path / "llm_judgments" / f"{CODE}.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    for row in saved["history"]:
        if row["judgment"]["source"] != "universe":  # 만료 시각은 universe 판정에만 필수다
            row["judgment"]["expires_at"] = expires_at
    path.write_text(json.dumps(saved), encoding="utf-8")
    clock("2026-12-29T08:09:59+09:00")
    _assert_open(call_api)
    clock("2026-12-29T08:10:00+09:00")
    _assert_expired(call_api)


@pytest.mark.parametrize(("live", "screen", "expired"), [
    ((10199, "16:40"), (10000, "16:20"), False),
    ((10200, "16:40"), (10000, "16:20"), True),
    ((9800, "16:40"), (10000, "16:20"), True),
    ((10000, "16:20"), (10200, "16:40"), True),
    ((10200, "16:20"), (10000, "16:40"), False),
    (None, (10200, "16:40"), True),
    (None, None, False),
], ids=["2% 미만", "2% 상승", "2% 하락", "스크리너가 최신", "live 가 과거", "스크리너만", "가격 없음"])
def test_price_move_expires_the_plan(
    call_api: Callable[..., httpx.Response], clock: Callable[[str], None], tmp_path: Path,
    live: tuple[int, str] | None, screen: tuple[int, str] | None, expired: bool,
) -> None:
    _batch(call_api, _universe(), _strategy())
    _assert_open(call_api)
    if live:
        Store(tmp_path).write("market_snapshot", {
            "generated_at": "2026-12-28T16:00:00+09:00",
            "tickers": {CODE: {"current_price": live[0], "quoted_at": f"2026-12-28T{live[1]}:00+09:00"}},
        }, indent=None)
    if screen:
        Store(tmp_path).write("judge_screen", {
            "generated_at": f"2026-12-28T{screen[1]}:00+09:00", "failed": [],
            "stocks": [{"code": CODE, "name": "가나", "price": screen[0]}],
        }, indent=None)
    (_assert_expired if expired else _assert_open)(call_api)


@pytest.mark.parametrize(("changes", "status", "reason"), [
    ({"price": {**APPROVED_PRICE, "targetPrice": 10100}}, "skip", "손익비 1.5 미만"),
    ({"price": {**APPROVED_PRICE, "win_prob": 49}}, "skip", "가격 승률 50% 미만"),
    ({"filter": {**APPROVED_FILTER, "win_prob": 49}}, "excluded", "필터 승률 50% 미만"),
    ({"filter": {**APPROVED_FILTER, "win_prob": 49}, "price": {**APPROVED_PRICE, "targetPrice": 10100}}, "excluded",
     "필터 승률 50% 미만"),
    ({"price": {**APPROVED_PRICE, "action": "skip", "excludeCode": "support_unclear"}, "reason": "지지선이 멀다"},
     "skip", "지지선이 멀다"),
], ids=["손익비", "가격 승률", "필터 승률", "둘 다", "LLM 거부"])
def test_rejection_shows_the_actual_reason(
    call_api: Callable[..., httpx.Response], clock: Callable[[str], None], changes: dict, status: str, reason: str,
) -> None:
    _batch(call_api, _universe(**changes))
    main = call_api("GET", f"{API_URL}/{CODE}").json()["representative"]
    assert main["status"] == status
    assert reason in main["reason"]
    assert "수급이 개선됐다" not in main["reason"], "진입 근거는 탈락 사유가 아니다"


def test_resend_with_another_json_type_is_a_conflict(
    call_api: Callable[..., httpx.Response], clock: Callable[[str], None],
) -> None:
    def body(value: object) -> dict:
        return _universe(state={"stock": {"code": CODE, "quote": {"price": value}}})

    results = _batch(call_api, body(1), body(1), body(True))
    assert [row["status"] for row in results] == ["stored", "duplicate", "conflict"]
    assert call_api("POST", API_URL, body(True)).status_code == 409


def test_summary_reads_the_index_instead_of_the_history(
    call_api: Callable[..., httpx.Response], clock: Callable[[str], None], tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """프로세스를 다시 시작해 메모리 캐시가 비어도 400종목의 이력을 열지 않는다."""
    from app.api import llm_judgments as api

    codes = [f"{i:06}" for i in range(400)]
    for start in range(0, 400, 100):
        assert {row["status"] for row in _batch(call_api, *map(_universe, codes[start:start + 100]))} == {"stored"}
    api._representative.cache_clear()
    with monkeypatch.context() as patch:
        patch.setattr(api, "_load", lambda code: pytest.fail(f"이력을 읽음: {code}"))
        rows = call_api("GET", f"{API_URL}/summary?codes={','.join(codes)}").json()["judgments"]
    assert [row["code"] for row in rows] == codes
    assert {(row["status"], row["entry"]) for row in rows} == {("valid", 10000)}


@pytest.mark.parametrize("broken", [None, "{", "[]", "{}"], ids=["없음", "손상", "배열", "빈 객체"])
def test_unusable_index_is_rebuilt(
    call_api: Callable[..., httpx.Response], clock: Callable[[str], None], tmp_path: Path, broken: str | None,
) -> None:
    from app.api import llm_judgments as api

    _batch(call_api, _universe())
    index = tmp_path / "llm_judgments" / "latest" / f"{CODE}.json"
    original = index.read_text(encoding="utf-8")
    if broken is None:
        index.unlink()
    else:
        index.write_text(broken, encoding="utf-8")
    api._representative.cache_clear()
    assert _summary(call_api)["status"] == "valid"
    assert index.read_text(encoding="utf-8") == original


def test_index_follows_a_history_changed_elsewhere(
    call_api: Callable[..., httpx.Response], clock: Callable[[str], None], tmp_path: Path,
) -> None:
    _batch(call_api, _universe())
    path = tmp_path / "llm_judgments" / f"{CODE}.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    # 신뢰도와 가격은 최종 값에서 오므로, 판정에서 그대로 주는 만료 기한으로 확인한다.
    expires_at = "2027-01-04T16:30:00+09:00"
    saved["history"][0]["judgment"]["expires_at"] = expires_at
    path.write_text(json.dumps(saved), encoding="utf-8")
    assert _summary(call_api)["expires_at"] == expires_at
    path.write_text("{", encoding="utf-8")
    assert call_api("GET", f"{API_URL}/summary?codes={CODE}").json()["unavailable"] == [CODE]
    path.unlink()
    # 호환 파일만 지워도 SQLite 이력이 남아 판정이 누락되지 않는다.
    assert _summary(call_api)["status"] == "valid"


def test_index_failure_does_not_fail_the_request(
    call_api: Callable[..., httpx.Response], clock: Callable[[str], None], tmp_path: Path,
) -> None:
    (tmp_path / "llm_judgments").mkdir()
    (tmp_path / "llm_judgments" / "latest").write_text("디렉터리가 아님", encoding="utf-8")
    assert _batch(call_api, _universe())[0]["status"] == "stored"
    assert _summary(call_api)["entry"] == 10000


def test_batch_prunes_old_universe_history(
    call_api: Callable[..., httpx.Response], clock: Callable[[str], None], tmp_path: Path,
) -> None:
    def aged(id_: str, day: str, **changes: object) -> dict:
        return _universe(**{
            "id": id_, "judged_at": f"{day}T16:30:00+09:00", "expires_at": f"{day}T18:00:00+09:00", **changes,
        })

    def ids() -> list[str]:
        saved = json.loads((tmp_path / "llm_judgments" / f"{CODE}.json").read_text(encoding="utf-8"))
        return [row["judgment"]["id"] for row in saved["history"]]

    old = [
        aged("old", "2026-10-01"), aged("final", "2026-10-02", source="final"), aged("31일", "2026-11-12"),
        aged("30일", "2026-11-13"), aged("단타", "2026-09-01", timeframe="10m", style="day"),
    ]
    _batch(call_api, *old)
    assert ids() == ["old", "final", "31일", "30일", "단타"], "같은 요청에서 받은 판정은 남긴다"
    assert call_api("POST", API_URL, aged("단건", "2026-12-23")).status_code == 201
    assert len(ids()) == 6, "단건 전송은 정리하지 않는다"
    _batch(call_api, _universe())
    assert ids() == ["final", "30일", "단타", "단건", f"u-{CODE}"]
    assert _summary(call_api)["status"] == "valid"


@pytest.mark.parametrize("source", ["final", "screener"])
def test_expiry_keeps_public_prices_and_the_received_result(
    call_api: Callable[..., httpx.Response], clock: Callable[[str], None], tmp_path: Path, source: str,
) -> None:
    """만료 시각이 없는 일반 판정과 만료 시각이 늦은 대표 판정 모두 다음 거래일 장중에도 가격을 보여 준다."""
    payload = _body(
        source=source, judged_at=JUDGED_AT, filter=LEGACY_FILTER, price=LEGACY_PRICE,
        reason=PRICED_REASON, state_summary="20일선 위에서 외국인 보유율 상승",
    )
    posted = call_api("POST", API_URL, payload)
    assert posted.status_code == 201
    prices = {"entry": 10000, "stop": 9600, "target": 10800, "chaseLimit": 10000}
    assert posted.json()["prices"] == prices
    assert _batch(call_api, _universe())[0]["status"] == "stored"
    path = tmp_path / "llm_judgments" / f"{CODE}.json"
    saved = path.read_bytes()
    assert json.loads(saved)["history"][0]["result"]["prices"] == prices

    clock("2026-12-29T08:09:59+09:00")
    summary, main, row = _views(call_api)
    assert summary["entry"] == main["prices"]["entry"] == prices["entry"]
    assert row == {
        "source": source, "strategy": None, "timeframe": None, "style": "swing",
        "passed": True, "reject_reasons": [], "prices": prices,
        "win_prob": 55, "action": "enter_now", "excludeCode": None,
        "reason": PRICED_REASON, "state_summary": payload["state_summary"], "judged_at": JUDGED_AT,
        "input_price": None, "input_as_of": None, "result_status": "valid", "has_data_error": False,
        "expired": False, "delayed": False, "held": False, "held_at": None,
        "disclosure_status": "unknown", "fundamentals_injected": False,
    }

    clock("2026-12-29T15:00:00+09:00")
    summary, main, expired = _views(call_api)
    assert (summary["status"], summary["confidence"], summary["entry"]) == ("expired", 70, 10000)
    assert (main["status"], main["prices"]["entry"]) == ("expired", 10000)
    assert expired == {**row, "expired": True}
    assert path.read_bytes() == saved


def test_old_public_history_hides_forbidden_text(
    call_api: Callable[..., httpx.Response], clock: Callable[[str], None], tmp_path: Path,
) -> None:
    _batch(call_api, _strategy())
    path = tmp_path / "llm_judgments" / f"{CODE}.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    saved["history"][0]["judgment"].update(reason="2차 목표가 12000원", state_summary="target2 12000")
    path.write_text(json.dumps(saved), encoding="utf-8")
    row, = call_api("GET", f"{API_URL}/{CODE}").json()["judgments"]
    assert row["prices"]["entry"] == 10000
    assert row["reason"] is row["state_summary"] is None


@pytest.mark.parametrize("changes", [
    {"price": {**APPROVED_PRICE, "targetPrice": 10**19}},
    {"judged_at": "2000-01-01T09:00:00+09:00", "expires_at": "2000-01-02T09:00:00+09:00"},
])
def test_out_of_range_judgment_rejects_only_that_item(
    call_api: Callable[..., httpx.Response], clock: Callable[[str], None], changes: dict,
) -> None:
    bad = _universe("000020", **changes)
    response = call_api("POST", f"{API_URL}/batch", {"judgments": [bad, _universe()]})
    body = response.json()
    assert (response.status_code, body["status"], body["failed_count"], body["stored_count"]) == (200, "partial", 1, 1)
    rejected, stored = body["results"]
    assert rejected == {
        "index": 0, "id": bad["id"], "code": bad["code"], "status": "rejected", "error": "invalid_judgment",
    }
    assert stored["status"] == "stored"
    assert call_api("GET", f"{API_URL}/000020").json()["status"] == "empty"
    assert _summary(call_api)["entry"] == 10000
