import json
import logging
import os
from datetime import date, timedelta

import pandas as pd
import pytest

from core.paper_trading import (
    INITIAL,
    MUSE,
    ONE,
    R3,
    SIX,
    advance,
    candidates,
    initial_state,
)
from core.store import Store
from scripts.paper_trade import run

PREV = "2026-05-29"
DAY = "2026-06-01"
NEXT = "2026-06-02"
BAR = {"open": 10000, "high": 10100, "low": 9900, "close": 10000}


def signal(i=1, key=ONE, days=None):
    return {
        "signal_date": DAY,
        "ticker": f"{i:06}",
        "name": "종목",
        "strategy": {"id": key},
        "ranking": {"score": i, "decision": {"recommended_holding_bars": days}},
        "trade_plan": {"entry": 9800, "stop": 9500, "target_1": 11000},
        "breakout_line": 10000,
    }


def seeded(*signals):
    state = initial_state(DAY)
    advance(state, DAY, {}, list(signals), [], None)
    return state


def test_account_labels():
    # signal-web/src/lib/strategy.ts 의 accountLabel 과 같은 이름을 쓴다.
    labels = {key: a["label"] for key, a in initial_state(DAY)["accounts"].items()}
    assert labels == {
        ONE: "과매도 반등",
        SIX: "돌파 후 지지 확인",
        "strategy_seven_cfi": "추세 전환",
        "strategy_core_r1": "저점 급락 반전",
        "strategy_core_r5": "신저가 반등",
        R3: "수렴 돌파+수급 확인",
        "strategy_core_r4": "3일 하락 후 첫 상승+수급 확인",
        MUSE: "AI 추천",
    }


def test_selection_and_variants():
    keys = [
        ONE,
        ONE,
        "strategy_one_1h_v2",
        ONE + "_r1",
        ONE + "_r2",
        ONE,
    ]
    state = seeded(
        *(signal(i, k) for i, k in enumerate(keys)), signal(5), signal(6, SIX)
    )
    accounts = state["accounts"]
    assert len(accounts) == 8
    assert [o["score"] for o in accounts[ONE]["pending_orders"]] == [5, 4, 3, 2, 1]
    assert accounts[SIX]["pending_orders"][0]["score"] == 6


def test_insufficient_cash():
    state = seeded(signal())
    a = state["accounts"][ONE]
    a["cash"] = 99999
    advance(state, NEXT, {"000001": BAR}, [], [], None)
    assert not a["pending_orders"] and not a["positions"] and a["cash"] == 99999


@pytest.mark.parametrize(
    "change,reason,base",
    [
        ({"low": 9500}, "stop", 9500),
        ({"high": 11000}, "target", 11000),
        ({"low": 9200, "high": 12000}, "stop", 9500),
        ({"open": 9300, "low": 9100}, "stop", 9300),
        ({"open": 11500, "high": 12000}, "target", 11500),
        ({"close": 9600, "low": 9550}, "breakout", 9600),
    ],
)
def test_exit(change, reason, base):
    state = seeded(signal(key=R3))
    advance(state, NEXT, {"000001": dict(BAR, **change)}, [], [], None)
    a = state["accounts"][R3]
    (trade,) = a["trades"]
    assert not a["positions"]
    assert trade["reason"] == reason
    assert trade["exit_price"] == pytest.approx(base * 0.999)
    assert a["cash"] == pytest.approx(INITIAL + trade["pnl"])


