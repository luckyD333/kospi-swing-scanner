"""판정 대상 목록: 노출 종목 합집합, 증분 사유, 종목별 입력 해시."""
from __future__ import annotations

import json
import os
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import requests

from .conftest import store_delete, store_write
from .llm_helpers import CODE, NOW, TOKEN, get, judgment, post_batch, set_now

SAVED = "2026-12-28T16:20:00+09:00"
OTHER = "000020"
BUILT = "2026-12-28T16:30:00+09:00"


# API 가 DB 에서만 읽는 문서는 배치와 같은 저장 함수로 넣는다.
_STORE_KINDS = {"judge_screen.json": "judge_screen", "market_snapshot.json": "market_snapshot",
                "signals.json": "signals"}


def _write(path: Path, body: Any) -> None:
    kind = _STORE_KINDS.get(path.name)
    if kind is not None:
        store_write(path.parent, kind, body)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")


def _edit(path: Path, change: Callable[[Any], None]) -> None:
    body = json.loads(path.read_text(encoding="utf-8"))
    change(body)
    _write(path, body)


def _save_bars(root: Path, code: str, last: str, close: float = 10000.0) -> None:
    path = root / ".cache" / "1D" / f"{code}.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {"open": 9900.0, "high": 10100.0, "low": 9800.0, "close": close, "volume": 1234.0},
        index=pd.bdate_range(end=last, periods=70),
    ).to_parquet(path)
    saved = datetime.fromisoformat(SAVED).timestamp()
    os.utime(path, (saved, saved))


def _news(*titles: str) -> dict[str, Any]:
    items = [{"title": title, "datetime": "202612281530"} for title in titles]
    return {"fetched_at": SAVED, "data": [{"items": items}]}


