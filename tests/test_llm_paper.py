"""AI 추천 모의 계좌는 추천(muse_results)의 가격만 쓴다. LLM 가격 판정은 주문과 청산을 바꾸지 않는다."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd
import pytest

from core.paper_trading import INITIAL, MUSE
from scripts.paper_trade import run

DAY = "2026-06-01"
NEXT = "2026-06-02"
CODE = "000001"
BAR = {"open": 10000, "high": 10100, "low": 9900, "close": 10000}
PICK_PRICES = {"entry": 9800, "stop": 9500, "target": 11000}
# 추천보다 손절은 높고 목표는 낮다. 계좌가 이 가격을 쓰면 더 일찍 청산된다.
LLM_PRICES = {"entry": 10000, "stop": 9700, "target": 10500, "chaseLimit": 10100}


@pytest.fixture(autouse=True)
def _default_muse_dir(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MUSE_DATA_DIR", raising=False)


def _write(path: Path, body: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")


def _write_llm_judgment(root: Path) -> None:
    """signal-api 의 POST /api/llm-judgments 가 저장하는 형식."""
    _write(root / "llm_judgments" / f"{CODE}.json", {"code": CODE, "history": [{
        "judgment": {
            "id": "req-1", "code": CODE, "name": "종목", "source": "final", "strategy": None, "timeframe": None,
            "style": "swing", "filter": {"action": "enter_now", "win_prob": 60, "excludeCode": None},
            "price": {**LLM_PRICES, "win_prob": 60}, "reason": None, "state_summary": None,
            "judged_at": f"{DAY}T15:40:00+09:00", "model": "test-model", "prompt_version": "filter-price-v1",
        },
        "result": {"passed": True, "reasons": [], "prices": LLM_PRICES, "rr": 5 / 3, "excludeCode": None},
        "received_at": f"{DAY}T15:41:00+09:00",
    }]})


def _settle(root: Path, pick: dict[str, Any], bar: dict[str, float], llm: bool) -> tuple[dict, dict]:
    """추천한 날과 다음 거래일을 정산한다. (추천일의 AI 계좌, 다음 날의 전체 상태)."""
    if llm:
        _write_llm_judgment(root)
    _write(root / "muse_results.json", {"history": [{
        "edition": "close", "generated_at": f"{DAY}T15:45:00+09:00",
        "picks": [{"code": CODE, "name": "종목", "rank": 1, **pick}],
    }]})
    _write(root / "judge_screen.json", {
        "generated_at": f"{DAY}T16:00:00+09:00", "stocks": [{"code": CODE}], "failed": [],
    })
    (root / "1D").mkdir(parents=True)
    pd.DataFrame([{**BAR, **bar}], index=pd.to_datetime([NEXT])).to_parquet(root / "1D" / f"{CODE}.parquet")
    states = []
    for day in (DAY, NEXT):
        _write(root / "signals.json", {"target_date": day, "signals": []})
        assert run(day, root, root)
        states.append(json.loads((root / "paper_trading.json").read_text(encoding="utf-8")))
    return states[0]["accounts"][MUSE], states[1]


def test_order_keeps_recommendation_prices(tmp_path: Path) -> None:
    ordered, _ = _settle(tmp_path, PICK_PRICES, {}, llm=True)
    (order,) = ordered["pending_orders"]
    assert {key: order[key] for key in PICK_PRICES} == PICK_PRICES
    assert order["holding_limit"] == 10


@pytest.mark.parametrize(("bar", "reason", "base"), [
    ({"high": 10600}, None, None),
    ({"low": 9650}, None, None),
    ({"high": 11000}, "target", 11000),
    ({"low": 9500}, "stop", 9500),
    ({"high": 11000, "low": 9500}, "stop", 9500),
], ids=["LLM 목표만 도달", "LLM 손절만 도달", "추천 목표", "추천 손절", "같은 날 둘 다"])
def test_exit_uses_recommendation_prices(
    tmp_path: Path, bar: dict[str, float], reason: str | None, base: float | None,
) -> None:
    _, state = _settle(tmp_path / "llm", PICK_PRICES, bar, llm=True)
    account = state["accounts"][MUSE]
    if reason is None:
        (position,) = account["positions"]
        assert not account["trades"]
        # 다음 거래일 시가에 0.1% 를 더해 체결한다
        assert (position["avg_price"], position["quantity"]) == (10010, 999)
        assert account["cash"] == INITIAL - 999 * 10010
    else:
        (trade,) = account["trades"]
        assert not account["positions"]
        assert (trade["reason"], trade["exit_price"]) == (reason, pytest.approx(base * 0.999))

    # 판정 파일이 없을 때와 모든 계좌의 결과가 같다
    _, without = _settle(tmp_path / "plain", PICK_PRICES, bar, llm=False)
    assert state == without


def test_missing_recommendation_prices_are_not_filled_from_llm(tmp_path: Path) -> None:
    """추천에 가격이 없으면 LLM 가격이 아니라 기존 기본값(체결가 -4% / +8%)을 쓴다."""
    ordered, state = _settle(tmp_path, {}, {}, llm=True)
    (order,) = ordered["pending_orders"]
    assert (order["entry"], order["stop"], order["target"]) == (None, None, None)
    (position,) = state["accounts"][MUSE]["positions"]
    assert (position["stop"], position["target"]) == (9609.6, 10810.8)
