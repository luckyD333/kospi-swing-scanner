"""대표 판정의 공개 조회: 상태, 가격 공개 조건, 비공개 정보, 전략별 판정과의 구분."""
from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from app.api import llm_judgments
from core.store import database, documents

from .conftest import store_write
from .llm_helpers import CODE, FILTER, NOW, PRICE, PRICE_SKIP, TOKEN, get, judgment, post_batch, set_now

EXCLUDED = {**FILTER, "passed": False, "win_prob": 20}


@pytest.fixture(autouse=True)
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv("MUSE_DATA_DIR", raising=False)
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SIG_BORA_INGEST_TOKEN", TOKEN)
    set_now(monkeypatch, NOW)
    return tmp_path


async def _store(*items: dict[str, Any]) -> None:
    assert (await post_batch(*items)).json()["status"] == "ok"


async def _summary(codes: str = CODE) -> list[dict[str, Any]]:
    response = await get(f"llm-judgments/summary?codes={codes}")
    assert (response.status_code, response.headers["cache-control"]) == (200, "no-cache")
    return response.json()["judgments"]


async def test_summary_fields_and_order() -> None:
    await _store(judgment(), judgment("0046A0"))
    assert await _summary(f"0046a0,999999,{CODE},0046A0") == [
        {"code": "0046A0", "status": "valid", "confidence": 70, "price_confidence": 55,
         "entry": 10000, "stop": 9600, "target": 10800, "price_source": "final",
         "judged_at": "2026-12-28T16:30:00+09:00", "expires_at": "2026-12-29T16:30:00+09:00", "input_price": None, "input_as_of": None, "result_status": "valid", "has_data_error": False,
         "expired": False, "delayed": False, "held": False, "held_at": None,
         "disclosure_status": "unknown", "fundamentals_injected": False},
        {"code": "999999", "status": "pending", "confidence": None, "price_confidence": None,
         "entry": None, "stop": None, "target": None, "price_source": None,
         "judged_at": None, "expires_at": None, "input_price": None, "input_as_of": None, "result_status": "pending", "has_data_error": False,
         "expired": False, "delayed": False, "held": False, "held_at": None,
         "disclosure_status": "unknown", "fundamentals_injected": False},
        {"code": CODE, "status": "valid", "confidence": 70, "price_confidence": 55,
         "entry": 10000, "stop": 9600, "target": 10800, "price_source": "final",
         "judged_at": "2026-12-28T16:30:00+09:00", "expires_at": "2026-12-29T16:30:00+09:00", "input_price": None, "input_as_of": None, "result_status": "valid", "has_data_error": False,
         "expired": False, "delayed": False, "held": False, "held_at": None,
         "disclosure_status": "unknown", "fundamentals_injected": False},
    ]


@pytest.mark.parametrize(("changes", "status", "confidence", "price_confidence"), [
    ({}, "valid", 70, 55),
    ({"filter": EXCLUDED, "price": None}, "excluded", 20, None),
    ({"filter": {**FILTER, "win_prob": 49}}, "excluded", 49, 55),
    ({"price": PRICE_SKIP}, "skip", 70, 40),
    ({"price": {**PRICE, "win_prob": 49}}, "skip", 70, 49),
    ({"price": {**PRICE, "targetPrice": 10100}}, "skip", 70, 55),
    ({"price": {**PRICE, "stopPrice": 9000, "targetPrice": 12000}}, "invalid", 70, 55),
    ({"price": None}, "invalid", 70, None),
    ({"filter": None}, "invalid", None, 55),
    ({"state": None}, "invalid", 70, 55),
], ids=["유효", "필터 제외", "필터 승률", "가격 skip", "가격 승률", "손익비", "손절폭", "가격 없음", "필터 없음", "상태 없음"])
async def test_status_and_price_exposure(
    changes: dict[str, Any], status: str, confidence: int | None, price_confidence: int | None,
) -> None:
    await _store(judgment(**changes))
    (row,) = await _summary()
    # 통과하지 않아도 판정이 보낸 가격과 승률을 함께 보여 준다
    entry = None if changes.get("price", PRICE) in (None, PRICE_SKIP) else 10000
    assert (row["status"], row["confidence"], row["entry"]) == (status, confidence, entry)
    assert (row["price_confidence"], row["price_source"]) == (price_confidence, entry and "final")
    detail = (await get(f"llm-judgments/{CODE}")).json()["representative"]
    assert (detail["status"], detail["confidence"], detail["price_confidence"]) == (status, confidence, price_confidence)
    assert (detail["prices"] and detail["prices"]["entry"]) == entry


