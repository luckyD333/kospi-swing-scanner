"""스크리너 계획 가상 원장: 체결·청산·비용·만기 규칙과 배치 실행."""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timedelta

import pandas as pd
import pytest

from core.dates import trading_sessions
from core.judge_data.convert import KST
from core.plan_judgments import build_candidate, input_hash, judgment_deadline
from core.plan_ledger import (
    HOLDING_LIMIT,
    DayBar,
    TickerBars,
    advance,
    initial_state,
    simulate,
    summarize,
    summarize_by_decision,
    validate_state,
)
from scripts.plan_ledger import load_ticker, run

DAY = date(2026, 6, 1)  # 월요일. 6월 3일은 지방선거 휴장
SESSIONS = trading_sessions(DAY, date(2026, 6, 30))
FLAT = DayBar(10_000, 10_100, 9_900, 10_000)
PLAN = {"entry": 10_000, "stop": 9_500, "target": 11_000}


def record(**changes):
    return {
        "code": "000010", "name": "가나", "signal_date": DAY.isoformat(), "status": "pending",
        "trade_allowed": True, "block_reasons": [], **PLAN, "rr": 2.0, "target_estimated": False,
        "stage": 4, "score": 70, "signal_close": 10_000, **changes,
    }


def history(*bars, confirmed=SESSIONS[-1]):
    """신호 다음 거래일부터의 봉. None 은 거래가 없던 날."""
    days = {d: b for d, b in zip(SESSIONS[1:], bars, strict=False) if b}
    return TickerBars({DAY: FLAT, **days}, confirmed)


def after(*bars, **changes):
    """bars 의 마지막 날까지 진행한 결과."""
    return simulate(record(**changes), history(*bars), SESSIONS[len(bars)])


def test_sessions_skip_holidays() -> None:
    assert SESSIONS[:3] == [date(2026, 6, 1), date(2026, 6, 2), date(2026, 6, 4)]
    assert trading_sessions(date(2026, 6, 3), date(2026, 6, 3)) == []
    assert trading_sessions(date(2026, 6, 4), date(2026, 6, 1)) == []


@pytest.mark.parametrize(("bar", "status", "price"), [
    (DayBar(10_200, 10_300, 10_000, 10_100), "open", 10_000),
    (DayBar(9_800, 9_950, 9_700, 9_900), "open", 9_800),
    (DayBar(10_200, 10_300, 10_010, 10_100), "unfilled", None),
    (None, "unfilled", None),
], ids=["저가가 지정가 도달", "더 낮은 시가", "미도달", "거래정지"])
def test_fill_only_on_next_session(bar, status, price) -> None:
    result = after(bar)
    assert (result["status"], result.get("fill_price")) == (status, price)
    if status == "unfilled":  # 다음 날 지정가에 닿아도 되살아나지 않는다
        assert after(bar, FLAT)["status"] == "unfilled"


@pytest.mark.parametrize(("bar", "reason", "price"), [
    (DayBar(9_900, 10_000, 9_500, 9_600), "stop", 9_500),
    (DayBar(9_300, 9_400, 9_200, 9_300), "stop", 9_300),
    (DayBar(10_500, 11_000, 10_400, 10_900), "target", 11_000),
    (DayBar(11_200, 11_500, 11_100, 11_300), "target", 11_200),
    (DayBar(10_000, 11_500, 9_400, 11_000), "stop", 9_500),
], ids=["손절", "손절가 아래 시가", "목표", "목표가 위 시가", "같은 날 둘 다 도달"])
def test_exit_prices_and_cost(bar, reason, price) -> None:
    trade = after(FLAT, bar)
    assert (trade["status"], trade["reason"], trade["exit_price"], trade["holding_days"]) == ("closed", reason, price, 2)
    assert trade["exit_date"] == "2026-06-04"
    assert trade["return_pct"] == pytest.approx((price / 10_000 - 1) * 100 - 0.3)


@pytest.mark.parametrize(("bar", "status", "reason"), [
    (DayBar(10_300, 11_200, 9_900, 10_100), "open", None),
    (DayBar(9_950, 11_200, 9_900, 11_000), "closed", "target"),
    (DayBar(10_300, 11_200, 9_400, 9_600), "closed", "stop"),
], ids=["장중 체결은 고가 순서를 알 수 없음", "시가 체결은 인정", "손절은 항상 인정"])
def test_exit_on_fill_day(bar, status, reason) -> None:
    result = after(bar)
    assert (result["status"], result.get("reason")) == (status, reason)


