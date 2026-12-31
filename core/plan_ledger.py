"""스크리너 매매 계획의 가상 원장. 계획대로 샀다면 어떻게 됐을지를 종목당 한 건씩 따로 계산한다.

금액·수량·현금 제약이 없는 수익률 기록이다. 8계좌 모의매매(core/paper_trading.py)와는 별개다.
체결·청산·비용 규칙: docs/plan-ledger.md
"""
from __future__ import annotations

import logging
import math
from collections.abc import Callable, Mapping
from datetime import date, timedelta
from functools import cache
from typing import Any, NamedTuple

from core.dates import trading_sessions
from core.engine.plan_judgments import DECISIONS, UNJUDGED, build_candidate, plan_stocks

logger = logging.getLogger(__name__)

SCHEMA_VERSION = "1.0"
ROUND_TRIP_COST_PCT = 0.3  # 왕복 수수료·세금·슬리피지. 수익률에서 한 번에 뺀다
HOLDING_LIMIT = 10  # 체결일을 1일로 센 거래일 수
GROUPS = ("allowed", "blocked")
EXIT_REASONS = ("stop", "target", "expiry")
_VIEWS = (("all", GROUPS), ("allowed", ("allowed",)), ("blocked", ("blocked",)))

# 신호일 종가가 캐시와 이만큼 다르거나 하루 변화가 가격제한폭을 넘으면 분할·증자로 가격 기준이 바뀐 것으로 본다
_BASIS_TOLERANCE = 0.01
_DAILY_RATIO = (0.69, 1.31)


class DayBar(NamedTuple):
    open: float
    high: float
    low: float
    close: float


class TickerBars(NamedTuple):
    """bars 에 없는 거래일은 거래가 없던 날이다. confirmed 뒤의 날짜는 아직 모른다."""

    bars: Mapping[date, DayBar]
    confirmed: date


def initial_state(day: str) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "started_at": day,
        "last_run_date": None,
        "missing_dates": [],
        "active": [],
        "trades": [],
        "unfilled": dict.fromkeys(GROUPS, 0),
        "void": dict.fromkeys(GROUPS, 0),
        "dropped": [],  # 미체결·무효로 끝난 계획의 키. LLM 판정별 체결률을 나누는 데 쓴다
        "unsettled": [],  # 일봉이 늦어 등록 여부를 정하지 못한 새 계획의 키. 일봉이 들어오면 그날부터 다시 처리한다
    }


def validate_state(state: Mapping[str, Any]) -> None:
    """손상된 원장 위에 계속 쌓지 않도록 저장 전후와 API 에서 확인한다."""
    if state["schema_version"] != SCHEMA_VERSION:
        raise ValueError("원장 버전 오류")
    if date.fromisoformat(state["started_at"]) > date.fromisoformat(state["last_run_date"]):
        raise ValueError("원장 날짜 오류")
    for key in ("unfilled", "void"):
        if set(state[key]) != set(GROUPS) or any(type(n) is not int or n < 0 for n in state[key].values()):
            raise ValueError(f"원장 {key} 집계 오류")
    if any(r["status"] not in ("pending", "open") for r in state["active"]):
        raise ValueError("원장 진행 상태 오류")
    keys = [_key(r) for r in state["active"]]
    if len(keys) != len(set(keys)):
        raise ValueError("원장 중복 보유")
    started = {_key(r): r["signal_date"] for r in state["active"]}
    waiting = [(_key(u), u["signal_date"]) for u in state.get("unsettled", [])]
    if len(waiting) != len(set(waiting)) or any(
        key not in started or not started[key] < day <= state["last_run_date"] for key, day in waiting
    ):
        raise ValueError("원장 미확정 날짜 오류")
    for t in state["trades"]:
        if t["reason"] not in EXIT_REASONS or not math.isclose(
            t["return_pct"], _return_pct(t["fill_price"], t["exit_price"]), abs_tol=1e-6,
        ):
            raise ValueError(f"원장 거래 오류: {t['code']} {t['signal_date']}")


def active_tickers(state: Mapping[str, Any]) -> set[str]:
    """유니버스에서 빠져도 정산용 일봉이 필요한 종목."""
    return {r["code"] for r in state["active"]}


def group_of(record: Mapping[str, Any]) -> str:
    return "allowed" if record["trade_allowed"] else "blocked"


def _key(record: Mapping[str, Any]) -> tuple[str, str]:
    return record["code"], group_of(record)


def _return_pct(fill: float, exit_price: float) -> float:
    return round((exit_price / fill - 1) * 100 - ROUND_TRIP_COST_PCT, 6)