@pytest.fixture(autouse=True)
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    def blocked(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("외부 호출 금지")

    monkeypatch.setattr(requests.sessions.Session, "request", blocked)
    monkeypatch.delenv("MUSE_DATA_DIR", raising=False)
    monkeypatch.delenv("SIGNAL_API_CACHE_ROOT", raising=False)
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIG_BORA_INGEST_TOKEN", TOKEN)
    set_now(monkeypatch, NOW)
    data = tmp_path / "data"
    _write(data / "judge_screen.json", {
        "generated_at": SAVED, "failed": [],
        "stocks": [{
            "code": code, "name": "가나", "market": "KOSPI", "price": 10000, "pct_change": 1.2, "volume_rank": 12,
            "market_cap_rank": 34, "supports": [{"price": 9700, "strength": 12}], "resistances": [],
            "breakout_line": None,
        } for code in (CODE, OTHER)],
    })
    _write(data / "market_snapshot.json", {
        "generated_at": SAVED, "source": {"collected_at": SAVED},
        "market_indices": {"kospi": {"value": 4000.0, "change_pct": 0.1}, "vix": {"value": 15.0, "change_pct": 0.0}},
        "market_breadth": {"1d": {"up_ratio": 0.6, "above_ma20_ratio": 0.5}},
        "tickers": {code: {
            "current_price": 10000, "change_pct": 0.0, "fundamentals": {"high_52w": 12000, "low_52w": 7000},
        } for code in (CODE, OTHER)},
    })
    for code in (CODE, OTHER):
        _write(data / "judge_cache" / f"{code}.json", {
            "news": _news("공급계약 체결"),
            "disclosure": {"fetched_at": SAVED, "data": [{"title": "정기공시", "datetime": "2026-12-24 16:00:00"}]},
        })
        _save_bars(tmp_path, code, "2026-12-28")
    return tmp_path


async def _targets(mode: str = "delta") -> dict[str, dict[str, Any]]:
    response = await get(f"llm-judgments/targets?mode={mode}", TOKEN)
    assert (response.status_code, response.headers["cache-control"]) == (200, "no-store")
    body = response.json()
    codes = [target["code"] for target in body["targets"]]
    assert (len(codes), body["count"]) == (len(set(codes)), len(codes))
    return {target["code"]: target for target in body["targets"]}


async def _reasons() -> dict[str, list[str]]:
    return {code: target["reasons"] for code, target in (await _targets()).items()}


async def _judge(code: str, **changes: Any) -> None:
    """agent 처럼 원시 상태와 목록의 해시를 받아 판정을 보낸다."""
    changes.setdefault("state", (await get(f"llm-state/{code}", TOKEN)).json())
    changes.setdefault("input_hash", (await _targets("full"))[code]["input_hash"])
    body = (await post_batch(judgment(code, judged_at=BUILT, **changes))).json()
    assert body["status"] == "ok", body


@pytest.fixture
async def judged(root: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """두 종목 모두 현재 입력으로 판정을 마친 상태."""
    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(BUILT).astimezone(tz)

    monkeypatch.setattr("app.api.llm_state.datetime", FixedClock)
    for code in (CODE, OTHER):
        await _judge(code)
    assert await _reasons() == {}
    return root


def _muse(code: str, name: str) -> dict[str, Any]:
    return {
        "generated_at": "2026-12-28T15:45:00+09:00", "received_at": "2026-12-28T15:45:01+09:00",
        "picks": [{"rank": 1, "code": code, "name": name, "reason": "근거"}],
    }


async def test_full_is_union_of_exposed_stocks_without_duplicates(root: Path) -> None:
    data = root / "data"
    _edit(data / "judge_screen.json", lambda b: b["failed"].append({"code": "000030", "name": "실패", "reason": "x"}))
    older = {**_muse("000099", "지난 추천"), "generated_at": "2026-12-28T10:00:00+09:00"}
    _write(data / "muse_results.json", {"history": [_muse("0046a0", "추천"), older]})
    _write(data / "signals.json", {"signals": [
        {"ticker": CODE, "name": "가나"}, {"ticker": CODE, "name": "가나"}, {"ticker": "069500", "name": "ETF"},
        {"ticker": "0046A0", "name": "추천"},
    ]})
    targets = await _targets("full")
    assert {code: (t["name"], t["sources"]) for code, t in targets.items()} == {
        CODE: ("가나", ["universe", "strategy"]), OTHER: ("가나", ["universe"]), "000030": ("실패", ["universe"]),
        "0046A0": ("추천", ["final", "strategy"]), "069500": ("ETF", ["strategy"]),
    }
    assert all(len(t["input_hash"]) == 64 for t in targets.values())


async def test_노출_종목은_다른_호환_파일이_남아도_DB_값으로_응답(root: Path) -> None:
    """목록은 DB 만 읽는다. 뒤처진 호환 파일이 남아도 거기서 종목을 가져오지 않는다."""
    data = root / "data"
    _write(data / "signals.json", {"signals": [{"ticker": CODE, "name": "가나"}]})
    for name, body in (
        ("signals.json", {"signals": [{"ticker": "000098", "name": "파일"}]}),
        ("judge_screen.json", {"generated_at": SAVED, "failed": [],
                               "stocks": [{"code": "000099", "name": "파일"}]}),
    ):
        (data / name).write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    assert {code: t["sources"] for code, t in (await _targets("full")).items()} == {
        CODE: ["universe", "strategy"], OTHER: ["universe"],
    }


async def test_unjudged_stocks(root: Path) -> None:
    """처음 보는 종목은 new_member, 다른 출처의 판정만 있으면 missing 이다."""
    await post_batch(judgment(source="final", timeframe=None))
    assert await _reasons() == {CODE: ["missing"], OTHER: ["new_member"]}


async def test_full_includes_unchanged_stocks(judged: Path) -> None:
    assert {code: t["reasons"] for code, t in (await _targets("full")).items()} == {CODE: [], OTHER: []}


async def test_market_wide_and_time_changes_are_not_delta(judged: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    before = {code: t["input_hash"] for code, t in (await _targets("full")).items()}

    def market(body: dict[str, Any]) -> None:
        body["generated_at"] = "2026-12-28T16:50:00+09:00"
        body["market_indices"] = {"kospi": {"value": 3500.0, "change_pct": -12.0}}
        body["market_breadth"] = {"1d": {"up_ratio": 0.1, "above_ma20_ratio": 0.1}}

    def screen(body: dict[str, Any]) -> None:
        body["generated_at"] = "2026-12-28T16:50:00+09:00"
        for stock in body["stocks"]:
            stock.update(volume_rank=300, pct_change=1.5, price=10100)

    _edit(judged / "data/market_snapshot.json", market)
    _edit(judged / "data/judge_screen.json", screen)
    _edit(judged / f"data/judge_cache/{CODE}.json", lambda b: b["news"].update(fetched_at="2026-12-28T16:50:00+09:00"))
    set_now(monkeypatch, "2026-12-28T17:00:00+09:00")
    assert await _reasons() == {}
    assert {code: t["input_hash"] for code, t in (await _targets("full")).items()} == before


@pytest.mark.parametrize(("price", "reasons"), [
    (10199, []), (10200, ["price_move_2pct"]), (9800, ["price_move_2pct"]), (9801, []),
])
async def test_price_move(judged: Path, price: int, reasons: list[str]) -> None:
    def move(body: dict[str, Any]) -> None:
        body["generated_at"] = "2026-12-28T16:40:00+09:00"
        body["source"]["collected_at"] = "2026-12-28T16:40:00+09:00"
        body["tickers"][CODE].update(current_price=price)

    _edit(judged / "data/market_snapshot.json", move)
    assert await _reasons() == ({CODE: reasons} if reasons else {})


async def test_changed_input_news_and_disclosure_affect_only_that_stock(judged: Path) -> None:
    cache = judged / f"data/judge_cache/{CODE}.json"
    _edit(cache, lambda b: b.update(news=_news("공급계약 체결", "신규 수주")))
    assert await _reasons() == {CODE: ["new_news"]}
    _edit(cache, lambda b: b["disclosure"]["data"].append({"title": "유상증자 결정", "datetime": "2026-12-28 16:10:00"}))
    assert await _reasons() == {CODE: ["new_news", "new_disclosure", "disclosure_unreviewed"]}
    # 목록에서 밀려난 기사는 새 소식이 아니다
    _edit(cache, lambda b: b.update(news=_news(), disclosure={"fetched_at": SAVED, "data": []}))
    # 조기 만료와 공시 보류는 재판정 전까지 유지된다(캐시에서 사라져도 해제되지 않는다)
    assert await _reasons() == {CODE: ["expired", "disclosure_unreviewed"]}

    before = (await _targets("full"))[CODE]["input_hash"]
    _save_bars(judged, CODE, "2026-12-28", close=10050.0)
    target = (await _targets())[CODE]
    assert target["reasons"] == ["input_changed", "expired", "disclosure_unreviewed"]
    assert target["input_hash"] != before


async def test_unconfirmed_bar_does_not_change_hash(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """장중에 움직이는 당일 봉은 해시에 넣지 않고, 확정되면 넣는다."""
    set_now(monkeypatch, "2026-12-28T14:00:00+09:00")
    path = root / ".cache/1D" / f"{CODE}.parquet"
    at_noon = datetime.fromisoformat("2026-12-28T12:00:00+09:00").timestamp()

    async def digest(change: float) -> str:
        frame = pd.read_parquet(path)
        frame.iloc[-1, frame.columns.get_loc("close")] = 10000.0 + change
        frame.to_parquet(path)
        os.utime(path, (at_noon, at_noon))
        return (await _targets("full"))[CODE]["input_hash"]

    intraday = await digest(0)
    assert await digest(50) == intraday
    set_now(monkeypatch, NOW)
    _save_bars(root, CODE, "2026-12-28")
    assert (await _targets("full"))[CODE]["input_hash"] != intraday


async def test_expired_and_retry(judged: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    await _judge(CODE, id="broken", price=None)
    assert await _reasons() == {CODE: ["retry"]}
    await _judge(CODE, id="no-state", state=None)
    assert await _reasons() == {CODE: ["retry"]}
    await _judge(CODE, id="excluded", filter={"passed": False, "win_prob": 10, "reason": "약세"}, price=None)
    assert await _reasons() == {}, "필터 제외는 정상 결과라 다시 판정하지 않는다"
    set_now(monkeypatch, "2026-12-29T16:30:00+09:00")
    assert all("expired" in reasons for reasons in (await _reasons()).values())
    assert set(await _reasons()) == {CODE, OTHER}


async def test_unreadable_sources_are_reported(root: Path) -> None:
    data = root / "data"
    (data / "muse_results.json").write_text("{", encoding="utf-8")
    _write(data / "signals.json", {"signals": [{"ticker": "../abc"}]})
    (data / "llm_judgments").mkdir()
    (data / "llm_judgments" / f"{OTHER}.json").write_text("{", encoding="utf-8")
    body = (await get("llm-judgments/targets", TOKEN)).json()
    assert (body["unavailable_sources"], body["unavailable"]) == (["final", "strategy"], [OTHER])
    assert [target["code"] for target in body["targets"]] == [CODE]


async def test_missing_universe_is_an_error(root: Path) -> None:
    store_delete(root / "data", "judge_screen")
    response = await get("llm-judgments/targets", TOKEN)
    assert (response.status_code, response.json()) == (503, {"error": "stock_universe_unavailable"})


async def test_auth_and_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    for token in (None, "wrong"):
        assert (await get("llm-judgments/targets", token)).status_code == 401
    response = await get("llm-judgments/targets?mode=all", TOKEN)
    assert (response.status_code, response.json()) == (422, {"error": "invalid_mode"})
    monkeypatch.delenv("SIG_BORA_INGEST_TOKEN")
    assert (await get("llm-judgments/targets", TOKEN)).status_code == 503


async def test_full_includes_holding_outside_universe(root: Path) -> None:
    store_write(root / "data", "paper_trading", {"accounts": {
        "test": {"positions": [{"ticker": "005930", "name": "보유주"}]},
    }})
    targets = await _targets("full")
    assert "holding" in targets["005930"]["sources"]