@pytest.mark.parametrize(("bar", "reason", "price"), [
    (DayBar(10_300, 11_200, 9_900, 11_000), "target", 11_000),
    (DayBar(11_300, 11_400, 9_900, 11_100), "target", 11_000),
    (DayBar(10_300, 11_200, 9_500, 11_100), "stop", 9_500),
    (DayBar(10_300, 11_200, 9_900, 10_990), None, None),
], ids=["종가가 목표", "목표 위 시가는 체결 전 가격", "손절 우선", "종가가 목표 미만"])
def test_intraday_fill_reaches_target_when_close_does(bar, reason, price) -> None:
    """장중 체결가는 목표보다 낮으므로 종가가 목표 이상이면 체결 뒤 목표를 지난 것이 확실하다."""
    result = after(bar)
    assert (result.get("reason"), result.get("exit_price"), result["fill_price"]) == (reason, price, 10_000)


def test_expiry_on_tenth_session() -> None:
    assert after(*[FLAT] * (HOLDING_LIMIT - 1))["status"] == "open"
    trade = after(*[FLAT] * (HOLDING_LIMIT - 1), DayBar(10_000, 10_100, 9_900, 10_050))
    assert (trade["reason"], trade["holding_days"], trade["exit_price"]) == ("expiry", HOLDING_LIMIT, 10_050)
    assert trade["exit_date"] == SESSIONS[HOLDING_LIMIT].isoformat()
    assert trade["return_pct"] == pytest.approx(0.2)


def test_halted_at_expiry_sells_on_next_traded_day() -> None:
    bars = [*[FLAT] * (HOLDING_LIMIT - 1), None]
    assert after(*bars)["status"] == "open"
    trade = after(*bars, FLAT)
    assert (trade["reason"], trade["holding_days"]) == ("expiry", HOLDING_LIMIT + 1)


@pytest.mark.parametrize("bar", [
    DayBar(9_400, 9_800, 9_300, 9_700), DayBar(11_200, 11_500, 10_700, 10_800),
], ids=["손절가 이탈", "목표가 도달"])
def test_reopen_after_halted_expiry_sells_at_close(bar) -> None:
    """만기일이 거래정지면 재개일에 손절·목표에 닿아도 종가에 판다."""
    trade = after(*[FLAT] * (HOLDING_LIMIT - 1), None, None, bar)
    assert (trade["reason"], trade["exit_price"], trade["holding_days"]) == ("expiry", bar.close, HOLDING_LIMIT + 2)
    on_time = after(*[FLAT] * (HOLDING_LIMIT - 1), bar)
    assert on_time["reason"] != "expiry", "만기일에 거래가 있으면 손절·목표가 먼저다"


def test_waits_for_confirmed_bars() -> None:
    """확정되지 않은 날은 미체결로 단정하지 않는다."""
    result = simulate(record(), history(FLAT, confirmed=DAY), SESSIONS[1])
    assert result["status"] == "pending"
    stale = TickerBars({DAY: FLAT._replace(close=9_000)}, DAY - timedelta(days=1))
    assert simulate(record(), stale, SESSIONS[1])["status"] == "pending"


def test_price_basis_change_voids_plan() -> None:
    assert after(FLAT, signal_close=20_000)["status"] == "void"
    split = DayBar(2_000, 2_020, 1_980, 2_000)
    assert after(FLAT, split)["status"] == "void", "5:1 분할을 손절로 기록하면 안 된다"


def screen(day, *stocks):
    return {
        "date": day, "generated_at": day + "T16:10:00+09:00",
        "stocks": [{
            "code": code, "name": code, "stage": 4, "score": 70, "base_date": base or day,
            "plan": None if allowed is None else {
                **PLAN, "rr": 2.0, "target_estimated": False, "trade_allowed": allowed,
                "block_reasons": [] if allowed else ["손익비 1 미만"],
            },
        } for code, allowed, base in stocks],
        "inputs": {code: {"last_bar": {"c": 10_000}} for code, _, _ in stocks},
    }


