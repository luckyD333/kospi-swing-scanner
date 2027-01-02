"""기존 주소로 받은 LLM 판정과 AI 추천의 최종 값 반영, 기존 조회 응답의 최종 값, 시작할 때 채우기."""
from __future__ import annotations

import json
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from app.api.llm_judgments import _store
from app.main import app
from app.models.llm_judgment import LlmJudgmentPayload
from fastapi.testclient import TestClient
from httpx import ASGITransport, AsyncClient, Response

from core.store import StoreError, connect
from core.store.external import ExternalStore
from core.store.ticker_values import patch_values, read_value

from .conftest import store_write
from .llm_helpers import CODE, FILTER, NOW, PRICE, PRICE_SKIP, TOKEN, get, judgment, set_now

OTHER = "000020"
JUDGED = "2026-12-28T16:30:00+09:00"
LATER = "2026-12-28T16:40:00+09:00"
NEXT_OPEN = "2026-12-29T08:10:00+09:00"
EXCLUDED = {**FILTER, "passed": False, "win_prob": 20}


@pytest.fixture(autouse=True)
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv("MUSE_DATA_DIR", raising=False)
    monkeypatch.delenv("SIGBORA_DB_PATH", raising=False)
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SIG_BORA_INGEST_TOKEN", TOKEN)
    _clock(monkeypatch, NOW)
    store_write(tmp_path, "judge_screen", {
        "generated_at": "2026-12-28T16:10:00+09:00", "universe": {}, "algorithms": [], "failed": [],
        "stocks": [{"code": CODE, "name": "가나", "score": 90}, {"code": OTHER, "name": "다라", "score": 80}],
    })
    return tmp_path