@pytest.mark.parametrize(("now", "expires_at", "status"), [
    ("2026-12-28T16:45:00+09:00", "2026-12-28T17:00:00+09:00", "valid"),
    ("2026-12-28T17:00:00+09:00", "2026-12-28T17:00:00+09:00", "expired"),
    ("2026-12-29T15:00:00+09:00", "2026-12-31T17:00:00+09:00", "expired"),
    ("2026-12-30T09:00:00+09:00", "2026-12-31T17:00:00+09:00", "delayed"),
    ("2026-12-30T09:00:00+09:00", "2026-12-28T17:00:00+09:00", "delayed"),
], ids=["만료 전", "만료 시각", "다음 거래일", "두 거래일 뒤", "만료되고 두 거래일 뒤"])
async def test_old_judgment_keeps_price(
    monkeypatch: pytest.MonkeyPatch, now: str, expires_at: str, status: str,
) -> None:
    await _store(judgment(expires_at=expires_at))
    set_now(monkeypatch, now)
    (row,) = await _summary()
    assert (row["status"], row["confidence"], row["entry"]) == (status, 70, 10000)
    detail = (await get(f"llm-judgments/{CODE}")).json()["representative"]
    assert (detail["status"], detail["prices"]["entry"]) == (status, 10000)


async def test_only_latest_universe_daily_swing_is_used() -> None:
    """판정 시각이 기준이다. 다른 출처, 시간봉, 매매 유형의 더 새로운 판정은 쓰지 않는다."""
    await _store(
        judgment(id="new", filter={**FILTER, "win_prob": 80}),
        judgment(id="old", judged_at="2026-12-28T10:00:00+09:00", filter=EXCLUDED),
        judgment(id="final", source="final", judged_at="2026-12-28T16:40:00+09:00", filter=EXCLUDED),
        judgment(id="hour", timeframe="1h", judged_at="2026-12-28T16:40:00+09:00", filter=EXCLUDED),
        judgment(id="day", style="day", judged_at="2026-12-28T16:40:00+09:00", filter=EXCLUDED),
    )
    assert [(r["status"], r["confidence"]) for r in await _summary()] == [("valid", 80)]
    # 캐시가 아니라 새로 받은 판정을 보여 준다
    await _store(judgment(id="newer", judged_at="2026-12-28T16:41:00+09:00", price=PRICE_SKIP))
    assert [r["status"] for r in await _summary()] == ["skip"]


async def test_detail_separates_representative_from_strategies() -> None:
    await _store(
        judgment(reason="거래량을 동반한 돌파"),
        judgment(id="s", source="strategy", strategy="strategy_one_d_v2"),
        judgment(id="f", source="final", timeframe=None),
    )
    body = (await get(f"llm-judgments/{CODE}")).json()
    assert body["representative"] == {
        "status": "valid", "confidence": 70, "price_confidence": 55, "reason": "거래량을 동반한 돌파",
        "prices": {"entry": 10000, "stop": 9600, "target": 10800, "chaseLimit": 10100},
        "price_source": "final", "judged_at": "2026-12-28T16:30:00+09:00", "expires_at": "2026-12-29T08:10:00+09:00",
        "input_price": None, "input_as_of": None, "result_status": "valid", "has_data_error": False,
         "expired": False, "delayed": False, "held": False, "held_at": None,
         "disclosure_status": "unknown", "fundamentals_injected": False,
    }
    assert [(j["source"], j["strategy"]) for j in body["judgments"]] == [
        ("final", None), ("strategy", "strategy_one_d_v2"),
    ]


async def test_expired_strategy_price_is_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    await _store(judgment(source="strategy", strategy="s", expires_at="2026-12-28T17:00:00+09:00"))
    assert (await get(f"llm-judgments/{CODE}")).json()["judgments"][0]["prices"]["entry"] == 10000
    set_now(monkeypatch, "2026-12-28T17:00:00+09:00")
    assert (await get(f"llm-judgments/{CODE}")).json()["judgments"][0]["prices"]["entry"] == 10000