def test_advance_registers_once_per_group() -> None:
    state = initial_state(DAY.isoformat())
    stocks = [("000010", True, None), ("000020", False, None), ("000030", None, None), ("000040", True, "2026-05-29")]
    advance(state, "2026-06-01", screen("2026-06-01", *stocks), None)
    assert [(r["code"], r["trade_allowed"]) for r in state["active"]] == [("000010", True), ("000020", False)]

    # 둘 다 체결돼 보유 중이다. 같은 구분의 새 계획은 건너뛰고, 구분이 바뀐 계획은 따로 기록한다
    again = screen("2026-06-02", ("000010", True, None), ("000020", True, None))
    advance(state, "2026-06-02", again, lambda code: history(FLAT))
    assert [(r["code"], r["trade_allowed"], r["signal_date"], r["status"]) for r in state["active"]] == [
        ("000010", True, "2026-06-01", "open"), ("000020", False, "2026-06-01", "open"),
        ("000020", True, "2026-06-02", "pending"),
    ]
    validate_state(state)


def test_summary_separates_allowed_and_blocked() -> None:
    state = initial_state(DAY.isoformat())
    state["last_run_date"] = "2026-06-04"
    win, loss = DayBar(10_500, 11_000, 10_400, 10_900), DayBar(9_900, 10_000, 9_500, 9_600)
    state["trades"] = [after(FLAT, win), after(FLAT, loss), after(FLAT, loss, trade_allowed=False)]
    state["active"] = [after(FLAT, code="000020"), record(code="000030")]
    state["unfilled"]["allowed"] = 1
    state["void"]["blocked"] = 2
    validate_state(state)
    result = summarize(state)
    allowed = result["allowed"]
    assert (allowed["trade_count"], allowed["win_rate_pct"]) == (2, 50)
    assert allowed["avg_return_pct"] == pytest.approx((9.7 - 5.3) / 2)
    assert (allowed["avg_win_pct"], allowed["avg_loss_pct"]) == (pytest.approx(9.7), pytest.approx(-5.3))
    assert (allowed["open_count"], allowed["pending_count"], allowed["fill_rate_pct"]) == (1, 1, 75)
    assert allowed["exit_counts"] == {"stop": 1, "target": 1, "expiry": 0}
    assert (result["blocked"]["trade_count"], result["blocked"]["win_rate_pct"], result["blocked"]["void_count"]) == (1, 0, 2)
    assert result["all"]["trade_count"] == 3
    empty = summarize(initial_state(DAY.isoformat()))["all"]
    assert (empty["win_rate_pct"], empty["avg_return_pct"], empty["fill_rate_pct"]) == (None, None, None)


# ── LLM shadow 판정 연결 ──


def test_candidate_hash_ignores_votes_and_tracks_plan() -> None:
    stock = screen("2026-06-01", ("000010", True, None))["stocks"][0]
    first = build_candidate(stock)
    assert len(first["input_hash"]) == 64
    assert build_candidate({**stock, "votes24": {"buy": 24}, "judges": []}) == first
    assert not {"votes24", "masters", "judges"} & set(first)
    changed = build_candidate({**stock, "plan": {**stock["plan"], "stop": 9_400}})
    assert changed["input_hash"] != first["input_hash"]
    # 문서의 계산 방법: input_hash 를 뺀 후보를 정렬된 JSON 으로 다시 해시하면 같은 값이다
    received = json.loads(json.dumps(first))
    assert received.pop("input_hash") == input_hash(received)


@pytest.mark.parametrize("change", [
    {"price": 10_350}, {"pct_change": 3.5}, {"matched": ["K41"]}, {"unknown": ["K41"]}, {"missing_inputs": ["news"]},
])
def test_hash_ignores_intraday_values(change) -> None:
    stock = screen("2026-06-01", ("000010", True, None))["stocks"][0]
    assert build_candidate({**stock, **change})["input_hash"] == build_candidate(stock)["input_hash"]


@pytest.mark.parametrize("change", [
    {"code": "000020"}, {"base_date": "2026-06-02"}, {"score": 1}, {"verdict": "매도"}, {"stage": 2},
    {"stage_sub": "1-A 하락"}, {"plan": {"entry": 1}}, {"plan": {"stop": 1}}, {"plan": {"target": 1}},
    {"plan": {"trade_allowed": False}}, {"plan": {"block_reasons": ["제외 조건: 악재 공시"]}},
])
def test_hash_tracks_plan_values(change) -> None:
    stock = screen("2026-06-01", ("000010", True, None))["stocks"][0]
    if "plan" in change:
        change = {"plan": {**stock["plan"], **change["plan"]}}
    assert build_candidate({**stock, **change})["input_hash"] != build_candidate(stock)["input_hash"]


def test_deadline_is_next_session_open() -> None:
    assert judgment_deadline(date(2026, 6, 2)).isoformat() == "2026-06-04T09:00:00+09:00", "6월 3일 휴장"
    assert judgment_deadline(date(2026, 6, 5)).isoformat() == "2026-06-08T09:00:00+09:00"