def _exit_quote(record: Mapping[str, Any], bar: DayBar, held: int) -> tuple[str, float] | None:
    """(사유, 가격). 같은 날 손절과 목표에 모두 닿으면 순서를 알 수 없어 손절로 본다."""
    if held > HOLDING_LIMIT:
        return "expiry", bar.close  # 만기일에 거래가 없었다. 손절·목표를 따지지 않고 재개일 종가에 판다
    if bar.low <= record["stop"]:
        return "stop", min(bar.open, record["stop"])
    if held == 1 and bar.open > record["entry"]:
        # 장중에 체결된 날의 고가는 체결 전 가격일 수 있다. 종가가 목표 이상일 때만 체결 뒤 목표를 지난 것이 확실하다
        if bar.close >= record["target"]:
            return "target", record["target"]
    elif bar.high >= record["target"]:
        return "target", max(bar.open, record["target"])
    return ("expiry", bar.close) if held >= HOLDING_LIMIT else None


def simulate(record: Mapping[str, Any], history: TickerBars, through: date) -> dict[str, Any]:
    """신호 다음 거래일부터 through 까지 다시 계산한 기록. status 는 pending/open/closed/unfilled/void.

    매번 처음부터 계산하므로 며칠 걸러 실행하거나 일봉이 늦게 들어와도 결과가 같다.
    """
    out = {**record, "status": "pending"}
    signal_day = date.fromisoformat(record["signal_date"])
    bars, previous = history.bars, record["signal_close"]
    signal_bar = bars.get(signal_day)
    if signal_bar and history.confirmed >= signal_day and abs(signal_bar.close / previous - 1) > _BASIS_TOLERANCE:
        return {**out, "status": "void"}

    days = trading_sessions(signal_day + timedelta(days=1), min(through, history.confirmed))
    for held, day in enumerate(days, 1):
        bar = bars.get(day)
        if bar:
            if not _DAILY_RATIO[0] <= bar.close / previous <= _DAILY_RATIO[1]:
                return {**out, "status": "void"}
            previous = bar.close
        if held == 1:
            # 지정가는 다음 거래일 하루만 유효하다. 시가가 더 낮으면 시가에 체결된다
            if not bar or bar.low > record["entry"]:
                return {**out, "status": "unfilled"}
            out.update(status="open", fill_date=day.isoformat(), fill_price=min(bar.open, record["entry"]))
        out["holding_days"] = held
        if not bar:
            continue  # 거래정지일은 보유일로 세지만 팔 수는 없다
        out["last_close"] = bar.close
        quote = _exit_quote(record, bar, held)
        if quote:
            reason, price = quote
            return {
                **out, "status": "closed", "exit_date": day.isoformat(), "exit_price": price,
                "reason": reason, "return_pct": _return_pct(out["fill_price"], price),
            }
    return out


def new_records(screen: Mapping[str, Any], day: str) -> list[dict[str, Any]]:
    """마감 판정 이력의 계획. input_hash 는 LLM 판정이 같은 계획을 보고 한 것인지 확인하는 키다."""
    records = []
    for stock in plan_stocks(screen, day):
        plan = stock["plan"]
        records.append({
            "code": stock["code"], "name": stock["name"], "signal_date": day, "status": "pending",
            "trade_allowed": plan["trade_allowed"], "block_reasons": plan["block_reasons"],
            "entry": plan["entry"], "stop": plan["stop"], "target": plan["target"],
            "rr": plan["rr"], "target_estimated": plan["target_estimated"],
            "stage": stock["stage"], "score": stock["score"],
            "signal_close": screen["inputs"][stock["code"]]["last_bar"]["c"],
            "input_hash": build_candidate(stock)["input_hash"],
        })
    return records


def _finish(state: dict[str, Any], result: Mapping[str, Any], day: str) -> bool:
    """끝난 계획이면 원장에 옮기고 True."""
    status = result["status"]
    if status == "closed":
        state["trades"].append({k: v for k, v in result.items() if k not in ("status", "last_close")})
    elif status in ("unfilled", "void"):
        state[status][group_of(result)] += 1
        state.setdefault("dropped", []).append(
            {k: result.get(k) for k in ("code", "signal_date", "trade_allowed", "input_hash", "status")}
        )
        if status == "void":
            logger.warning("%s 가격 기준 변경으로 계획 무효 (%s, 신호일 %s)", day, result["code"], result["signal_date"])
    else:
        return False
    return True