@pytest.mark.parametrize("key,days,limit", [(ONE, 2, 2), (SIX, None, 7), (R3, 2, 10)])
def test_expiry(key, days, limit):
    state = seeded(signal(key=key, days=days))
    a = state["accounts"][key]
    for i in range(1, limit + 1):
        day = (date.fromisoformat(DAY) + timedelta(days=i + 2 * (i // 5))).isoformat()
        assert not a["trades"]
        advance(state, day, {"000001": BAR}, [], [], None)
    (trade,) = a["trades"]
    assert trade["reason"] == "expiry" and trade["holding_days"] == limit
    assert trade["exit_price"] == 9990


def test_muse():
    state = initial_state(DAY)
    picks = [{"code": str(i), "name": "종목", "rank": i} for i in range(6, 0, -1)]
    picks[-1].update(stop=9200, target=12000)
    stamp = DAY + "T15:40:00+09:00"
    history = [{"edition": "close", "generated_at": stamp, "picks": picks}]
    codes = frozenset("123456")
    advance(state, DAY, {}, [], history, None, codes)
    a = state["accounts"][MUSE]
    assert [p["rank"] for p in a["pending_orders"]] == [1, 2, 3, 4, 5]
    advance(state, NEXT, {"1": BAR, "2": BAR}, [], history, None, codes)
    assert not a["pending_orders"]
    assert state["consumed_muse_generated_at"] == [stamp]
    first, second = a["positions"]
    assert (first["stop"], first["target"]) == (9200, 12000)
    assert second["stop"] == 9609.6 and second["target"] == 10810.8
    advance(state, "2026-06-04", {"1": BAR, "2": BAR}, [], [], None)
    assert len(a["positions"]) == 2


def muse_history(*codes):
    picks = [{"code": c, "name": "종목", "rank": i} for i, c in enumerate(codes, 1)]
    return [{"edition": "close", "generated_at": DAY + "T15:45:00+09:00", "picks": picks}]


def test_muse_orders_only_listed_stocks():
    """허용 목록 밖(ETF)은 빼고, 빈자리를 6위로 채우지 않으며, 추천은 소비한다."""
    state = initial_state(DAY)
    history = muse_history("069500", "000001", "0046a0", "000003", "000004", "000005")
    codes = frozenset({"000001", "0046A0", "000003", "000004", "000005"})
    orders = candidates(state, DAY, [], history, codes)[MUSE]
    assert [o["ticker"] for o in orders] == ["000001", "0046a0", "000003", "000004"]
    assert state["consumed_muse_generated_at"] == [history[0]["generated_at"]]


def test_muse_without_stock_list_is_held_until_list_returns():
    state = initial_state(DAY)
    history = muse_history("069500", "000001")
    orders = candidates(state, DAY, [signal()], history)
    assert orders[MUSE] == [] and len(orders[ONE]) == 1
    assert state["consumed_muse_generated_at"] == []
    orders = candidates(state, NEXT, [], history, frozenset({"000001"}))
    assert orders[MUSE] == []
    assert not state["consumed_muse_generated_at"]


def test_only_today_close():
    state = initial_state(DAY)
    close = muse_history("000001")[0]
    codes = frozenset({"000001"})
    other = [dict(close, edition=e) for e in ("intraday", None)]
    assert not candidates(state, DAY, [], other, codes)[MUSE]
    assert candidates(state, DAY, [], other + [close], codes)[MUSE]


@pytest.mark.parametrize(
    "screen_day,want", [(DAY, ["000001", "000002"]), ("2026-05-29", []), (None, [])]
)
def test_batch_muse_uses_same_day_judge_screen(tmp_path, monkeypatch, screen_day, want):
    """판정에 실패한 종목(failed)도 주식이므로 허용한다. 파일이 없거나 당일이 아니면 전부 보류한다."""
    monkeypatch.delenv("MUSE_DATA_DIR", raising=False)
    (tmp_path / "signals.json").write_text(
        json.dumps({"target_date": DAY, "signals": [signal()]})
    )
    (tmp_path / "muse_results.json").write_text(
        json.dumps({"history": muse_history("069500", "000001", "000002")})
    )
    if screen_day:
        write_screen(tmp_path, screen_day)
    assert run(DAY, tmp_path, tmp_path)
    state = json.loads((tmp_path / "paper_trading.json").read_bytes())
    orders = {k: [o["ticker"] for o in a["pending_orders"]] for k, a in state["accounts"].items()}
    assert orders[MUSE] == want and orders[ONE] == ["000001"]
    assert bool(state["consumed_muse_generated_at"]) == bool(want)


def write_screen(path, day):
    (path / "judge_screen.json").write_text(json.dumps({
        "generated_at": day + "T16:00:00+09:00",
        "stocks": [{"code": "000001"}], "failed": [{"code": "000002"}],
    }))


def test_batch(tmp_path, monkeypatch):
    def execute(day):
        (tmp_path / "signals.json").write_text(
            json.dumps(
                {"target_date": day, "signals": [dict(signal(), signal_date=day)]}
            )
        )
        return run(day, tmp_path, tmp_path)

    path = tmp_path / "paper_trading.json"
    (tmp_path / "1D").mkdir()
    pd.DataFrame([BAR], index=pd.to_datetime([NEXT])).to_parquet(
        tmp_path / "1D/000001.parquet"
    )
    (tmp_path / "judge_cache").mkdir()
    (tmp_path / "judge_cache/KOSPI.json").write_text(
        '{"20260601":3000,"20260602":3300}'
    )
    muse = tmp_path / "muse"
    muse.mkdir()
    monkeypatch.setenv("MUSE_DATA_DIR", str(muse))
    (muse / "muse_results.json").write_text(json.dumps({"history": [{
        "edition": "close", "generated_at": DAY + "T15:40:00+09:00",
        "picks": [{"code": "000001", "name": "종목", "rank": 1}],
    }]}))
    write_screen(tmp_path, DAY)
    assert execute(DAY)
    assert json.loads(path.read_bytes())["accounts"][MUSE]["pending_orders"][0]["ticker"] == "000001"
    original = path.read_bytes()
    assert not json.loads(original)["accounts"][ONE]["positions"]

    def fail(src, dst):
        assert src.parent == dst.parent and dst == path and src != dst
        raise OSError

    with monkeypatch.context() as m:
        m.setattr(os, "replace", fail)
        assert not execute(DAY)
        with pytest.raises(OSError):
            execute(NEXT)
    assert original == path.read_bytes()
    assert not list(tmp_path.glob(".paper_trading.json.tmp.*"))
    assert execute(NEXT)
    state = json.loads(path.read_bytes())
    assert state["benchmark_curve"][-1]["normalized"] == 110
    account = state["accounts"][ONE]
    (p,) = account["positions"]
    assert p["avg_price"] == 10010 and p["quantity"] == 999
    assert account["cash"] == INITIAL - 999 * 10010
    assert account["equity_curve"][-1]["equity"] == INITIAL - 9990
    assert not account["pending_orders"]


@pytest.mark.parametrize("key", [ONE, "strategy_one_1h_v2"])
def test_same_day_only(key):
    s = signal(key=key)
    state = initial_state(NEXT)
    advance(state, NEXT, {}, [s, dict(s, signal_date=None)], [], None)
    assert not state["accounts"][ONE]["pending_orders"]
    s["signal_date"] = NEXT + "T15:45:00+09:00"
    state = initial_state(NEXT)
    advance(state, NEXT, {}, [s, s], [], None)
    assert len(state["accounts"][ONE]["pending_orders"]) == 1


@pytest.mark.parametrize("key,account", [("strategy_one_w_v2", ONE), (SIX + "_w", SIX)])
@pytest.mark.parametrize(
    "friday,first,second",
    [
        ("2026-06-05", "2026-06-05", "2026-06-08"),
        ("2026-12-25", "2026-12-28", "2026-12-29"),
    ],
)
def test_weekly_once(key, account, friday, first, second):
    s = dict(signal(key=key), signal_date=friday)
    state = initial_state(first)
    advance(state, first, {}, [s], [], None)
    a = state["accounts"][account]
    assert a["pending_orders"][0]["signal_date"] == friday
    advance(state, second, {"000001": dict(BAR, low=9400)}, [s], [], None)
    assert a["trades"] and not a["pending_orders"]


def test_exact_cash():
    state = seeded(signal())
    a = state["accounts"][ONE]
    a["cash"] = 9_999_269.28
    a["pending_orders"][0]["stop"] = 950
    advance(state, NEXT, {"000001": dict.fromkeys(BAR, 1008)}, [], [], None)
    assert a["positions"][0]["quantity"] == 9910
    assert a["cash"] == 0


@pytest.mark.parametrize(
    "case", ["intraday", "wrong_target", "skipped", "cash", "missing"]
)
def test_abort_preserves_file(tmp_path, case):
    from datetime import datetime

    path = tmp_path / "paper_trading.json"
    state = seeded(signal())
    if case == "cash":
        state["accounts"][ONE]["cash"] *= 10
    path.write_text(json.dumps(state))
    original = path.read_bytes()
    day = "2026-06-04" if case == "skipped" else NEXT
    (tmp_path / "signals.json").write_text(
        json.dumps(
            {"target_date": DAY if case == "wrong_target" else day, "signals": []}
        )
    )
    if case != "missing":
        file = tmp_path / "1D/000001.parquet"
        file.parent.mkdir()
        pd.DataFrame([BAR], index=pd.to_datetime([day])).to_parquet(file)
        if case == "intraday":
            stamp = datetime.fromisoformat(day + "T14:00:00+09:00").timestamp()
            os.utime(file, (stamp, stamp))
    with pytest.raises((ValueError, FileNotFoundError)):
        run(day, tmp_path, tmp_path)
    assert path.read_bytes() == original


def test_손상_DB에_뮤즈_추천_파일이_없어도_정산한다(tmp_path, monkeypatch, caplog):
    """선택 입력이라 조회 실패도 추천 없음으로 두고, 마감 배치의 정산을 끝낸다."""
    monkeypatch.delenv("MUSE_DATA_DIR", raising=False)
    store = Store(tmp_path)
    before = initial_state(PREV)
    advance(before, PREV, {}, [], [], None)  # 직전 거래일까지 정산한 계좌
    store.write("paper_trading", before, indent=None)
    (tmp_path / "signals.json").write_text(
        json.dumps({"target_date": DAY, "signals": [signal()]})
    )
    write_screen(tmp_path, DAY)
    store.db_path.write_bytes(b"broken")
    assert not (tmp_path / "muse_results.json").exists()

    with caplog.at_level(logging.ERROR):
        assert run(DAY, tmp_path, tmp_path)
    assert "muse_results 조회 실패" in caplog.text
    state = json.loads((tmp_path / "paper_trading.json").read_bytes())
    assert [o["ticker"] for o in state["accounts"][ONE]["pending_orders"]] == ["000001"]
    assert not state["accounts"][MUSE]["pending_orders"]