def test_ledger_keeps_judgment_key_of_dropped_plans() -> None:
    state = initial_state(DAY.isoformat())
    day_one = screen("2026-06-01", ("000010", True, None), ("000020", True, None), ("000030", False, None))
    advance(state, "2026-06-01", day_one, None)
    hashes = {s["code"]: build_candidate(s)["input_hash"] for s in day_one["stocks"]}
    assert {r["code"]: r["input_hash"] for r in state["active"]} == hashes

    high = DayBar(10_300, 10_400, 10_200, 10_300)
    bars = {"000010": history(FLAT), "000020": history(high), "000030": history(high)}
    advance(state, "2026-06-02", None, bars.__getitem__)
    assert state["dropped"] == [
        {"code": code, "signal_date": "2026-06-01", "trade_allowed": allowed, "input_hash": hashes[code],
         "status": "unfilled"}
        for code, allowed in (("000020", True), ("000030", False))
    ]
    assert state["unfilled"] == {"allowed": 1, "blocked": 1}


def test_summary_by_decision_adds_up() -> None:
    state = initial_state(DAY.isoformat())
    win, loss = DayBar(10_500, 11_000, 10_400, 10_900), DayBar(9_900, 10_000, 9_500, 9_600)
    state["trades"] = [after(FLAT, win, code="000001"), after(FLAT, loss, code="000002"), after(FLAT, loss, code="000003")]
    state["active"] = [after(FLAT, code="000001"), record(code="000004", trade_allowed=False)]
    state["dropped"] = [record(code="000001", status="unfilled"), record(code="000002", status="void")]
    state["unfilled"]["allowed"] = state["void"]["allowed"] = 1
    decisions = {"000001": "approve", "000002": "reject", "000004": "reduce"}
    result = summarize_by_decision(state, lambda r: decisions.get(r["code"], "none"))
    allowed = result["allowed"]
    assert list(allowed) == ["approve", "reduce", "reject", "none"]
    assert (allowed["approve"]["trade_count"], allowed["approve"]["win_rate_pct"]) == (1, 100)
    assert allowed["approve"]["fill_rate_pct"] == pytest.approx(200 / 3)
    assert (allowed["reject"]["avg_return_pct"], allowed["reject"]["void_count"]) == (pytest.approx(-5.3), 1)
    assert (allowed["none"]["trade_count"], allowed["reduce"]["trade_count"]) == (1, 0)
    assert result["blocked"]["reduce"]["pending_count"] == 1
    total = summarize(state)
    for name, rows in result.items():
        for key in ("trade_count", "open_count", "pending_count", "unfilled_count", "void_count"):
            assert sum(r[key] for r in rows.values()) == total[name][key], (name, key)


# ── 배치 ──


def write_history(root, day, *stocks) -> None:
    path = root / "judge_history" / f"{day}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(screen(day, *stocks)), encoding="utf-8")


def write_bars(root, code, bars: dict, saved: str) -> None:
    path = root / "1D" / f"{code}.parquet"
    path.parent.mkdir(exist_ok=True)
    pd.DataFrame(list(bars.values()), index=pd.to_datetime(list(bars)), columns=DayBar._fields).to_parquet(path)
    stamp = datetime.fromisoformat(saved).replace(tzinfo=KST).timestamp()
    os.utime(path, (stamp, stamp))


def load(root) -> dict:
    return json.loads((root / "plan_ledger.json").read_text(encoding="utf-8"))


def test_batch_fills_next_day_and_is_idempotent(tmp_path) -> None:
    write_history(tmp_path, "2026-06-01", ("000010", True, None))
    assert run("2026-06-01", tmp_path, tmp_path)
    assert [r["status"] for r in load(tmp_path)["active"]] == ["pending"]
    before = (tmp_path / "plan_ledger.json").read_bytes()
    assert not run("2026-06-01", tmp_path, tmp_path)
    assert not run("2026-06-03", tmp_path, tmp_path), "휴장일"
    assert (tmp_path / "plan_ledger.json").read_bytes() == before

    write_history(tmp_path, "2026-06-02")
    write_bars(tmp_path, "000010", {"2026-06-01": FLAT, "2026-06-02": FLAT}, "2026-06-02T16:12:00")
    assert run("2026-06-02", tmp_path, tmp_path)
    [held] = load(tmp_path)["active"]
    assert (held["status"], held["fill_date"], held["fill_price"]) == ("open", "2026-06-02", 10_000)
    with pytest.raises(ValueError, match="까지 정산"):
        run("2026-06-01", tmp_path, tmp_path)


