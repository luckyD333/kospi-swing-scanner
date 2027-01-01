"""공개 문장, 투표 집계와 판정별 조기 만료 회귀 테스트."""
from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest
from app.api.llm_judgments import _representative
from app.public_prices import public_muse, public_screen, strip_price_text

from core.llm_delta import input_hash

from .conftest import store_write
from .llm_helpers import CODE, NOW, PRICE_SKIP, TOKEN, get, judgment, post_batch, set_now

BEFORE = "2026-12-28T16:20:00+09:00"
AFTER = "2026-12-28T16:40:00+09:00"
STOCK = {"code": CODE, "quote": {"as_of": BEFORE, "price": 10000}, "news": [], "disclosures": []}
SUMMARY = f"llm-judgments/summary?codes={CODE}"
DETAIL = f"llm-judgments/{CODE}"
ENTRY = "진입가는 7만 1천 2백 원이다"
LIMIT = "코스피 조정 시 71,200에 진입한다"
STOP = "손절가 6만8천5백원"


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv("MUSE_DATA_DIR", raising=False)
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SIG_BORA_INGEST_TOKEN", TOKEN)
    set_now(monkeypatch, NOW)
    return tmp_path


# API 가 DB 에서만 읽는 문서는 배치와 같은 저장 함수로 넣는다.
_STORE_KINDS = {"judge_screen.json": "judge_screen", "market_snapshot.json": "market_snapshot",
                "signals.json": "signals"}


def _write(path: Path, body: dict) -> None:
    kind = _STORE_KINDS.get(path.name)
    if kind is not None:
        store_write(path.parent, kind, body)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")


@pytest.mark.parametrize("text", [ENTRY, LIMIT, STOP])
def test_remove_only_plan_sentence(text: str) -> None:
    assert strip_price_text(f"코스피 2,600선 진입. {text}. 거래량 증가.") == "코스피 2,600선 진입. 거래량 증가."


def test_nested_muse_copy() -> None:
    raw = {
        "market_summary": "강보합", "discussion": [{"speaker": ENTRY, "text": LIMIT}],
        "picks": [{
            "stage": ENTRY, "core_matches": [STOP, f"돌파. {LIMIT}"], "entry": 71200, "price": 71000,
            "votes_detail": {"masters": [{"name": STOP, "reason": ENTRY}]},
        }],
    }
    original = deepcopy(raw)
    out = public_muse(raw)
    pick, = out["picks"]
    assert (pick["stage"], pick["core_matches"], pick["entry"], pick["price"]) == (None, ["돌파."], None, 71000)
    assert out["discussion"] == []
    assert pick["votes_detail"]["masters"] == [{"name": "", "reason": None}]
    assert raw == original


async def test_screen_preserves_votes_only_in_source(data: Path) -> None:
    votes = {"buy": 11, "neutral": 3, "sell": 9, "hold": 1}
    raw = {
        "generated_at": NOW, "universe": {}, "algorithms": [], "failed": [],
        "stocks": [{"code": CODE, "plan": None, "votes24": votes,
                    "masters": {"buy": 4, "neutral": 4, "sell": 4, "hold": 0, "representative": "의견 갈림"}}],
    }
    path = data / "judge_screen.json"
    _write(path, raw)
    public = public_screen(raw)
    assert raw == json.loads(path.read_text(encoding="utf-8"))
    response = await get("judge-screen")
    assert response.json()["stocks"] == public["stocks"] == [{
        "code": CODE, "plan": None, "votes24": {"buy_dominant": True},
        "masters": {"buy_dominant": False, "representative": "의견 갈림"},
    }]
    assert json.loads(path.read_text(encoding="utf-8")) == raw


@pytest.mark.parametrize("text", [
    "제 매수 가격은 71,200원입니다", "판정단 24명 중 매수 15, 나머지 관망", "판정단 24명 중 매수 15 vs 매도 9",
])
async def test_reject_private_price_and_vote_totals(text: str) -> None:
    result, = (await post_batch(judgment(reason=text))).json()["results"]
    assert result["error"] == "forbidden_public_text"


