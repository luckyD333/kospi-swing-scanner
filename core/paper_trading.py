"""마감 일봉으로 처리하는 독립 가상 계좌."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal

from core.dates import is_same_trading_day

INITIAL = 50_000_000
BUDGET = 10_000_000
LIMIT = 5
ONE = "strategy_one_d_v2"
SIX = "strategy_six_channel_grid"
R3 = "strategy_core_r3"
MUSE = "muse_recommendation"
LABELS = {
    ONE: "과매도 반등",
    SIX: "돌파 후 지지 확인",
    "strategy_seven_cfi": "추세 전환",
    "strategy_core_r1": "저점 급락 반전",
    "strategy_core_r5": "신저가 반등",
    R3: "수렴 돌파+수급 확인",
    "strategy_core_r4": "3일 하락 후 첫 상승+수급 확인",
    MUSE: "AI 추천",
}
KST = timezone(timedelta(hours=9))


def account_tickers(state: dict) -> set[str]:
    return {
        p["ticker"]
        for a in state["accounts"].values()
        for p in a["positions"] + a["pending_orders"]
    }


def initial_state(day: str) -> dict:
    return {
        "schema_version": "1.0",
        "started_at": day,
        "last_run_date": None,
        "accounts": {
            key: {
                "label": label,
                "initial_capital": INITIAL,
                "cash": INITIAL,
                "positions": [],
                "pending_orders": [],
                "trades": [],
                "equity_curve": [],
            }
            for key, label in LABELS.items()
        },
        "benchmark_curve": [],
        "consumed_muse_generated_at": [],
    }


def account_id(key: str) -> str:
    if re.fullmatch(r"strategy_one_(d|w|1h)_v2(_r[12])?", key):
        return ONE
    return SIX if key == SIX + "_w" else key


def money(value) -> Decimal:
    """체결 단가와 잔액은 0.000001원 단위로 반올림하고 JSON에는 숫자로 기록한다."""
    return Decimal(str(value)).quantize(Decimal("0.000001"), rounding=ROUND_HALF_UP)


def validate_state(state: dict) -> None:
    if state["schema_version"] != "1.0" or state["accounts"].keys() != LABELS.keys():
        raise ValueError("계좌 파일 형식 오류")
    last = date.fromisoformat(state["last_run_date"])
    start = date.fromisoformat(state["started_at"])
    for key, a in state["accounts"].items():
        curve = a["equity_curve"]
        if a["initial_capital"] != INITIAL or not curve:
            raise ValueError(f"{key} 초기 자본 또는 곡선 오류")
        previous = None
        for point in curve:
            day = date.fromisoformat(point["date"])
            cash = money(point["cash"])
            value = money(point["positions_value"])
            if (
                (previous is not None and day <= previous)
                or cash < 0
                or value < 0
                or money(point["equity"]) != cash + value
            ):
                raise ValueError(f"{key} 자산 곡선 오류")
            previous = day
        marked = sum(money(p["close"]) * p["quantity"] for p in a["positions"])
        if (
            date.fromisoformat(curve[0]["date"]) != start
            or previous != last
            or money(a["cash"]) != cash
            or marked != value
        ):
            raise ValueError(f"{key} 마감 잔액 또는 날짜 불일치")


def fresh_signal(s: dict, day: str) -> bool:
    try:
        stamp = datetime.fromisoformat(s["signal_date"])
    except (KeyError, TypeError, ValueError):
        return False
    source = (stamp.astimezone(KST) if stamp.tzinfo else stamp).date()
    strategy = s["strategy"]
    sid = strategy["id"]
    weekly = strategy.get("timeframe") == "1W" or "_w_" in sid or sid == SIX + "_w"
    # 일봉과 1h는 KST 당일만 허용한다. 같은 날 여러 봉은 occupied로 한 번만 주문한다.
    if not weekly:
        return source.isoformat() == day
    # W-FRI 라벨 당일 또는 금요일 휴장 후 첫 거래일에만 주문한다.
    current = date.fromisoformat(day)
    if source.weekday() != 4 or not 0 <= (current - source).days < 7:
        return False
    while source < current:
        if is_same_trading_day(source, source):
            return False
        source += timedelta(days=1)
    return True


def candidates(
    state: dict,
    day: str,
    signals: list,
    history: list,
    stock_codes: frozenset[str] | None = None,
) -> dict:
    """계좌별 주문 후보. stock_codes 는 뮤즈 추천에 허용할 주식 코드(판정 유니버스)다.

    추천 페이로드에는 상품 유형이 없어 목록에 있는 코드만 주문한다. 목록이 없으면(None) 뮤즈 주문을
    모두 막고 추천을 소비하지 않는다. 당일 마감 확정본만 쓰므로 다음 거래일에는 지난 추천을 주문하지 않는다.
    """
    groups = {key: [] for key in LABELS}
    for s in signals:
        key = account_id(s["strategy"]["id"])
        if key not in groups or key == MUSE or not fresh_signal(s, day):
            continue
        # 가상 계좌는 주식만 주문한다. ETF 신호는 화면 표시용이다.
        if s.get("pool") == "ETN_ETF" or s.get("product_type") in ("ETF", "ETN"):
            continue
        plan, ranking = s["trade_plan"], s["ranking"]
        decision = ranking.get("decision") or {}
        days = (
            plan.get("recommended_holding_bars")
            or plan.get("recommended_holding")
            or decision.get("recommended_holding_bars")
            or 7
        )
        groups[key].append(
            {
                "ticker": s["ticker"],
                "name": s["name"],
                "signal_date": s["signal_date"],
                "score": ranking["score"],
                "entry": plan["entry"],
                "stop": plan["stop"],
                "target": plan["target_1"],
                "holding_limit": 10 if key.startswith("strategy_core_") else int(days),
                "breakout_line": s.get("breakout_line")
                or (s.get("metadata") or {}).get("breakout_line"),
            }
        )
    for orders in groups.values():
        orders.sort(key=lambda o: -o["score"])

    if history and stock_codes is not None:
        # 생성 시각 내림차순 이력에서 당일 최신 확정본만 선택한다.
        latest = next(
            (
                entry for entry in history
                if entry.get("edition") == "close"
                and datetime.fromisoformat(entry["generated_at"]).astimezone(KST).date().isoformat() == day
            ),
            None,
        )
        if latest is None:
            return groups
        stamp = latest["generated_at"]
        consumed = state["consumed_muse_generated_at"]
        if stamp not in consumed:
            consumed.append(stamp)
            for p in sorted(latest["picks"], key=lambda p: p["rank"])[:LIMIT]:
                if p["code"].upper() not in stock_codes:
                    continue
                groups[MUSE].append(
                    {
                        "ticker": p["code"],
                        "name": p["name"],
                        "signal_date": day,
                        "rank": p["rank"],
                        "entry": p.get("entry"),
                        "stop": p.get("stop"),
                        "target": p.get("target"),
                        "holding_limit": 10,
                        "breakout_line": None,
                    }
                )
    return groups


def fill(account: dict, day: str, bars: dict) -> None:
    for order in account["pending_orders"]:
        bar = bars.get(order["ticker"])
        if not bar:
            continue
        price = money(money(bar["open"]) * Decimal("1.001"))
        qty = int(BUDGET // price)
        cost = qty * price
        if not qty or cost > money(account["cash"]):
            continue
        account["cash"] = float(money(account["cash"]) - cost)
        position = dict(
            order,
            quantity=qty,
            avg_price=float(price),
            entry_date=day,
            holding_days=0,
            close=bar["close"],
        )
        position["stop"] = order["stop"] or float(money(price * Decimal("0.96")))
        position["target"] = order["target"] or float(money(price * Decimal("1.08")))
        account["positions"].append(position)
    account["pending_orders"] = []


def exit_quote(key: str, p: dict, bar: dict) -> tuple[str, float] | None:
    if bar["low"] <= p["stop"]:
        return "stop", min(bar["open"], p["stop"])
    if bar["high"] >= p["target"]:
        return "target", max(bar["open"], p["target"])
    if key == R3 and p["breakout_line"] and bar["close"] < p["breakout_line"] * 0.97:
        return "breakout", bar["close"]
    if p["holding_days"] >= p["holding_limit"]:
        return "expiry", bar["close"]
    return None


def settle(key: str, account: dict, day: str, bars: dict) -> None:
    remaining = []
    for p in account["positions"]:
        bar = bars.get(p["ticker"])
        p["holding_days"] += 1
        if bar:
            p["close"] = bar["close"]
        quote = exit_quote(key, p, bar) if bar else None
        if not quote:
            remaining.append(p)
            continue
        reason, base = quote
        price = money(money(base) * Decimal("0.999"))
        account["cash"] = float(money(account["cash"]) + price * p["quantity"])
        account["trades"].append(
            dict(
                p,
                exit_date=day,
                exit_price=float(price),
                reason=reason,
                pnl=float((price - money(p["avg_price"])) * p["quantity"]),
            )
        )
    account["positions"] = remaining


def advance(
    state: dict,
    day: str,
    bars: dict,
    signals: list,
    history: list,
    index_close: float | None,
    stock_codes: frozenset[str] | None = None,
) -> None:
    orders = candidates(state, day, signals, history, stock_codes)
    for key, account in state["accounts"].items():
        fill(account, day, bars)
        settle(key, account, day, bars)
        occupied = {p["ticker"] for p in account["positions"]}
        for order in orders[key]:
            if len(occupied) >= LIMIT:
                break
            if order["ticker"] not in occupied:
                account["pending_orders"].append(order)
                occupied.add(order["ticker"])
        value = sum(money(p["close"]) * p["quantity"] for p in account["positions"])
        cash = account["cash"]
        account["equity_curve"].append(
            {
                "date": day,
                "equity": float(money(cash) + value),
                "cash": cash,
                "positions_value": float(value),
            }
        )
    curve = state["benchmark_curve"]
    if index_close:
        base = curve[0]["close"] if curve else index_close
        curve.append(
            {"date": day, "close": index_close, "normalized": 100 * index_close / base}
        )
    state["last_run_date"] = day