def advance(
    state: dict[str, Any], day: str, screen: Mapping[str, Any] | None, load_bars: Callable[[str], TickerBars],
    load_screen: Callable[[str], Mapping[str, Any]] | None = None,
) -> None:
    """하루를 정산하고 그날 마감 계획을 등록한다. screen 이 None 이면 정산만 한다.

    같은 종목은 매매 허용·차단 구분별로 한 건만 진행한다. 진행 중에 나온 새 계획은 등록하지 않는다.
    일봉이 늦어 앞 계획이 그날 끝났는지 모르면 새 계획의 날짜를 unsettled 에 남긴다. 일봉이 들어오면
    load_screen 으로 그날 마감본을 다시 읽어 날짜순으로 처리하므로 제때 정산했을 때와 결과가 같다.
    """
    @cache
    def past_plans(signal_date: str) -> dict[tuple[str, str], dict[str, Any]]:
        if load_screen is None:
            raise ValueError(f"{signal_date} 마감본을 다시 읽을 수 없음")
        return {_key(r): r for r in new_records(load_screen(signal_date), signal_date)}

    today = date.fromisoformat(day)
    plans = {} if screen is None else {_key(r): r for r in new_records(screen, day)}
    waiting: dict[tuple[str, str], list[str]] = {}
    for row in state.get("unsettled", []):
        waiting.setdefault(_key(row), []).append(row["signal_date"])

    active, unsettled = [], []
    for record in state["active"]:
        key, history, left = _key(record), load_bars(record["code"]), []
        for signal_date in sorted(waiting.get(key, [])):
            through = date.fromisoformat(signal_date)
            result = simulate(record, history, through)
            if result["status"] in ("pending", "open"):
                if history.confirmed < through:
                    left.append(signal_date)
                continue  # 그날 일봉까지 확정됐는데 진행 중이면 원래 등록하지 않는 계획이다
            if key not in past_plans(signal_date):
                raise ValueError(f"{signal_date} 마감본에 미확정 계획이 없음: {record['code']}")
            _finish(state, result, day)
            record = past_plans(signal_date)[key]
        result = simulate(record, history, today)
        if _finish(state, result, day):
            continue
        active.append(result)
        if key in plans and history.confirmed < today:
            left.append(day)
        unsettled.extend(
            {"code": record["code"], "trade_allowed": record["trade_allowed"], "signal_date": d} for d in left
        )
    busy = {_key(r) for r in active}
    active.extend(r for key, r in plans.items() if key not in busy)
    state["active"], state["unsettled"] = active, unsettled
    state["last_run_date"] = day


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _stats(
    trades: list[Mapping[str, Any]], active: list[Mapping[str, Any]], unfilled: int, void: int,
) -> dict[str, Any]:
    """승리는 비용을 뺀 수익률이 0 보다 큰 거래다."""
    returns = [t["return_pct"] for t in trades]
    open_count = sum(r["status"] == "open" for r in active)
    filled = len(trades) + open_count
    return {
        "trade_count": len(trades),
        "win_rate_pct": 100 * sum(r > 0 for r in returns) / len(returns) if returns else None,
        "avg_return_pct": _mean(returns),
        "avg_win_pct": _mean([r for r in returns if r > 0]),
        "avg_loss_pct": _mean([r for r in returns if r <= 0]),
        "avg_holding_days": _mean([t["holding_days"] for t in trades]),
        "exit_counts": {reason: sum(t["reason"] == reason for t in trades) for reason in EXIT_REASONS},
        "open_count": open_count,
        "pending_count": len(active) - open_count,
        "unfilled_count": unfilled,
        "fill_rate_pct": 100 * filled / (filled + unfilled) if filled + unfilled else None,
        "void_count": void,
    }


def summarize(state: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """전체·매매 허용·차단(참고용)별 성과."""
    return {
        name: _stats(
            [t for t in state["trades"] if group_of(t) in groups],
            [r for r in state["active"] if group_of(r) in groups],
            sum(state["unfilled"][g] for g in groups),
            sum(state["void"][g] for g in groups),
        )
        for name, groups in _VIEWS
    }


def summarize_by_decision(
    state: Mapping[str, Any], decision_of: Callable[[Mapping[str, Any]], str],
) -> dict[str, dict[str, dict[str, Any]]]:
    """summarize 와 같은 집계를 LLM 판정(승인·축소·거부·무판정)별로 다시 나눈다."""
    rows = [
        (kind, group_of(r), decision_of(r), r)
        for kind in ("trades", "active", "dropped") for r in state.get(kind, [])
    ]

    def stats(groups: tuple[str, ...], decision: str) -> dict[str, Any]:
        picked: dict[str, list[Mapping[str, Any]]] = {"trades": [], "active": [], "dropped": []}
        for kind, group, judged, record in rows:
            if group in groups and judged == decision:
                picked[kind].append(record)
        dropped = [r["status"] for r in picked["dropped"]]
        return _stats(picked["trades"], picked["active"], dropped.count("unfilled"), dropped.count("void"))

    return {
        name: {decision: stats(groups, decision) for decision in (*DECISIONS, UNJUDGED)}
        for name, groups in _VIEWS
    }