def _clock(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(value).astimezone(tz)

    set_now(monkeypatch, value)
    for module in ("app.api.muse_results", "app.services.web_data"):
        monkeypatch.setattr(f"{module}.datetime", FixedClock)


async def _post(path: str, body: Any, token: str = TOKEN) -> Response:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.post(f"/api/{path}", json=body, headers={"Authorization": f"Bearer {token}"})


async def _judge(code: str = CODE, token: str = TOKEN, **changes: Any) -> None:
    assert (await _post("llm-judgments", judgment(code, **changes), token)).status_code == 201


def _result(at: str = LATER, *codes: str, **changes: Any) -> dict[str, Any]:
    pick = {
        "name": "가나", "score": 82.5, "filter_passed": True, "win_prob": 57.0, "reason": "거래량 증가",
        "entry": 10050.4, "stop": 9500.0, "target": 11000.5, **changes,
    }
    return {"generated_at": at, "picks": [
        {**pick, "rank": rank, "code": code} for rank, code in enumerate(codes or (CODE,), 1)
    ]}


async def _recommend(at: str = LATER, *codes: str, token: str = TOKEN, **changes: Any) -> dict[str, Any]:
    response = await _post("muse-results", _result(at, *codes, **changes), token)
    assert response.status_code == 201, response.text
    return response.json()


def _final(root: Path, code: str = CODE, now: str = NOW) -> dict[str, Any]:
    return read_value(root / "sigbora.sqlite3", code, datetime.fromisoformat(now))


def _patch(root: Path, code: str = CODE, now: str = NOW, **changes: Any) -> dict[str, Any]:
    with closing(connect(root / "sigbora.sqlite3")) as conn:
        version = _final(root, code)["version"]
        return patch_values(conn, code, version, changes, datetime.fromisoformat(now))


async def _summary(code: str = CODE) -> dict[str, Any]:
    row, = (await get(f"llm-judgments/summary?codes={code}")).json()["judgments"]
    return row


async def _detail(code: str = CODE) -> dict[str, Any]:
    return (await get(f"llm-judgments/{code}")).json()["representative"]


async def _pick() -> dict[str, Any]:
    pick, = (await get("muse-results")).json()["latest"]["picks"]
    return pick


def _prices(row: dict[str, Any]) -> tuple[int | None, ...]:
    return row["entry"], row["stop"], row["target"]


# -- 여러 서비스가 함께 고치기 ----------------------------------------------
@pytest.mark.parametrize("first", ["judgment", "patch"])
async def test_two_unknown_services_share_one_value(root: Path, first: str) -> None:
    store = ExternalStore(root)
    one, two = store.register_service("probe-svc"), store.register_service("other-svc")
    if first == "judgment":
        await _judge(token=one)
    else:
        _patch(root, passed=True, confidence=70, entry=10000, stop=9600, target=10800)
    _patch(root, target=11200)
    summary, detail = await _summary(), await _detail()
    assert (summary["status"], summary["confidence"], summary["entry"]) == ("valid", 70, 10000)
    assert (detail["status"], detail["confidence"], detail["price_confidence"]) == ("valid", 70, None)
    assert detail["prices"] == {"entry": 10000, "stop": 9600, "target": 11200, "chaseLimit": 10000}

    await _judge(token=two, id="new", judged_at=LATER, filter={**FILTER, "win_prob": 80})
    detail = await _detail()
    assert (detail["confidence"], detail["price_confidence"], detail["prices"]["target"]) == (80, 55, 10800)
    assert detail["prices"]["chaseLimit"] == 10100


async def test_rejected_stock_becomes_valid_after_patch(root: Path) -> None:
    await _judge(filter=EXCLUDED, price=None)
    assert (await _summary())["status"] == "excluded"
    _patch(root, passed=True, entry=10000, stop=9500, target=12000)
    assert ((await _summary())["status"], (await _summary())["entry"]) == ("valid", 10000)
    assert (await _detail())["prices"] == {"entry": 10000, "stop": 9500, "target": 12000, "chaseLimit": 10000}


@pytest.mark.parametrize(("changes", "status"), [({}, "excluded"), ({"price": PRICE_SKIP}, "skip")])
async def test_status_after_patch_rejects(root: Path, changes: dict[str, Any], status: str) -> None:
    """탈락 상태는 대표 판정의 탈락 상태를 따르고, 통과였으면 excluded 다."""
    await _judge(**changes)
    _patch(root, passed=False, confidence=30)
    summary, detail = await _summary(), await _detail()
    assert (summary["status"], summary["confidence"], summary["entry"]) == (status, 30, 10000 if status == "excluded" else None)
    assert (detail["status"], detail["prices"] is None) == (status, status == "skip")


async def test_partial_prices_are_not_shown(root: Path) -> None:
    await _judge()
    reason = "외국인이 순매수했다. 진입가 10,000원이 적절하다."
    _patch(root, reason=reason)
    assert (await _detail())["reason"] == reason
    _patch(root, stop=None)
    detail = await _detail()
    assert (detail["status"], detail["prices"], detail["reason"]) == ("valid", None, reason)


async def test_long_rejection_reason_is_not_cut(root: Path) -> None:
    """최종 값은 근거를 500자까지만 두지만, 판정에서 온 근거는 뒤에 붙은 탈락 사유까지 준다."""
    await _judge(filter={**FILTER, "win_prob": 49}, price=PRICE_SKIP, reason="가" * 500)
    assert len(_final(root)["reason"]) == 500
    assert (await _detail())["reason"] == "가" * 500 + " · 필터 승률 50% 미만"


async def test_final_value_without_judgment_is_public_everywhere(root: Path) -> None:
    await _recommend(LATER, CODE)
    assert await _summary() == {
        "code": CODE, "status": "valid", "confidence": 57, "price_confidence": None,
        "entry": 10050, "stop": 9500, "target": 11001, "price_source": "final",
        "judged_at": LATER, "expires_at": NEXT_OPEN, "input_price": None, "input_as_of": None, "result_status": "pending", "has_data_error": False,
         "expired": False, "delayed": False, "held": False, "held_at": None,
         "disclosure_status": "unknown", "fundamentals_injected": False,
    }
    body = (await get(f"llm-judgments/{CODE}")).json()
    assert (body["status"], body["judgments"]) == ("ok", [])
    assert body["representative"] == {
        "status": "valid", "confidence": 57, "price_confidence": None, "reason": None, "judged_at": LATER,
        "prices": {"entry": 10050, "stop": 9500, "target": 11001, "chaseLimit": 10050}, "price_source": "final",
        "expires_at": NEXT_OPEN, "input_price": None, "input_as_of": None, "result_status": "pending", "has_data_error": False,
         "expired": False, "delayed": False, "held": False, "held_at": None,
         "disclosure_status": "unknown", "fundamentals_injected": False,
    }
    passed = (await get("judge-screen?ai_pass=true")).json()["stocks"]
    assert [stock["code"] for stock in passed] == [CODE]
    items = (await get("catalog")).json()["items"]
    assert {item["ticker"]: (item["ai_pass"], item["ai_confidence"]) for item in items} == {
        CODE: (True, 57), OTHER: (False, None),
    }


# -- LLM 판정 ---------------------------------------------------------------
async def test_only_new_representative_changes_final_value(root: Path) -> None:
    await _judge()
    _patch(root, score=77, target=11200)
    before = _final(root)
    for changes in (
        {"id": "old", "judged_at": "2026-12-28T10:00:00+09:00"}, {"id": "hour", "timeframe": "1h", "judged_at": LATER},
        {"id": "day", "style": "day", "judged_at": LATER}, {"id": "final", "source": "final", "judged_at": LATER},
        {},  # 같은 판정을 다시 받음
    ):
        await _judge(**{"filter": EXCLUDED, **changes} if changes else {})
        assert _final(root) == before
    await _judge(id="new", judged_at=LATER, filter=EXCLUDED)
    after = _final(root)
    assert (after["passed"], after["confidence"], after["score"], _prices(after)) == (False, 20, 77, (10000, 9600, 10800))


def test_concurrent_judgments_end_with_the_latest(root: Path) -> None:
    payloads = [
        LlmJudgmentPayload(**judgment(
            id=str(i), judged_at=f"2026-12-28T16:30:{i:02d}+09:00", filter={**FILTER, "win_prob": 50 + i},
        )) for i in range(16)
    ]
    with ThreadPoolExecutor(8) as pool:
        assert {status for status, _ in pool.map(_store, payloads)} == {201}
    assert _final(root)["confidence"] == 65


def _news(root: Path, kind: str = "disclosure") -> None:
    row = {"title": "새 소식", "datetime": "2026-12-28T16:42:00+09:00"}
    path = root / "judge_cache" / f"{CODE}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({kind: {
        "fetched_at": NOW, "data": [{"items": [row]}] if kind == "news" else [row],
    }}), encoding="utf-8")