async def test_reason_keeps_price_sentences_after_expiry(monkeypatch: pytest.MonkeyPatch) -> None:
    reason = "외국인이 순매수했다. 진입가 10,000원과 손절가 9,600원이 적절하다."
    await _store(judgment(reason=reason))
    assert (await get(f"llm-judgments/{CODE}")).json()["representative"]["reason"] == reason
    set_now(monkeypatch, "2026-12-30T09:00:00+09:00")
    assert (await get(f"llm-judgments/{CODE}")).json()["representative"]["reason"] == reason


async def test_private_data_is_not_public() -> None:
    state = {"stock": {"code": CODE, "news": [{"title": "국민연금 지분 100만주 보유"}]}}
    await _store(judgment(state=state, model="secret-model", prompt_version="secret-prompt", input_hash="b" * 64))
    for path in (f"llm-judgments/summary?codes={CODE}", f"llm-judgments/{CODE}"):
        text = (await get(path)).text
        for private in ("국민연금", "secret-model", "secret-prompt", "b" * 64, "votes", "state\"", "holding"):
            assert private not in text


async def test_corrupt_file_does_not_hide_other_stocks(root: Path) -> None:
    await _store(judgment())
    (root / "llm_judgments" / "000020.json").write_text("{", encoding="utf-8")
    body = (await get(f"llm-judgments/summary?codes=000020,{CODE}")).json()
    assert ([r["code"] for r in body["judgments"]], body["unavailable"]) == ([CODE], ["000020"])


@pytest.mark.parametrize("query", ["", "?codes=", "?codes=12345", "?codes=../abc", "?codes=000010,"])
async def test_invalid_codes(query: str) -> None:
    response = await get(f"llm-judgments/summary{query}")
    assert (response.status_code, response.json()) == (422, {"error": "invalid_codes"})


async def test_code_count_limit() -> None:
    assert len(await _summary(",".join(f"{i:06}" for i in range(500)))) == 500
    assert (await get("llm-judgments/summary?codes=" + ",".join(f"{i:06}" for i in range(501)))).status_code == 422


def _market(root: Path, codes: list[str], price: int = 10000) -> None:
    store_write(root, "judge_screen", {
        "generated_at": NOW, "universe": {"count": len(codes)}, "algorithms": [],
        "stocks": [{"code": code, "name": "가나", "price": price, "score": 80} for code in codes], "failed": [],
    })
    store_write(root, "market_snapshot", {
        "generated_at": NOW, "tickers": {code: {"current_price": price, "change_pct": 0.5} for code in codes},
    })


@pytest.mark.parametrize("path", ["llm-judgments/summary?codes={codes}", "stocks", "judge-screen?sort=ai"])
async def test_document_reads_do_not_grow_with_stock_count(
    root: Path, monkeypatch: pytest.MonkeyPatch, path: str,
) -> None:
    monkeypatch.setattr("app.services.web_data.datetime", llm_judgments.datetime)  # 판정이 만료되기 전 시각
    queries: list[str] = []

    def traced(connect: Any) -> Any:
        def open_traced(*args: Any) -> Any:
            conn = connect(*args)
            conn.set_trace_callback(lambda sql: queries.append(sql) if "FROM documents" in sql else None)
            return conn
        return open_traced

    monkeypatch.setattr(documents, "connect", traced(database.connect))
    monkeypatch.setattr(documents, "connect_existing", traced(database.connect_existing))

    async def reads(codes: list[str]) -> int:
        _market(root, codes)
        await _store(*(judgment(code) for code in codes))
        url = path.format(codes=",".join(codes))
        await get(url)  # 바뀐 판정과 문서는 다음 조회에서 한 번 읽어 둔다
        queries.clear()
        assert (await get(url)).status_code == 200
        return len(queries)

    few = await reads([f"{i:06}" for i in range(1, 3)])
    assert 0 < few == await reads([f"{i:06}" for i in range(1, 9)])


async def test_next_request_uses_changed_documents(root: Path) -> None:
    codes = [CODE, "000020"]
    _market(root, codes)
    state = {"quote": {"price": 10000}, "live_quote": {"price": 10000}}
    await _store(*(judgment(code, state={"stock": {"code": code, **state}}) for code in codes))
    assert [row["status"] for row in await _summary(",".join(codes))] == ["valid", "valid"]
    _market(root, codes, price=10200)
    assert [row["status"] for row in await _summary(",".join(codes))] == ["expired", "expired"]
    _market(root, codes)
    await _store(judgment(id="again", judged_at="2026-12-28T16:40:00+09:00",
                          state={"stock": {"code": CODE, **state}}))
    assert [row["status"] for row in await _summary(",".join(codes))] == ["valid", "expired"]
