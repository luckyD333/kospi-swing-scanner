"""마감 계좌 원본을 수정하지 않고 현재가로 재평가한다."""

import json
import math
import os
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Literal

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, PositiveFloat, PositiveInt

from ..public_prices import public_account

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from core.dates import is_same_trading_day, trading_days_since
from core.paper_trading import KST, money, validate_state

router = APIRouter()
HEADERS = {"Cache-Control": "no-cache"}


class Record(BaseModel):
    model_config = ConfigDict(strict=True, extra="allow", allow_inf_nan=False)


class Order(Record):
    ticker: str
    name: str
    signal_date: str
    stop: PositiveFloat | None
    target: PositiveFloat | None
    holding_limit: PositiveInt


class Position(Order):
    quantity: PositiveInt
    avg_price: PositiveFloat
    close: PositiveFloat
    entry_date: str
    holding_days: PositiveInt
    stop: PositiveFloat
    target: PositiveFloat


class Trade(Position):
    exit_date: str
    exit_price: PositiveFloat
    reason: Literal["stop", "target", "expiry", "breakout"]
    pnl: float


class Point(Record):
    date: str
    equity: float
    cash: float
    positions_value: float


class Benchmark(Record):
    date: str
    close: PositiveFloat
    normalized: PositiveFloat


class Account(Record):
    label: str
    initial_capital: PositiveFloat
    cash: float
    positions: list[Position]
    pending_orders: list[Order]
    trades: list[Trade]
    equity_curve: list[Point] = Field(min_length=1)


class State(Record):
    schema_version: Literal["1.0"]
    started_at: str
    last_run_date: str
    accounts: dict[str, Account] = Field(min_length=8, max_length=8)
    benchmark_curve: list[Benchmark]
    consumed_muse_generated_at: list[str]


def quotes(root: Path, last: str) -> dict:
    try:
        snapshot = json.loads(
            (root / "market_snapshot.json").read_text(encoding="utf-8")
        )
        # 생성 시각 누락·파싱 실패는 종가 유지. offset 없는 시각은 KST로 해석한다.
        stamp = datetime.fromisoformat(snapshot["generated_at"])
        day = (stamp.astimezone(KST) if stamp.tzinfo else stamp).date()
        if (
            not is_same_trading_day(day, day)
            or trading_days_since(date.fromisoformat(last), day) != 1
        ):
            return {}
        return {
            ticker: row["current_price"]
            for ticker, row in snapshot["tickers"].items()
            if isinstance(row, dict)
            and type(row.get("current_price")) in (int, float)
            and 0 < row["current_price"] < math.inf
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return {}


def evaluate(key: str, account: Account, prices: dict) -> dict:
    result = account.model_dump()
    value = 0
    for p in result["positions"]:
        current = prices.get(p["ticker"], p["close"])
        p.update(
            current_price=current,
            unrealized_pnl=float(
                (money(current) - money(p["avg_price"])) * p["quantity"]
            ),
        )
        value += money(current) * p["quantity"]
    equity = float(money(account.cash) + value)
    peak = account.initial_capital
    mdd = 0.0
    for point in account.equity_curve:
        peak = max(peak, point.equity)
        mdd = min(mdd, (point.equity / peak - 1) * 100)
    count = len(account.trades)
    wins = sum(t.pnl > 0 for t in account.trades)
    result.update(
        id=key,
        equity=equity,
        positions_value=float(value),
        return_pct=(equity / account.initial_capital - 1) * 100,
        mdd_pct=mdd,
        win_rate_pct=100 * wins / count if count else None,
        trade_count=count,
    )
    return result


@router.get("/performance")
def get_performance() -> JSONResponse:
    root = Path(os.getenv("SIGNAL_API_DATA_DIR", "data"))
    try:
        raw = (root / "paper_trading.json").read_text(encoding="utf-8")
        state = State.model_validate(json.loads(raw))
        validate_state(state.model_dump())
        prices = quotes(root, state.last_run_date)
        return JSONResponse(
            {
                "status": "ok",
                "started_at": state.started_at,
                "last_run_date": state.last_run_date,
                "accounts": [public_account(evaluate(k, a, prices)) for k, a in state.accounts.items()],
                "benchmark_curve": [b.model_dump() for b in state.benchmark_curve],
            },
            headers=HEADERS,
        )
    except FileNotFoundError:
        return JSONResponse(
            {
                "status": "empty",
                "started_at": None,
                "last_run_date": None,
                "accounts": [],
                "benchmark_curve": [],
            },
            headers=HEADERS,
        )
    except (OSError, ValueError, RecursionError, ArithmeticError):
        return JSONResponse(
            {"error": "paper_trading_malformed"}, status_code=503, headers=HEADERS
        )