async def test_early_expiry_expires_value_from_that_judgment(root: Path) -> None:
    await _judge()
    _patch(root, target=11200)
    _news(root)
    assert ((await _summary())["status"], (await _detail())["prices"]["target"]) == ("expired", 11200)
    assert (_final(root)["expired"], _final(root)["confidence"]) == (True, 70)


async def test_early_expiry_keeps_prices_from_later_recommendation(root: Path) -> None:
    await _judge()
    await _recommend()
    before = _final(root)
    _news(root)
    assert ((await _summary())["status"], (await _summary())["entry"]) == ("valid", 10050)
    assert _final(root) == before
    history = json.loads((root / "llm_judgments" / f"{CODE}.json").read_text(encoding="utf-8"))["history"]
    assert history[0]["early_expired_at"]


async def test_early_expiry_of_other_judgment_after_representative(root: Path) -> None:
    """요약 조회가 대표 판정만 먼저 만료로 저장한 뒤에도 상세 조회가 나머지 판정의 만료를 저장한다."""
    await _judge()
    await _judge(id="final", source="final")
    other, = (await get(f"llm-judgments/{CODE}")).json()["judgments"]
    assert other["prices"]["entry"] == 10000
    _news(root)
    assert (await _summary())["status"] == "expired"
    before = _final(root)
    for _ in range(2):
        response = await get(f"llm-judgments/{CODE}")
        assert (response.status_code, response.json()["representative"]["status"]) == (200, "expired")
        assert [row["prices"] for row in response.json()["judgments"]] == [other["prices"]]
    history = json.loads((root / "llm_judgments" / f"{CODE}.json").read_text(encoding="utf-8"))["history"]
    assert [row["early_expired_at"] for row in history] == [NOW, NOW]
    assert _final(root) == before