def test_batch_ignores_bar_saved_before_close(tmp_path) -> None:
    """14시에 저장된 봉으로 체결을 판단하지 않고, 마감 봉이 들어온 다음 실행에서 이어서 정산한다."""
    write_history(tmp_path, "2026-06-01", ("000010", True, None))
    run("2026-06-01", tmp_path, tmp_path)
    write_history(tmp_path, "2026-06-02")
    high = DayBar(10_300, 10_400, 10_200, 10_300)
    write_bars(tmp_path, "000010", {"2026-06-01": FLAT, "2026-06-02": high}, "2026-06-02T14:02:00")
    run("2026-06-02", tmp_path, tmp_path)
    assert load(tmp_path)["active"][0]["status"] == "pending"

    write_history(tmp_path, "2026-06-04")
    write_bars(tmp_path, "000010", {"2026-06-01": FLAT, "2026-06-02": FLAT, "2026-06-04": FLAT}, "2026-06-04T16:12:00")
    run("2026-06-04", tmp_path, tmp_path)
    [held] = load(tmp_path)["active"]
    assert (held["fill_date"], held["holding_days"]) == ("2026-06-02", 2)


def test_batch_catches_up_skipped_days(tmp_path) -> None:
    write_history(tmp_path, "2026-06-01", ("000010", True, None))
    run("2026-06-01", tmp_path, tmp_path)
    write_history(tmp_path, "2026-06-04", ("000020", True, None))
    write_history(tmp_path, "2026-06-05")
    for code in ("000010", "000020"):
        write_bars(tmp_path, code, {str(d): FLAT for d in SESSIONS[:4]}, "2026-06-05T16:12:00")
    run("2026-06-05", tmp_path, tmp_path)
    state = load(tmp_path)
    assert state["missing_dates"] == ["2026-06-02"]
    assert [(r["code"], r["signal_date"], r["fill_date"]) for r in state["active"]] == [
        ("000010", "2026-06-01", "2026-06-02"), ("000020", "2026-06-04", "2026-06-05"),
    ]


HIGH = DayBar(10_300, 10_400, 10_050, 10_090)  # 지정가 10,000 에 닿지 않고, 종가는 신호일 종가 대조(1%) 안이다


@pytest.mark.parametrize("bars", [
    [HIGH, FLAT, FLAT, FLAT],
    [FLAT, DayBar(9_900, 10_000, 9_500, 9_900), FLAT, FLAT],
    [HIGH, HIGH, HIGH, FLAT],
    [FLAT, FLAT, FLAT, FLAT],
], ids=["미체결 뒤 다음 계획 진행", "보유 중 손절", "계획마다 미체결", "계속 보유"])
def test_late_bars_give_same_ledger_as_on_time(tmp_path, bars) -> None:
    """일봉이 며칠 늦어도 그 사이 나온 계획이 빠지지 않고, 제때 정산한 원장과 같아진다."""
    days = [str(d) for d in SESSIONS[:5]]
    prices = dict(zip(days, [FLAT, *bars], strict=True))
    results = {}
    for name in ("on_time", "late"):
        root = tmp_path / name
        root.mkdir()
        for i, day in enumerate(days):
            # 6월 2일에는 허용 계획이 없고 차단 계획만 있다
            write_history(root, day, ("000010", i != 1, None))
            if name == "on_time" or i in (0, 4):
                write_bars(root, "000010", dict(list(prices.items())[:i + 1]), f"{day}T16:12:00")
            assert run(day, root, root)
            if name == "late" and i == 3:
                assert [(u["trade_allowed"], u["signal_date"]) for u in load(root)["unsettled"]] == [
                    (True, days[2]), (True, days[3]),
                ]
        results[name] = load(root)
    late, on_time = results["late"], results["on_time"]
    for state in (late, on_time):
        assert state["unsettled"] == []
        for key in ("active", "trades", "dropped"):
            state[key].sort(key=lambda r: (r["signal_date"], r["trade_allowed"]))
    assert late == on_time


