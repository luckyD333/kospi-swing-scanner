"""공개 응답에 수식 진입·손절·목표 가격이 없고 저장 원본은 그대로인지."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import app.api.signals as signals_module
import pytest
from app.public_prices import strip_price_text
from app.services.market_loader import MarketLoader
from app.services.signal_loader import SignalLoader

from core.paper_trading import LABELS

from .conftest import store_write
from .llm_helpers import TOKEN, get

DAY = "2026-06-01"
# 응답 어디에도 나오면 안 되는 계획 가격. 다른 값과 겹치지 않는 수를 쓴다
ENTRY, STOP, TARGET, TARGET_2, CHASE = 71230, 68410, 77650, 79990, 73360
SECRETS = [form for price in (ENTRY, STOP, TARGET, TARGET_2, CHASE) for form in (str(price), f"{price:,}")]
SENTENCE = f"진입 {ENTRY:,}원, 손절 {STOP:,}원, 목표 {TARGET:,}원이다."
PLAN = {"entry": ENTRY, "stop": STOP, "target": TARGET}


@pytest.fixture(autouse=True)
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv("MUSE_DATA_DIR", raising=False)
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SIG_BORA_INGEST_TOKEN", TOKEN)
    monkeypatch.setattr(signals_module, "_loader", SignalLoader(tmp_path / "signals.json"))
    monkeypatch.setattr(signals_module, "_market_loader", MarketLoader(tmp_path / "market_snapshot.json"))
    return tmp_path


# API 가 DB 에서만 읽는 문서는 배치와 같은 저장 함수로 넣는다.
_STORE_KINDS = {"signals.json": "signals", "market_snapshot.json": "market_snapshot",
                "judge_screen.json": "judge_screen"}


def _save(root: Path, name: str, body: Any) -> Path:
    kind = _STORE_KINDS.get(name)
    if kind is not None:
        return store_write(root, kind, body)
    path = root / name
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    return path


async def _public(url: str, source: Path, allowed: tuple[int, ...] = ()) -> dict[str, Any]:
    """두 번 읽어 캐시 뒤에도 가격이 없고, 원본 파일이 그대로인지 확인한 응답. allowed 는 공개하는 가격이다."""
    before = source.read_bytes()
    assert any(secret.encode() in before for secret in SECRETS), "원본에 가격이 있어야 의미 있는 검사다"
    for _ in range(2):
        response = await get(url)
        assert response.status_code == 200
        assert [secret for secret in SECRETS if secret in response.text] == [str(price) for price in allowed]
    assert source.read_bytes() == before
    return response.json()


@pytest.fixture
def signals(root: Path) -> Path:
    def signal(strategy: str) -> dict[str, Any]:
        return {
            "ticker": "000010", "name": "가나", "signal_date": DAY, "breakout_line": CHASE,
            "strategy": {"id": strategy, "label": "전략", "timeframe": "1D"},
            "trade_plan": {
                "entry": ENTRY, "stop": STOP, "target_1": TARGET, "target_2": TARGET_2, "max_chase": CHASE,
                "rr_ratio": 2.3, "rsi_14": 41.5, "order_type_label_ko": "지정가",
                "derived": {"risk_per_share": 2820, "risk_pct": 3.96, "reward_1_pct": 9.01, "reward_2_pct": 12.3},
            },
            "ranking": {"score": 80.0, "rank": 1, "percentile": 90.0},
            "live_quote": {"current_price": 70000, "change_pct": 1.0, "volume": 10},
            "signal_components": [
                {"key": "dir_flip", "label": "추세 전환", "status": "ok", "value": f"tsl {STOP:,}원 상향"},
                {"key": "rsi_oversold", "label": "RSI 과매도", "status": "ok", "value": "28.0"},
            ],
        }

    return _save(root, "signals.json", {
        "schema_version": "1.1", "generated_at": f"{DAY}T16:20:00+09:00",
        "signals": [signal("strategy_seven_cfi"), signal("all")],
    })


@pytest.mark.parametrize("with_market", [False, True], ids=["시장 파일 없음", "시장 파일 있음"])
async def test_signals(root: Path, signals: Path, with_market: bool) -> None:
    if with_market:
        _save(root, "market_snapshot.json", {
            "generated_at": f"{DAY}T16:20:00+09:00", "market_indices": {},
            "tickers": {"000010": {"current_price": 70500, "change_pct": 1.5, "volume": 20}},
        })
    signal = (await _public("signals", signals))["signals"][0]
    plan = signal["trade_plan"]
    assert {key: plan[key] for key in ("entry", "stop", "target_1", "target_2", "max_chase", "derived")} == dict.fromkeys(
        ("entry", "stop", "target_1", "target_2", "max_chase", "derived"),
    )
    assert (plan["rr_ratio"], plan["rsi_14"], signal["ranking"]["score"]) == (2.3, 41.5, 80.0)
    assert [c["value"] for c in signal["signal_components"]] == ["하락 → 상승", "28.0"]
    if with_market:
        assert signal["live_quote"]["current_price"] == 70500
        assert signal["signal_freshness"]["price_drift_pct"] is None


async def test_signal_detail(signals: Path) -> None:
    body = await _public("signals/000010", signals)
    (match,) = body["matches"]
    assert (match["trade_plan"]["entry"], match["trade_plan"]["derived"]) == (None, None)
    assert match["trade_plan"]["rsi_1d"] == 41.5
    assert match["signal_freshness"]["price_drift_pct"] is body["signal_freshness"]["price_drift_pct"] is None
    assert match["signal_status"] and body["live_quote"]["current_price"] == 70000


async def test_judge_screen_and_etag(root: Path) -> None:
    body = {
        "schema_version": "1.0", "generated_at": f"{DAY}T16:10:00+09:00", "universe": {"count": 2}, "failed": [],
        "algorithms": [{"id": "R1", "name": "R1", "exit": "청산 기준: 손절 -4% / 목표 +8%"}],
        "stocks": [
            {"code": "000010", "price": 70000, "score": 70, "supports": [{"price": 69000, "strength": 3}],
             "plan": {**PLAN, "rr": 2.3, "trade_allowed": True, "block_reasons": []}},
            {"code": "000020", "price": 70000, "score": 60, "plan": None},
        ],
    }
    path = _save(root, "judge_screen.json", body)
    public = await _public("judge-screen", path)
    assert public["algorithms"][0]["exit"] is None
    assert public["stocks"][0]["plan"] == {
        "entry": None, "stop": None, "target": None, "rr": 2.3, "trade_allowed": True, "block_reasons": [],
    }
    assert (public["stocks"][0]["supports"], public["stocks"][1]["plan"]) == ([{"price": 69000, "strength": 3}], None)

    tag = (await get("judge-screen")).headers["etag"]
    body["stocks"][0]["plan"]["entry"] = ENTRY + 10
    _save(root, "judge_screen.json", body)
    assert (await get("judge-screen")).headers["etag"] == tag, "공개 내용이 같으면 ETag 도 같다"
    body["stocks"][0]["score"] = 71
    _save(root, "judge_screen.json", body)
    assert (await get("judge-screen")).headers["etag"] != tag


@pytest.mark.parametrize("view", ["full", "home", "timestamp"])
async def test_muse_results(root: Path, view: str) -> None:
    def turn(text: str) -> dict[str, Any]:
        return {"speaker": "김위원", "role": "전문가", "text": text}

    def result(edition: str, at: str) -> dict[str, Any]:
        return {
            "edition": edition, "generated_at": f"{DAY}T{at}:00+09:00", "received_at": f"{DAY}T{at}:01+09:00",
            "market_summary": f"코스피 강보합. {SENTENCE}", "discussion": [turn(f"수급 개선. {SENTENCE}"), turn(SENTENCE)],
            "picks": [{
                "rank": 1, "code": "000010", "name": "가나", "price": 70000, "score": 80, **PLAN,
                "reason": f"거래량이 늘었다. {SENTENCE}", "counter": SENTENCE,
                "group_conclusions": {"expert": f"찬성 우세. {SENTENCE}", "masters": SENTENCE},
                "votes_detail": {"expert1": [{"name": "나", "stance": "for", "reason": SENTENCE}], "masters": None},
            }],
        }

    path = _save(root, "muse_results.json", {"history": [result("intraday", "16:00"), result("close", "15:45")]})
    # 추천 종목의 세 가격은 항목으로만 공개하고 문장에서는 뺀다
    shown = () if view == "timestamp" else (ENTRY, STOP, TARGET)
    body = await _public(f"muse-results?view={view}", path, shown)
    assert body["history"] == []
    if view == "timestamp":
        assert body["latest"]["picks"] == []
        return
    (pick,) = body["latest"]["picks"]
    assert (pick["price"], pick["score"]) == (70000, 80)
    assert (pick["entry"], pick["stop"], pick["target"]) == (ENTRY, STOP, TARGET)
    if view == "full":
        assert (pick["reason"], pick["counter"]) == ("거래량이 늘었다.", "")
        assert pick["group_conclusions"] == {"expert": "찬성 우세.", "masters": None, "judges": None}
        assert pick["votes_detail"]["expert1"] == [{"name": "나", "stance": "for", "reason": None}]
        assert body["latest"]["market_summary"] == "코스피 강보합."
        assert [t["text"] for t in body["latest"]["discussion"]] == ["수급 개선."]


async def test_plan_performance(root: Path) -> None:
    record = {"code": "000010", "name": "가나", "signal_date": DAY, "trade_allowed": True, "block_reasons": [], **PLAN}
    path = _save(root, "plan_ledger.json", {
        "schema_version": "1.0", "started_at": DAY, "last_run_date": "2026-06-05", "missing_dates": [],
        "active": [{**record, "code": "000020", "status": "pending"}],
        "trades": [{
            **record, "fill_date": "2026-06-02", "fill_price": ENTRY, "exit_date": "2026-06-04", "exit_price": TARGET,
            "holding_days": 3, "reason": "target", "return_pct": round((TARGET / ENTRY - 1) * 100 - 0.3, 6),
        }],
        "unfilled": {"allowed": 0, "blocked": 0}, "void": {"allowed": 0, "blocked": 0},
    })
    body = await _public("plan-performance", path)
    (trade,) = body["recent_trades"]
    assert (trade["reason"], trade["exit_date"]) == ("target", "2026-06-04")
    assert trade["return_pct"] == pytest.approx(8.713, abs=0.001)
    assert (trade["fill_price"], trade["exit_price"]) == (None, None)
    assert body["summary"]["allowed"]["exit_counts"] == {"stop": 0, "target": 1, "expiry": 0}


async def test_plan_judgments(root: Path) -> None:
    row = {
        "code": "000010", "decision": "approve", "reason": f"거래량이 늘었다. {SENTENCE}",
        "judged_at": f"{DAY}T16:40:00+09:00", "received_at": f"{DAY}T16:41:00+09:00",
        "model": "m", "prompt_version": "v1", "input_hash": "0" * 64,
    }
    path = _save(root, f"plan_judgments/{DAY}.json", {"date": DAY, "history": [row]})
    for url in ("plan-judgments", f"plan-judgments?date={DAY}"):
        body = await _public(url, path)
        assert [r["reason"] for r in (*body["judgments"], *body.get("history", []))] == ["거래량이 늘었다."] * (
            2 if "date=" in url else 1
        )


async def test_performance(root: Path) -> None:
    position = {
        "ticker": "000010", "name": "가나", "signal_date": DAY, **PLAN, "breakout_line": CHASE, "holding_limit": 10,
        "quantity": 10, "avg_price": 70000, "close": 70100, "entry_date": DAY, "holding_days": 1,
    }
    order = {key: position[key] for key in ("ticker", "name", "signal_date", "entry", "stop", "target", "holding_limit")}
    account = {
        "label": "전략", "initial_capital": 50_000_000, "cash": 49_299_000,
        "positions": [position], "pending_orders": [{**order, "ticker": "000020"}],
        "trades": [{**position, "exit_date": DAY, "exit_price": TARGET, "reason": "target", "pnl": 100}],
        "equity_curve": [{"date": DAY, "equity": 50_000_000, "cash": 49_299_000, "positions_value": 701_000}],
    }
    path = _save(root, "paper_trading.json", {
        "schema_version": "1.0", "started_at": DAY, "last_run_date": DAY, "accounts": dict.fromkeys(LABELS, account),
        "benchmark_curve": [], "consumed_muse_generated_at": [],
    })
    public = (await _public("performance", path))["accounts"][0]
    held, (trade,), (pending,) = public["positions"][0], public["trades"], public["pending_orders"]
    assert (held["avg_price"], held["current_price"], held["unrealized_pnl"]) == (70000, 70100, 1000)
    assert (trade["pnl"], trade["reason"], trade["exit_price"]) == (100, "target", None)
    assert (pending["entry"], pending["stop"], pending["target"]) == (None, None, None)
    assert public["equity"] == 50_000_000


@pytest.mark.parametrize("text", [
    "진입가 15,000원", "손절 14500, 목표 16200", "15,000원에 매수", "1차 목표는 16,200원이다", "진입/손절/목표 15,000/14,500/16,200",
    "15,000~15,200원 구간에서 진입", "1만5천원 부근에서 분할 매수", "15,000 주변에서 진입", "15,000-15,200 사이 진입",
    "목표가 15만원", "stop 14,500", "15,000선 이탈 시 손절", "코스피와 무관하게 목표가 16,200원", "진입가 １５，０００원",
])
def test_price_sentences_are_removed(text: str) -> None:
    assert strip_price_text(text) == ""
    assert strip_price_text(f"수급이 좋다. {text}\n거래량 1.5배.") == "수급이 좋다. 거래량 1.5배."


@pytest.mark.parametrize("text", [
    "거래량이 늘었다.  추세가 좋다.\n\n과열은 아니다.", "외국인이 1,200억 원 순매수했다", "2026-12-28 진입 신호",
    "120일선 지지 뒤 진입", "목표 시가총액 3,000억", "코스피 2,600선 진입", "진입 원칙 3가지", "기관 100만 주 매수", "손절폭 3%",
    "현재가 15,000원", "",
])
def test_other_sentences_are_kept_as_is(text: str) -> None:
    assert strip_price_text(text) == text