async def test_expired_value_keeps_prices_and_confidence(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    await _recommend()
    _clock(monkeypatch, NEXT_OPEN)
    summary, detail = await _summary(), await _detail()
    assert (summary["status"], summary["confidence"], summary["entry"]) == ("expired", 57, 10050)
    assert (detail["status"], detail["prices"]["entry"]) == ("expired", 10050)


# -- AI 추천 ----------------------------------------------------------------
async def test_recommendation_response_uses_final_value(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    await _recommend()
    assert (_prices(await _pick()), (await _pick())["win_prob"]) == ((10050, 9500, 11001), 57)
    _patch(root, stop=9700, confidence=61, score=0)
    home, = (await get("muse-results?view=home")).json()["latest"]["picks"]
    full = await _pick()
    assert _prices(home) == _prices(full) == (10050, 9700, 11001)
    assert home["score"] == full["score"] == 0
    assert "filter_passed" not in home
    assert full["win_prob"] == 61
    _patch(root, passed=False)
    failed = await _pick()
    assert (_prices(failed), failed["win_prob"]) == ((10050, 9700, 11001), 61)
    assert failed["filter_passed"] is False
    _clock(monkeypatch, NEXT_OPEN)
    original = await _pick()
    assert (_prices(original), original["win_prob"]) == ((10050, 9700, 11001), 57)
    assert original["filter_passed"] is True and original["score"] == 82.5


@pytest.mark.parametrize("view", ["full", "home"])
@pytest.mark.parametrize("reason", ["price", "news", "disclosure"])
async def test_recommendation_response_checks_early_expiry_first(root: Path, reason: str, view: str) -> None:
    """만료 조건이 생긴 뒤 이 주소가 가장 먼저 호출돼도 만료 전 승률을 주지 않는다. 가격은 남긴다."""
    async def picks(view: str = view) -> list[dict[str, Any]]:
        return (await get(f"muse-results?view={view}")).json()["latest"]["picks"]

    await _recommend("2026-12-28T16:20:00+09:00", CODE, OTHER)
    quote = {"as_of": "2026-12-28T16:20:00+09:00", "price": 10000}
    await _judge(state={"stock": {"code": CODE, "live_quote": quote, "news": [], "disclosures": []}})
    judged, unjudged = await picks()
    assert (_prices(judged), _prices(unjudged)) == ((10000, 9600, 10800), (10050, 9500, 11001))
    stored = (root / "muse_results.json").read_bytes()

    if reason == "price":
        store_write(root, "market_snapshot", {
            "generated_at": NOW, "tickers": {CODE: {"ticker": CODE, "current_price": 10300}},
        })
    else:
        _news(root, reason)
    expired, same = await picks()
    assert (_prices(expired), same) == (_prices(judged), unjudged)
    assert [pick["win_prob"] for pick in await picks("full")] == [57, 57]  # 만료되면 추천의 원래 승률이다
    assert (_final(root)["expired"], (await _summary())["status"]) == (True, "expired")
    assert (root / "muse_results.json").read_bytes() == stored


async def test_only_new_latest_recommendation_changes_final_value(root: Path) -> None:
    await _recommend()
    _patch(root, stop=9700)
    before = _final(root)
    assert (await _recommend())["status"] == "stored"  # 같은 추천을 다시 받음
    assert (await _recommend("2026-12-28T15:00:00+09:00", stop=9000.0))["status"] == "outside_history"
    late_close = {**_result("2026-12-28T15:45:00+09:00", stop=9000.0), "edition": "close"}
    assert (await _post("muse-results", late_close)).json() | {"received_at": None} == {
        "status": "stored", "generated_at": "2026-12-28T15:45:00+09:00", "received_at": None, "history_count": 2,
    }
    assert _final(root) == before
    await _recommend("2026-12-28T16:41:00+09:00", stop=9000.0)
    assert _final(root)["stop"] == 9000


async def test_paper_account_keeps_prices_from_muse(root: Path) -> None:
    from core.paper_trading import MUSE, candidates, initial_state

    def orders() -> list[dict[str, Any]]:
        history = json.loads((root / "muse_results.json").read_text(encoding="utf-8"))["history"]
        return candidates(initial_state("2026-12-28"), "2026-12-28", [], history, frozenset({CODE}))[MUSE]

    assert (await _post("muse-results", {**_result(), "edition": "close"})).status_code == 201
    before = orders()
    assert before[0]["stop"] == 9500
    _patch(root, stop=9700)
    assert _final(root)["stop"] == 9700
    assert orders() == before


# -- 저장 실패 --------------------------------------------------------------
@pytest.mark.parametrize("earlier", [False, True], ids=["처음 받음", "이력 있음"])
@pytest.mark.parametrize("broken", [
    "app.api.llm_judgments.apply_judgment", "app.api.muse_results.apply_recommendation", "core.store.Store._upsert",
])
async def test_retry_recovers_after_storage_failure(
    root: Path, monkeypatch: pytest.MonkeyPatch, broken: str, earlier: bool,
) -> None:
    send: Callable = _recommend if "muse" in broken else _judge
    path = root / ("muse_results.json" if send is _recommend else f"llm_judgments/{CODE}.json")
    if earlier:
        await (_recommend("2026-12-28T16:00:00+09:00", stop=9400.0) if send is _recommend
               else _judge(id="old", judged_at="2026-12-28T16:00:00+09:00"))
    before, value = path.read_bytes() if earlier else None, _final(root)

    def fail(*args: Any) -> None:
        raise StoreError("저장 실패")

    with monkeypatch.context() as patch:
        patch.setattr(broken, fail)
        with pytest.raises(StoreError):
            await send()
    assert (path.read_bytes() if path.exists() else None) == before
    assert _final(root) == value
    await send()
    assert _final(root)["judged_at"] == (LATER if send is _recommend else JUDGED)


async def test_batch_reports_storage_failure(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(*args: Any) -> None:
        raise StoreError("저장 실패")

    with monkeypatch.context() as patch:
        patch.setattr("app.api.llm_judgments.apply_judgment", fail)
        body = (await _post("llm-judgments/batch", {"judgments": [judgment()]})).json()
    assert (body["status"], body["results"][0]["error"]) == ("partial", "storage_failed")
    body = (await _post("llm-judgments/batch", {"judgments": [judgment()]})).json()
    assert (body["stored_count"], _final(root)["confidence"]) == (1, 70)


# -- 시작할 때 채우기 -------------------------------------------------------
def _clear(root: Path) -> None:
    with closing(connect(root / "sigbora.sqlite3")) as conn:
        conn.execute("DELETE FROM ticker_values")


def _start() -> None:
    with TestClient(app):
        pass


@pytest.mark.parametrize("recommended_at", ["2026-12-28T16:20:00+09:00", LATER], ids=["추천 먼저", "판정 먼저"])
async def test_start_fills_in_time_order_and_is_repeatable(
    root: Path, monkeypatch: pytest.MonkeyPatch, recommended_at: str,
) -> None:
    async def send_judgment() -> None:
        await _judge()

    steps = [(JUDGED, send_judgment), (recommended_at, lambda: _recommend(recommended_at, CODE, OTHER))]
    for _, send in sorted(steps, key=lambda step: step[0]):
        await send()
    live = {code: _final(root, code) for code in (CODE, OTHER)}
    _clear(root)
    _clock(monkeypatch, "2026-12-30T09:00:00+09:00")  # 만료된 뒤 시작해도 신뢰도와 만료 표시가 남는다
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _: _start(), range(2)))
    filled = {code: _final(root, code) for code in (CODE, OTHER)}
    assert {code: {**value, "version": 1} for code, value in live.items()} == filled
    assert (await _summary())["status"] == "delayed"
    assert (await _summary(OTHER))["status"] == "expired"

    _patch(root, now="2026-12-30T09:00:00+09:00", passed=True, confidence=10)
    patched = _final(root)
    _start()
    assert (_final(root), _final(root, OTHER)) == (patched, filled[OTHER])


async def test_start_fills_early_expired_judgment(root: Path) -> None:
    await _judge()
    _news(root)
    await _summary()
    _clear(root)
    _start()
    assert (_final(root)["expired"], _final(root)["confidence"]) == (True, 70)


async def test_start_skips_damaged_stock_and_survives_failure(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    await _judge()
    await _judge(OTHER)
    _clear(root)
    path = root / "llm_judgments" / f"{OTHER}.json"
    path.write_text("{", encoding="utf-8")

    def fail(*args: Any) -> None:
        raise StoreError("저장 실패")

    with monkeypatch.context() as patch:
        patch.setattr("app.services.final_values.connect", fail)
        _start()
    assert _final(root)["version"] == 0
    assert (await _summary())["status"] == "valid"  # 채우지 못한 종목은 대표 판정을 그대로 준다
    _start()
    assert (_final(root)["version"], _final(root, OTHER)["version"]) == (1, 0)


def test_start_without_data_creates_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    empty = tmp_path / "empty"
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(empty))
    _start()
    assert not empty.exists()


async def test_price_confidence_needs_the_same_prices(root: Path) -> None:
    await _judge(price={**PRICE, "win_prob": 60})
    _patch(root, confidence=90)
    detail = await _detail()
    assert (detail["confidence"], detail["price_confidence"], detail["prices"]["chaseLimit"]) == (90, 60, 10100)
