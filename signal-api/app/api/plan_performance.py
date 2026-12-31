"""스크리너 매매 계획 가상 원장의 성과 요약."""

import os
import sys
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, PositiveFloat, PositiveInt

from ..public_prices import public_plan_trade
from .plan_judgments import PlanJudgmentsMalformedError, load_decisions

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from core.engine.plan_judgments import UNJUDGED
from core.store import Store, StoreMalformedError, StoreNotFoundError
from core.plan_ledger import (
    HOLDING_LIMIT,
    ROUND_TRIP_COST_PCT,
    summarize,
    summarize_by_decision,
    validate_state,
)

router = APIRouter()
HEADERS = {"Cache-Control": "no-cache"}
RECENT_TRADES = 30


class Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="allow", allow_inf_nan=False)


class PlanRecord(Record):
    code: str
    name: str
    signal_date: str
    trade_allowed: bool
    block_reasons: list[str]
    entry: PositiveFloat
    stop: PositiveFloat
    target: PositiveFloat
    input_hash: str | None = None


class Dropped(Record):
    code: str
    signal_date: str
    trade_allowed: bool
    input_hash: str | None = None
    status: Literal["unfilled", "void"]


class Unsettled(Record):
    code: str
    signal_date: str
    trade_allowed: bool


class Active(PlanRecord):
    status: Literal["pending", "open"]


class Trade(PlanRecord):
    fill_date: str
    fill_price: PositiveFloat
    exit_date: str
    exit_price: PositiveFloat
    holding_days: PositiveInt
    reason: Literal["stop", "target", "expiry"]
    return_pct: float


class State(Record):
    schema_version: Literal["1.0"]
    started_at: str
    last_run_date: str
    missing_dates: list[str]
    active: list[Active]
    trades: list[Trade]
    unfilled: dict[str, int]
    void: dict[str, int]
    dropped: list[Dropped] = []
    unsettled: list[Unsettled] = []


def _judgment_view(state: dict[str, Any], recent: list[dict[str, Any]]) -> dict[str, Any]:
    """LLM 판정별 성과. 판정 파일이 손상돼도 원장 성과는 그대로 보여 준다."""
    records = [*state["trades"], *state["active"], *state["dropped"]]
    try:
        by_date = {day: load_decisions(day) for day in {r["signal_date"] for r in records}}

        def decision_of(record: dict[str, Any]) -> str:
            """신호일·종목·입력 해시가 모두 같은 판정. 다른 계획을 보고 한 판정은 무판정으로 센다."""
            return by_date[record["signal_date"]].get((record["code"], record["input_hash"]), UNJUDGED)

        judged = any(decision_of(r) != UNJUDGED for r in records)
        return {
            "decision_status": "ok" if judged else "empty",
            "decision_summary": summarize_by_decision(state, decision_of) if judged else None,
            "recent_trades": [
                {**t, "decision": None if (decision := decision_of(t)) == UNJUDGED else decision} for t in recent
            ],
        }
    except PlanJudgmentsMalformedError:
        return {
            "decision_status": "malformed", "decision_summary": None,
            "recent_trades": [{**t, "decision": None} for t in recent],
        }


# 거래가 쌓이면 파일이 커지므로 event loop 를 막지 않게 sync 함수로 둔다.
@router.get("/plan-performance")
def get_plan_performance() -> JSONResponse:
    data_dir = Path(os.getenv("SIGNAL_API_DATA_DIR", "data"))
    rules = {"cost_pct": ROUND_TRIP_COST_PCT, "holding_limit": HOLDING_LIMIT}
    try:
        state = State.model_validate(Store(data_dir).read("plan_ledger")).model_dump()
        validate_state(state)
        recent = sorted(state["trades"], key=lambda t: (t["exit_date"], t["signal_date"]), reverse=True)
        return JSONResponse(
            {
                "status": "ok",
                "started_at": state["started_at"],
                "last_run_date": state["last_run_date"],
                **rules,
                "missing_dates": state["missing_dates"],
                "summary": summarize(state),
                **_judgment_view(state, [public_plan_trade(t) for t in recent[:RECENT_TRADES]]),
            },
            headers=HEADERS,
        )
    except StoreNotFoundError:
        return JSONResponse(
            {
                "status": "empty", "started_at": None, "last_run_date": None, **rules,
                "missing_dates": [], "summary": None, "recent_trades": [],
                "decision_status": "empty", "decision_summary": None,
            },
            headers=HEADERS,
        )
    except (StoreMalformedError, OSError, ValueError, RecursionError):
        return JSONResponse({"error": "plan_ledger_malformed"}, status_code=503, headers=HEADERS)