def test_unsettled_plan_waits_until_its_own_day_is_confirmed(tmp_path) -> None:
    """일부 날짜만 복구되면 확정된 날까지만 정하고 나머지는 계속 남긴다."""
    days = [str(d) for d in SESSIONS[:5]]
    for day in days[:4]:
        write_history(tmp_path, day, ("000010", True, None))
        run(day, tmp_path, tmp_path)
    assert [u["signal_date"] for u in load(tmp_path)["unsettled"]] == days[1:4]

    # 6월 2일 봉까지만 들어왔다. 첫 계획은 미체결로 끝나고 2일 계획이 등록된다
    write_history(tmp_path, days[4])
    write_bars(tmp_path, "000010", {days[0]: FLAT, days[1]: HIGH}, f"{days[1]}T16:12:00")
    run(days[4], tmp_path, tmp_path)
    state = load(tmp_path)
    assert [(r["signal_date"], r["status"]) for r in state["active"]] == [(days[1], "pending")]
    assert [u["signal_date"] for u in state["unsettled"]] == days[2:4]
    assert state["unfilled"]["allowed"] == 1


def test_missing_history_of_unsettled_day_keeps_ledger(tmp_path) -> None:
    for day in ("2026-06-01", "2026-06-02"):
        write_history(tmp_path, day, ("000010", True, None))
        run(day, tmp_path, tmp_path)
    before = (tmp_path / "plan_ledger.json").read_bytes()
    (tmp_path / "judge_history" / "2026-06-02.json").unlink()
    write_history(tmp_path, "2026-06-04")
    write_bars(tmp_path, "000010", {"2026-06-01": FLAT, "2026-06-02": HIGH, "2026-06-04": FLAT}, "2026-06-04T16:12:00")
    with pytest.raises(FileNotFoundError, match="2026-06-02"):
        run("2026-06-04", tmp_path, tmp_path)
    assert (tmp_path / "plan_ledger.json").read_bytes() == before


@pytest.mark.parametrize("row", [
    {"code": "000099"}, {"signal_date": "2026-06-01"}, {"signal_date": "2026-06-05"},
], ids=["진행 중이 아닌 종목", "앞 계획과 같은 날", "정산 전 날짜"])
def test_validate_rejects_bad_unsettled(row) -> None:
    state = {**initial_state("2026-06-01"), "last_run_date": "2026-06-04", "active": [record()]}
    good = {"code": "000010", "trade_allowed": True, "signal_date": "2026-06-02"}
    validate_state({**state, "unsettled": [good]})
    for rows in ([{**good, **row}], [good, good]):
        with pytest.raises(ValueError, match="미확정"):
            validate_state({**state, "unsettled": rows})
    del state["unsettled"]
    validate_state(state)  # 필드가 생기기 전 원장


def test_batch_fails_without_today_history(tmp_path) -> None:
    with pytest.raises(FileNotFoundError, match="판정 이력 없음"):
        run("2026-06-01", tmp_path, tmp_path)
    assert not (tmp_path / "plan_ledger.json").exists()


def test_batch_keeps_corrupt_ledger(tmp_path) -> None:
    write_history(tmp_path, "2026-06-01", ("000010", True, None))
    run("2026-06-01", tmp_path, tmp_path)
    state = load(tmp_path)
    state["unfilled"]["allowed"] = -1
    path = tmp_path / "plan_ledger.json"
    path.write_text(json.dumps(state), encoding="utf-8")
    before = path.read_bytes()
    write_history(tmp_path, "2026-06-02")
    with pytest.raises(ValueError, match="집계 오류"):
        run("2026-06-02", tmp_path, tmp_path)
    assert path.read_bytes() == before


def test_load_ticker_drops_halted_rows(tmp_path) -> None:
    halted = DayBar(0, 0, 0, 10_000)
    write_bars(tmp_path, "000010", {"2026-06-01": FLAT, "2026-06-02": halted}, "2026-06-02T16:12:00")
    loaded = load_ticker(tmp_path, "000010")
    assert list(loaded.bars) == [DAY] and loaded.confirmed == date(2026, 6, 2)
    assert load_ticker(tmp_path, "999999") == TickerBars({}, date.min)


def test_close_batch_order() -> None:
    """마감 배치만 이력을 남기고, 원장 정산은 계좌 정산 뒤에 실행한다."""
    with open("deploy/close.sh", encoding="utf-8") as file:
        close = file.read()
    order = [close.index(s) for s in (
        "build_judge.py --data-dir data --cache-root .cache --save-history",
        "scripts/collect.py", "cli.py", "scripts/paper_trade.py", "scripts/plan_ledger.py",
    )]
    assert order == sorted(order)
    for name in ("deploy/intraday.sh", "deploy/deploy.sh"):
        with open(name, encoding="utf-8") as file:
            assert "--save-history" not in file.read()