async def _check(valid: bool) -> None:
    summary, = (await get(SUMMARY)).json()["judgments"]
    detail = (await get(DETAIL)).json()["representative"]
    assert summary["status"] == detail["status"] == ("valid" if valid else "expired")
    if valid:
        assert summary["entry"] == detail["prices"]["entry"] == 10000
    else:
        assert summary["entry"] is detail["prices"] is None
        assert detail["reason"] == "수급 개선."


@pytest.mark.parametrize("item", ["news", "disclosure"])
async def test_new_document_expires_plan(data: Path, item: str) -> None:
    field = "disclosures" if item == "disclosure" else "news"
    old = {"title": "기존 내용", "published_at": BEFORE}
    state = {"stock": {**STOCK, field: [old]}}
    await post_batch(judgment(state=state, reason=f"수급 개선. {STOP}"))
    path = data / "judge_cache" / f"{CODE}.json"

    def save(rows: list[dict]) -> None:
        _write(path, {item: {"fetched_at": NOW, "data": [{"items": rows}] if item == "news" else rows}})

    save([{"title": "기존 내용", "datetime": BEFORE}])
    await _check(True)
    save([{"title": "신규 내용", "datetime": AFTER}])
    assert (await get(DETAIL)).json()["representative"]["prices"] is None
    save([])
    await _check(False)


@pytest.mark.parametrize("first", [SUMMARY, DETAIL])
async def test_price_reversal_and_new_judgment(data: Path, first: str) -> None:
    state = {"stock": STOCK}
    payload = judgment(state=state, reason=f"수급 개선. {ENTRY}")
    await post_batch(payload)
    path = data / "market_snapshot.json"
    _write(path, {"generated_at": AFTER, "tickers": {CODE: {"current_price": 10200}}})
    assert (await get(first)).status_code == 200
    _write(path, {"generated_at": NOW, "tickers": {CODE: {"current_price": 10000}}})
    _representative.cache_clear()
    assert (await post_batch(payload)).json()["duplicate_count"] == 1
    await _check(False)
    stored, = json.loads((data / "llm_judgments" / f"{CODE}.json").read_text(encoding="utf-8"))["history"]
    assert stored["judgment"]["state"] == state
    assert stored["result"]["prices"]["entry"] == 10000
    await post_batch(judgment(id="new", judged_at=NOW, state=state))
    await _check(True)


async def test_old_fallback_and_cutoff(data: Path) -> None:
    await post_batch(judgment(state={"stock": STOCK}))
    _write(data / "judge_screen.json", {
        "generated_at": "2026-12-28T16:29:59+09:00", "failed": [],
        "stocks": [{"code": CODE, "name": "가나", "price": 9800}],
    })
    await _check(True)
    assert (await get(DETAIL)).json()["representative"]["expires_at"] == "2026-12-29T08:10:00+09:00"
    early = "2026-12-28T17:00:00+09:00"
    await post_batch(judgment(id="short", expires_at=early))
    assert (await get(DETAIL)).json()["representative"]["expires_at"] == early


async def test_skip_falls_back_to_exclude_code() -> None:
    await post_batch(judgment(price={**PRICE_SKIP, "reason": STOP}))
    detail = (await get(DETAIL)).json()["representative"]
    assert (detail["status"], detail["reason"], detail["prices"]) == ("skip", "지지선 불명확", None)


async def test_delta_ignores_old_price_and_remembers_new_move(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _write(data / "judge_screen.json", {"generated_at": NOW, "stocks": [{"code": CODE}], "failed": []})
    _write(data / "signals.json", {"signals": [{"ticker": CODE, "signal_status": "TARGET_REACHED"}]})
    state = {"stock": STOCK}
    await post_batch(judgment(state=state, input_hash=input_hash(state), reason=f"수급 개선. {LIMIT}"))
    quote = {"price": 9800, "as_of": BEFORE}
    monkeypatch.setattr("app.api.llm_targets.build_state", lambda *args, **kwargs: {"stock": {**STOCK, "quote": quote}})

    async def target() -> dict:
        row, = (await get("llm-judgments/targets", TOKEN)).json()["targets"]
        return row

    before = await target()
    assert (before["sources"], before["reasons"]) == (["universe"], [])
    await _check(True)
    quote["as_of"] = AFTER
    assert (await target())["reasons"] == ["price_move_2pct"]
    quote.update(price=10000, as_of=NOW)
    assert (await target())["reasons"] == ["expired"]
    await _check(False)
