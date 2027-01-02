"""core/llm_state: 저장된 파일만으로 원시 상태를 만들고 없는 항목은 missing 에 남긴다."""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import requests

from core.judge_data.collect import RawCache
from core.judge_data.convert import KST
from core.llm_delta import HASH_BARS, change_reasons, comparable_state, input_hash, price_moved
from core.llm_state import ForbiddenFieldError, build_state, ensure_raw_state, find_forbidden_fields, latest_quotes
from core.store import Store
from scripts import build_judge
from tests.fixtures_judge_data import FakeNaver, ranking_row

CODE = "000010"
NOW = datetime(2026, 12, 28, 16, 45, tzinfo=KST)  # 월요일. 직전 거래일은 24일 목요일 (25일 휴장)
SAVED = "2026-12-28T16:20:00+09:00"
ALWAYS_MISSING = {
    "market.indices.KOSDAQ", "market.indices.KOSPI.open_high_low_volume", "market.flow",
    "market.macro.us10y", "stock.candles_intraday",
    "stock.sector", "stock.turnover_ratio", "stock.ex_dividend_date",
    # 장중 현재값은 기본 fixture 에 없다. 있을 때는 test_live_values_come_from_market_snapshot 이 확인한다
    "market.live_indices.KOSPI", "market.live_indices.KOSDAQ", "stock.live_quote",
}


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def blocked(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("외부 호출 금지")

    monkeypatch.setattr(requests.sessions.Session, "request", blocked)


def _write(path: Path, payload: Any) -> None:
    if path.name in ("market_snapshot.json", "judge_screen.json"):
        Store(path.parent).write(path.stem, payload)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def _snapshot() -> dict[str, Any]:
    return {
        "generated_at": SAVED,
        "source": {"collected_at": "2026-12-28T16:30:00+09:00"},
        "market_indices": {
            "usd_krw": {"value": 1450.5, "change_pct": 0.2}, "vix": {"value": 15.2, "change_pct": -1.0},
        },
        "v_kospi": {"value": 22.1, "change_pct": 0.5, "asof": "2026-12-28", "percentile_90d": 40.0},
        "market_breadth": {"1d": {"up_ratio": 0.6, "above_ma20_ratio": 0.55, "avg_atr_pct": 3.1}},
        "fear_greed": {"score": 40},
        "tickers": {CODE: {"fundamentals": {"high_52w": 12000, "low_52w": 7000}, "rsi_by_tf": {"1D": 55}}},
    }


def _screen() -> dict[str, Any]:
    return {
        "generated_at": SAVED,
        "failed": [],
        "stocks": [{
            "code": CODE, "name": "가나", "market": "KOSPI", "price": 10000, "pct_change": 1.2,
            "volume_rank": 12, "market_cap_rank": 34, "score": 88, "verdict": "매수",
            "plan": {"entry": 10000, "stop": 9500, "target": 11000, "rr": 2.0},
            "supports": [{"price": 9700, "strength": 12}], "resistances": [{"price": 10900, "strength": 8}],
            "breakout_line": None,
        }],
    }


def _raw() -> dict[str, Any]:
    items = {
        "trend": [
            {
                "bizdate": f"202612{day}", "foreignerPureBuyQuant": "+1,000", "organPureBuyQuant": "-500",
                "individualPureBuyQuant": "-500", "foreignerHoldRatio": "51.20%",
            }
            for day in (28, 24, 23, 22, 21, 18)
        ],
        "news": [{"items": [
            {"title": "공급계약 체결", "body": "본문 원문", "officeName": "가나일보", "datetime": "202612281530"},
            {"title": "스냅샷 뒤 기사", "datetime": "202612281700"},
        ]}],
        "disclosure": [{"title": "자기주식취득결정", "datetime": "2026-12-24 16:00:00"}],
        "integration": {"totalInfos": [
            {"code": "accumulatedTradingValue", "value": "12,345백만"},
            {"code": "per", "value": "12.3"}, {"code": "pbr", "value": "1.1"},
            {"code": "eps", "value": "800"}, {"code": "dividendYieldRatio", "value": "2.5"},
        ]},
        "finance_annual": {"financeInfo": {
            "trTitleList": [{"key": "2025.12", "isConsensus": "N"}],
            "rowList": [
                {"title": title, "columns": {"2025.12": {"value": value}}}
                for title, value in (
                    ("ROE", "10.5"), ("부채비율", "45"), ("당좌비율", "130"),
                    ("영업이익률", "9.5"), ("유보율", "350"),
                )
            ],
        }},
    }
    return {item: {"fetched_at": SAVED, "data": data} for item, data in items.items()}


@pytest.fixture
def store(tmp_path: Path) -> Path:
    """모든 입력이 있는 저장소. data/ 와 .cache/ 를 담는다."""
    _write(tmp_path / "data/market_snapshot.json", _snapshot())
    _write(tmp_path / "data/judge_screen.json", _screen())
    _write(tmp_path / f"data/judge_cache/{CODE}.json", _raw())
    _write(tmp_path / "data/judge_cache/KOSPI.json", {
        f"202612{day}": 4000.0 + day for day in (17, 18, 21, 22, 23, 24, 28)
    })
    _save_bars(tmp_path, "2026-12-28", NOW - timedelta(minutes=30))
    return tmp_path


def _save_bars(store: Path, last: str, saved_at: datetime, count: int = 80) -> None:
    index = pd.bdate_range(end=last, periods=count)
    frame = pd.DataFrame(
        {"open": 9900.0, "high": 10100.0, "low": 9800.0, "close": 10000.0, "volume": 1234.0}, index=index,
    )
    path = store / f".cache/1D/{CODE}.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(path)
    os.utime(path, (saved_at.timestamp(), saved_at.timestamp()))


def _build(store: Path, now: datetime = NOW) -> dict[str, Any]:
    return build_state(CODE, now, data_dir=store / "data", cache_root=store / ".cache")


def _missing(state: dict[str, Any]) -> dict[str, str]:
    assert all(entry["reason"] for entry in state["missing"])
    return {entry["field"]: entry["reason"] for entry in state["missing"]}


def test_full_store_builds_every_available_item(store: Path) -> None:
    state = _build(store)
    assert set(_missing(state)) == ALWAYS_MISSING
    assert state["generated_at"] == "2026-12-28T16:45:00+09:00"
    assert state["market"] == {
        "indices": {"KOSPI": [
            {"date": f"2026-12-{day}", "close": 4000 + day} for day in (21, 22, 23, 24, 28)
        ]},
        "macro": {
            "usd_krw": {"value": 1450.5, "change_pct": 0.2, "as_of": "2026-12-28T16:30:00+09:00"},
            "vix": {"value": 15.2, "change_pct": -1, "as_of": "2026-12-28T16:30:00+09:00"},
            "vkospi": {"value": 22.1, "change_pct": 0.5, "as_of": "2026-12-28"},
        },
        "breadth": {"up_ratio": 0.6, "above_ma20_ratio": 0.55, "as_of": SAVED},
    }
    stock = state["stock"]
    assert (stock["code"], stock["name"], stock["market"]) == (CODE, "가나", "KOSPI")
    assert stock["quote"] == {"price": 10000, "change_pct": 1.2, "as_of": SAVED}
    assert stock["levels"] == {
        "supports": [9700], "resistances": [10900], "breakout_line": None, "as_of": SAVED,
    }
    assert stock["range_52w"] == {"high": 12000, "low": 7000, "as_of": SAVED}
    assert stock["ranks"] == {"volume_rank": 12, "market_cap_rank": 34, "as_of": SAVED}
    assert stock["trading_value"] == {"text": "12,345백만", "as_of": SAVED}
    assert (stock["flow"]["unit"], len(stock["flow"]["rows"])) == ("주", 5)
    assert stock["flow"]["rows"][0] == {
        "date": "2026-12-28", "foreign": 1000, "institution": -500, "individual": -500, "foreign_ratio_pct": 51.2,
    }
    assert len(stock["candles"]["bars"]) == 60
    assert stock["candles"]["bars"][-1] == {
        "date": "2026-12-28", "open": 9900, "high": 10100, "low": 9800, "close": 10000, "volume": 1234,
        "confirmed": True,
    }
    json.dumps(state, allow_nan=False)


def test_documents_keep_original_text_and_drop_later_ones(store: Path) -> None:
    stock = _build(store)["stock"]
    assert stock["news"] == [{
        "title": "공급계약 체결", "body": "본문 원문", "source": "가나일보",
        "published_at": "2026-12-28T15:30:00+09:00",
    }]
    assert stock["disclosures"] == [
        {"title": "자기주식취득결정", "published_at": "2026-12-24T16:00:00+09:00"},
    ]


def test_documents_without_time_are_reported(store: Path) -> None:
    raw = _raw()
    raw["news"]["data"] = [{"items": [{"title": "시각 없는 기사"}]}]
    _write(store / f"data/judge_cache/{CODE}.json", raw)
    state = _build(store)
    assert state["stock"]["news"] == []
    assert "1건" in _missing(state)["stock.news"]


def test_empty_store_reports_everything_and_writes_nothing(tmp_path: Path) -> None:
    state = _build(tmp_path)
    assert set(_missing(state)) == (ALWAYS_MISSING - {"market.indices.KOSPI.open_high_low_volume"}) | {
        "market.indices.KOSPI", "market.macro.usd_krw", "market.macro.vix", "market.macro.vkospi",
        "market.breadth", "stock.quote", "stock.levels", "stock.ranks", "stock.range_52w", "stock.candles",
        "stock.fundamentals", "stock.flow", "stock.trading_value", "stock.news", "stock.disclosures",
    }
    assert state["stock"] == {"code": CODE}
    assert state["market"] == {"indices": {}, "macro": {}}
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("body", ["{", "[]", "null"])
def test_damaged_files_become_missing(store: Path, body: str) -> None:
    for name in ("market_snapshot.json", "judge_screen.json", f"judge_cache/{CODE}.json", "judge_cache/KOSPI.json"):
        (store / "data" / name).write_text(body, encoding="utf-8")
    with sqlite3.connect(Store(store / "data").db_path) as conn:
        conn.execute("UPDATE documents SET payload_json = ?", (body,))
    (store / f".cache/1D/{CODE}.parquet").write_bytes(b"broken")
    state = _build(store)
    assert state["stock"] == {"code": CODE}
    assert state["market"] == {"indices": {}, "macro": {}}


def test_stock_outside_universe_keeps_other_items(store: Path) -> None:
    _write(store / "data/judge_screen.json", {**_screen(), "stocks": [{"code": "000020"}]})
    state = _build(store)
    assert {"stock.quote", "stock.levels", "stock.ranks"} <= set(_missing(state))
    assert "candles" in state["stock"] and "quote" not in state["stock"]


def test_previous_session_data_is_used_but_older_is_missing(store: Path) -> None:
    """28일 자료를 다음 거래일(29일) 장 전에는 쓰고, 그다음 거래일(30일)에는 쓰지 않는다."""
    next_day = _build(store, datetime(2026, 12, 29, 8, 45, tzinfo=KST))
    assert set(_missing(next_day)) == ALWAYS_MISSING
    late = _build(store, datetime(2026, 12, 30, 8, 45, tzinfo=KST))
    assert late["stock"] == {"code": CODE}
    assert late["market"] == {"indices": {}, "macro": {}}


def test_data_saved_after_the_snapshot_time_is_not_used(store: Path) -> None:
    state = _build(store, datetime(2026, 12, 28, 11, 0, tzinfo=KST))
    assert {"stock.quote", "stock.flow", "market.breadth", "market.macro.vix"} <= set(_missing(state))


def test_intraday_bar_is_marked_unconfirmed(store: Path) -> None:
    at = datetime(2026, 12, 28, 14, 5, tzinfo=KST)
    _save_bars(store, "2026-12-28", at)
    for now in (at, NOW):  # 장 마감 뒤에 읽어도 장중에 저장한 봉은 확정이 아니다
        bars = _build(store, now)["stock"]["candles"]["bars"]
        assert [bar["confirmed"] for bar in bars[-2:]] == [True, False]


@pytest.mark.parametrize(("now", "session", "previous", "following"), [
    (datetime(2026, 12, 28, 8, 59, tzinfo=KST), "pre_open", "2026-12-24", "2026-12-29"),
    (datetime(2026, 12, 28, 9, 0, tzinfo=KST), "regular", "2026-12-24", "2026-12-29"),
    (datetime(2026, 12, 28, 15, 30, tzinfo=KST), "after_close", "2026-12-24", "2026-12-29"),
    (datetime(2026, 12, 25, 10, 0, tzinfo=KST), "holiday", "2026-12-24", "2026-12-28"),
])
def test_calendar(store: Path, now: datetime, session: str, previous: str, following: str) -> None:
    calendar = _build(store, now)["calendar"]
    assert (calendar["session"], calendar["is_trading_day"]) == (session, session != "holiday")
    assert (calendar["previous_trading_day"], calendar["next_trading_day"]) == (previous, following)


@pytest.mark.parametrize("key", [
    "atr", "atr14", "avg_atr_pct", "ATR", "stop", "stop_pct", "stopLoss", "손절폭", "rr", "risk_reward", "손익비",
    "target", "entry", "score", "strategy_score", "sentiment", "fear_greed", "감성", "holding", "position",
    "avg_price", "평단", "win_prob", "verdict", "rsi",
])
def test_forbidden_fields_are_found_at_any_depth(store: Path, key: str) -> None:
    state = _build(store)
    assert find_forbidden_fields(state) == []
    state[key] = 1
    state["market"]["macro"]["vix"][key] = 1
    state["stock"]["candles"]["bars"][0][key] = {"value": 1}
    assert set(find_forbidden_fields(state)) == {
        key, f"market.macro.vix.{key}", f"stock.candles.bars[0].{key}",
    }
    with pytest.raises(ForbiddenFieldError):
        ensure_raw_state(state)


def test_invalid_arguments_are_rejected(store: Path) -> None:
    with pytest.raises(ValueError):
        build_state("../etc", NOW, data_dir=store / "data", cache_root=store / ".cache")
    with pytest.raises(ValueError):
        _build(store, NOW.replace(tzinfo=None))
    with pytest.raises(ValueError):
        build_state(CODE, NOW, timeframe="5m", data_dir=store / "data", cache_root=store / ".cache")


# ---- 장중 현재값, 10분봉, 미래 봉 제외 ----

MIDDAY = datetime(2026, 12, 28, 11, 5, tzinfo=KST)


def _reasons(state: dict[str, Any], field: str) -> list[str]:
    return [entry["reason"] for entry in state["missing"] if entry["field"] == field]


def _intraday(store: Path, now: datetime) -> dict[str, Any]:
    return build_state(CODE, now, timeframe="10m", data_dir=store / "data", cache_root=store / ".cache")


def _save_minutes(store: Path, saved_at: datetime, days: tuple[int, ...] = (24, 28), first: str = "09:00") -> None:
    """saved_at 까지의 1분봉. 1분마다 10주씩 거래되고 거래량은 그날의 누적값이다."""
    frames = []
    for day in days:
        index = pd.date_range(f"2026-12-{day} {first}", f"2026-12-{day} 15:30", freq="min")
        index = index[index <= pd.Timestamp(saved_at.replace(tzinfo=None))]
        close = pd.Series(range(1000, 1000 + len(index)), index=index, dtype=float)
        volume = pd.Series(range(10, 10 * len(index) + 1, 10), index=index, dtype=float)
        frames.append(pd.DataFrame(
            {"open": close, "high": close + 5, "low": close - 5, "close": close, "volume": volume},
        ))
    path = store / f".cache/1m/{CODE}.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.concat(frames).to_parquet(path)
    os.utime(path, (saved_at.timestamp(), saved_at.timestamp()))


def test_live_values_come_from_market_snapshot(store: Path) -> None:
    """P1-10: 갱신한 종목은 quoted_at, 나머지는 전체 수집 시각이 기준 시각이다."""
    snapshot = _snapshot()
    snapshot["generated_at"] = "2026-12-28T10:31:00+09:00"
    snapshot["source"]["collected_at"] = "2026-12-28T11:04:00+09:00"
    snapshot["market_indices"] |= {
        "kospi": {"value": 4012.34, "change_pct": 0.8}, "kosdaq": {"value": 912.5, "change_pct": -0.3},
    }
    ticker = snapshot["tickers"][CODE]
    ticker |= {"current_price": 10150, "change_pct": 2.1}
    _write(store / "data/market_snapshot.json", snapshot)
    state = _build(store, MIDDAY)
    assert state["market"]["live_indices"] == {
        "KOSPI": {"value": 4012.34, "change_pct": 0.8, "as_of": "2026-12-28T11:04:00+09:00"},
        "KOSDAQ": {"value": 912.5, "change_pct": -0.3, "as_of": "2026-12-28T11:04:00+09:00"},
    }
    quote = {"price": 10150, "change_pct": 2.1, "as_of": "2026-12-28T10:31:00+09:00"}
    assert state["stock"]["live_quote"] == quote

    ticker["quoted_at"] = "2026-12-28T11:04:00+09:00"
    _write(store / "data/market_snapshot.json", snapshot)
    assert _build(store, MIDDAY)["stock"]["live_quote"] == {**quote, "as_of": "2026-12-28T11:04:00+09:00"}
    assert "live_quote" not in _build(store, MIDDAY - timedelta(minutes=5))["stock"], "기준 시각 뒤의 가격"


def test_values_not_collected_are_reported(store: Path) -> None:
    """P1-10"""
    missing = _missing(_build(store))
    assert {
        "stock.sector", "stock.turnover_ratio", "stock.ex_dividend_date",
        "market.live_indices.KOSPI", "market.live_indices.KOSDAQ", "stock.live_quote",
    } <= set(missing)


def test_unavailable_items_add_no_keys(store: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    """P1-10: 새 항목도 값이 없으면 빈 키를 만들지 않고, 기존 항목의 값은 그대로다."""
    empty_dir = tmp_path_factory.mktemp("empty")
    too_old = datetime(2026, 12, 30, 8, 45, tzinfo=KST)
    for state in (_build(empty_dir), _build(store, too_old)):
        assert state["stock"] == {"code": CODE}
        assert state["market"] == {"indices": {}, "macro": {}}
    assert list(empty_dir.iterdir()) == []

    for now in (NOW, datetime(2026, 12, 29, 8, 45, tzinfo=KST)):
        state = _build(store, now)
        assert set(state["market"]) == {"indices", "macro", "breadth"}
        assert [bar["close"] for bar in state["market"]["indices"]["KOSPI"]] == [4021, 4022, 4023, 4024, 4028]
        assert set(state["stock"]) == {
            "code", "name", "market", "quote", "levels", "ranks", "range_52w", "candles", "flow", "trading_value",
            "news", "disclosures", "fundamentals",
        }
        assert state["stock"]["quote"] == {"price": 10000, "change_pct": 1.2, "as_of": SAVED}
        assert state["stock"]["candles"]["bars"][-1] == {
            "date": "2026-12-28", "open": 9900, "high": 10100, "low": 9800, "close": 10000, "volume": 1234,
            "confirmed": True,
        }


def test_live_collector_stamps_only_updated_tickers(store: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """P1-10: 갱신하지 않은 종목의 옛 가격이 새 가격으로 보이지 않게 한다."""
    from scripts import collect_live

    snapshot = _snapshot()
    snapshot["tickers"]["000020"] = {"current_price": 5000}
    path = store / "data/market_snapshot.json"
    _write(path, snapshot)
    monkeypatch.setattr(collect_live, "DATA_DIR", store / "data")
    monkeypatch.setattr(collect_live, "SNAPSHOT_PATH", path)
    monkeypatch.setattr(collect_live, "_load_signal_tickers", lambda: [CODE])
    monkeypatch.setattr(collect_live, "_fetch_market_indices", lambda today: {})
    monkeypatch.setattr(
        collect_live, "_fetch_current_prices", lambda tickers: {CODE: {"current_price": 10150, "change_pct": 2.1}},
    )
    collect_live.main()
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["tickers"][CODE]["quoted_at"] == saved["source"]["collected_at"]
    assert "quoted_at" not in saved["tickers"]["000020"]


def test_ten_minute_candles(store: Path) -> None:
    """P1-11"""
    saved_at = MIDDAY - timedelta(minutes=1)
    _save_minutes(store, saved_at, days=(22, 23, 24, 28))
    state = _intraday(store, MIDDAY)
    candles = state["stock"]["candles"]
    assert (state["timeframe"], candles["timeframe"], len(candles["bars"])) == ("10m", "10m", 60)
    assert (candles["as_of"], candles["collected_at"]) == ("2026-12-28T11:04:00+09:00", "2026-12-28T11:04:00+09:00")
    by_start = {bar["start"]: bar for bar in candles["bars"]}
    # 09:00~09:09 의 종가는 1000~1009, 거래량은 10주씩 10번이다
    assert by_start["2026-12-28T09:00:00+09:00"] == {
        "start": "2026-12-28T09:00:00+09:00", "open": 1000, "high": 1014, "low": 995, "close": 1009, "volume": 100,
        "confirmed": True,
    }
    assert by_start["2026-12-28T10:50:00+09:00"]["volume"] == 100, "누적값이 아니라 그 봉의 거래량"
    last = candles["bars"][-1]
    assert (last["start"], last["volume"], last["confirmed"]) == ("2026-12-28T11:00:00+09:00", 50, False)
    assert [bar["confirmed"] for bar in candles["bars"][:-1]] == [True] * 59
    assert not _reasons(state, "stock.candles") and not _reasons(state, "stock.candles_intraday")
    json.dumps(state, allow_nan=False)


def test_ten_minute_candles_report_shortage(store: Path) -> None:
    """P1-11"""
    assert _reasons(_intraday(store, MIDDAY), "stock.candles") == ["1분봉 캐시 없음"]
    _save_minutes(store, MIDDAY, days=(28,), first="10:03")
    state = _intraday(store, MIDDAY)
    bars = state["stock"]["candles"]["bars"]
    assert len(bars) == 7
    assert [bar["volume"] for bar in bars[:2]] == [None, 100], "장 초반이 없는 날의 첫 봉은 거래량을 알 수 없다"
    assert _reasons(state, "stock.candles") == ["10분봉 60개 중 7개만 있음"]


def test_daily_shortage_is_reported(store: Path) -> None:
    """P1-11"""
    _save_bars(store, "2026-12-28", NOW, count=20)
    assert _reasons(_build(store), "stock.candles") == ["일봉 60개 중 20개만 있음"]


def test_daily_bar_saved_after_snapshot_time_is_excluded(store: Path) -> None:
    """P1-12: 16:15 에 저장한 28일 봉에는 11:05 에 알 수 없던 종가가 들어 있다."""
    state = _build(store, MIDDAY)
    assert state["stock"]["candles"]["bars"][-1]["date"] == "2026-12-25", "fixture 의 영업일 봉"
    assert _reasons(state, "stock.candles") == ["기준 시각에 알 수 없던 봉 1개 제외"]
    assert [bar["date"] for bar in state["market"]["indices"]["KOSPI"]][-1] == "2026-12-24"
    assert _reasons(state, "market.indices.KOSPI") == ["기준 시각에 알 수 없던 봉 1개 제외"]


def test_minutes_after_snapshot_time_are_excluded(store: Path) -> None:
    """P1-12: 장 마감 뒤에 저장한 분봉으로 11:05 상태를 만들면 11:04 분봉까지만 쓴다."""
    _save_minutes(store, NOW, days=(22, 23, 24, 28))
    state = _intraday(store, MIDDAY)
    last = state["stock"]["candles"]["bars"][-1]
    assert (last["start"], last["close"], last["volume"], last["confirmed"]) == (
        "2026-12-28T11:00:00+09:00", 1124, 50, False,
    )
    assert _reasons(state, "stock.candles") == ["기준 시각에 알 수 없던 봉 266개 제외"]


# ---- recheck 회귀: 지수 5봉, 지수별 시각, 분봉 누락 ----


class _IndexNaver(FakeNaver):
    """시장마다 다른 지수 일봉을 준다. 값이 None 이면 조회 실패."""

    def __init__(self, **index: Any) -> None:
        super().__init__([ranking_row(CODE, "가나")])
        self.index = index

    def fetch_json(self, url: str) -> Any:
        if "/domestic/index/" in url:
            return self.index["KOSDAQ" if "/KOSDAQ/" in url else "KOSPI"]
        return super().fetch_json(url)


def _index_rows(base: int, days: tuple[int, ...] = (17, 18, 21, 22, 23, 24, 28)) -> list[dict[str, Any]]:
    return [{
        "localDate": f"202612{day}", "openPrice": base + day - 5, "highPrice": base + day + 10,
        "lowPrice": base + day - 10, "closePrice": base + day, "accumulatedTradingVolume": 1000 + day,
    } for day in days]


def _collect_index(store: Path, now: datetime, **index: Any) -> None:
    build_judge.build_payload(_IndexNaver(**index), RawCache(store / "data/judge_cache"), store / ".cache", now)


def test_index_bars_include_the_running_bar_for_both_markets(store: Path) -> None:
    """P1-10: 배치가 저장한 자료에서 두 시장의 최근 5봉을 만든다."""
    _collect_index(store, MIDDAY, KOSPI=_index_rows(4000), KOSDAQ=_index_rows(900))
    state = _build(store, MIDDAY + timedelta(minutes=20))
    for market, base in (("KOSPI", 4000), ("KOSDAQ", 900)):
        bars = state["market"]["indices"][market]
        assert [bar["date"][-2:] for bar in bars] == ["21", "22", "23", "24", "28"]
        assert bars[-1] == {
            "date": "2026-12-28", "open": base + 23, "high": base + 38, "low": base + 18, "close": base + 28,
            "volume": 1028, "as_of": "2026-12-28T11:05:00+09:00", "confirmed": False,
        }
        assert bars[-2]["confirmed"] is True
        assert not [field for field in _missing(state) if field.startswith(f"market.indices.{market}")]

    _collect_index(store, NOW, KOSPI=_index_rows(4000), KOSDAQ=_index_rows(900))
    assert _build(store)["market"]["indices"]["KOSDAQ"][-1]["confirmed"] is True


def test_index_bars_after_the_snapshot_time_are_excluded(store: Path) -> None:
    _collect_index(store, NOW, KOSPI=_index_rows(4000), KOSDAQ=_index_rows(900))
    state = _build(store, MIDDAY)
    assert [bar["date"][-2:] for bar in state["market"]["indices"]["KOSDAQ"]] == ["18", "21", "22", "23", "24"]
    assert _reasons(state, "market.indices.KOSDAQ") == ["기준 시각에 알 수 없던 봉 1개 제외"]
    assert len(_reasons(state, "market.indices.KOSDAQ.current_bar")) == 1


def test_missing_index_bars_are_explained(store: Path) -> None:
    """P1-10: 확보하지 못한 봉은 지어내지 않고 사유를 남긴다."""
    _collect_index(store, MIDDAY, KOSPI=_index_rows(4000, (23, 24)), KOSDAQ=None)
    state = _build(store, MIDDAY)
    assert [bar["date"][-2:] for bar in state["market"]["indices"]["KOSPI"]] == ["23", "24"]
    assert _reasons(state, "market.indices.KOSPI") == ["지수 일봉 5개 중 2개만 있음"]
    assert "2026-12-24" in _missing(state)["market.indices.KOSPI.current_bar"]
    assert "KOSDAQ" not in state["market"]["indices"]
    assert _reasons(state, "market.indices.KOSDAQ") == ["KOSDAQ 지수 일봉이 저장되지 않음"]


def test_failed_index_keeps_its_previous_bars_and_time(store: Path) -> None:
    _collect_index(store, MIDDAY - timedelta(minutes=30), KOSPI=_index_rows(4000), KOSDAQ=_index_rows(900))
    _collect_index(store, MIDDAY, KOSPI=_index_rows(4001), KOSDAQ=None)
    indices = _build(store, MIDDAY)["market"]["indices"]
    assert (indices["KOSPI"][-1]["close"], indices["KOSPI"][-1]["as_of"]) == (4029, "2026-12-28T11:05:00+09:00")
    assert (indices["KOSDAQ"][-1]["close"], indices["KOSDAQ"][-1]["as_of"]) == (928, "2026-12-28T10:35:00+09:00")


def _run_live(store: Path, monkeypatch: pytest.MonkeyPatch, now: datetime, indices: dict[str, Any]) -> None:
    from scripts import collect_live

    class Clock(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> datetime:
            return now

    monkeypatch.setattr(collect_live, "datetime", Clock)
    monkeypatch.setattr(collect_live, "DATA_DIR", store / "data")
    monkeypatch.setattr(collect_live, "SNAPSHOT_PATH", store / "data/market_snapshot.json")
    monkeypatch.setattr(collect_live, "_load_signal_tickers", list)
    monkeypatch.setattr(collect_live, "_fetch_market_indices", lambda today: indices)
    monkeypatch.setattr(collect_live, "_fetch_current_prices", lambda tickers: {})
    monkeypatch.setattr("core.fear_greed_peers.refresh_peers", lambda *args: False)
    collect_live.main()


def test_each_index_keeps_its_own_time(store: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """신규 P1-4: 받지 못한 지수의 옛 값에 새 시각이 붙지 않는다."""
    snapshot = _snapshot()
    snapshot["generated_at"] = snapshot["source"]["collected_at"] = "2026-12-28T10:31:00+09:00"
    snapshot["market_indices"]["kosdaq"] = {"value": 910.0, "change_pct": -0.5}
    _write(store / "data/market_snapshot.json", snapshot)

    first, second = MIDDAY - timedelta(minutes=4), MIDDAY - timedelta(minutes=2)
    kospi = {"value": 4010.0, "change_pct": 0.7}
    _run_live(store, monkeypatch, first, {"kospi": kospi, "vix": {"value": 15.0, "change_pct": 0.0}})
    _run_live(store, monkeypatch, second, {"kospi": {**kospi, "value": 4012.0}})
    market = _build(store, MIDDAY)["market"]
    assert market["live_indices"]["KOSPI"] == {"value": 4012, "change_pct": 0.7, "as_of": second.isoformat()}
    assert market["live_indices"]["KOSDAQ"]["as_of"] == "2026-12-28T10:31:00+09:00"
    assert market["macro"]["vix"]["as_of"] == first.isoformat()


def test_index_without_a_known_time_is_missing(store: Path) -> None:
    snapshot = _snapshot()
    snapshot["market_indices"]["kospi"] = {"value": 4000.0, "change_pct": 0.1, "quoted_at": None}
    _write(store / "data/market_snapshot.json", snapshot)
    state = _build(store)
    assert "live_indices" not in state["market"]
    assert _reasons(state, "market.live_indices.KOSPI") == ["기준 시각을 확인할 수 없음"]


def test_full_collection_stamps_each_index(monkeypatch: pytest.MonkeyPatch) -> None:
    """신규 P1-4: 전체 수집도 스냅샷 저장 시각이 아니라 지수를 받은 시각을 남긴다."""
    from output.snapshot_builder import build_market_snapshot
    from scripts import collect

    class Source:
        def get_market_index(self, market: str, day: str) -> dict[str, float] | None:
            return {"value": 4000.0, "change_pct": 0.1} if market == "KOSPI" else None

        def get_macro_indices(self) -> dict[str, dict[str, float]]:
            return {"usd_krw": {"value": 1450.0, "change_pct": 0.2}}

    monkeypatch.setattr(collect, "create_sources_for_kinds", lambda kinds: dict.fromkeys(kinds, Source()))
    monkeypatch.setattr(collect, "_fetch_vix", lambda: None)
    before = datetime.now(KST)
    indices = collect._fetch_market_indices("20261228")
    after = datetime.now(KST)
    saved = build_market_snapshot({"tickers": {}}, {}, indices).model_dump()["market_indices"]
    assert set(saved) == {"kospi", "usd_krw"}
    for index in saved.values():
        assert before <= datetime.fromisoformat(index["quoted_at"]) <= after


def _minutes(first: str, last: str) -> list[str]:
    return [f"{at:%H:%M}" for at in pd.date_range(f"2026-12-28 {first}", f"2026-12-28 {last}", freq="min")]


def _volumes(store: Path, minutes: list[str]) -> tuple[dict[str, Any], dict[str, Any]]:
    """지정한 분에만 분봉이 있는 날의 (시작 시각별 거래량, 상태). 1분마다 10주가 거래된 누적 거래량이다."""
    index = pd.DatetimeIndex([f"2026-12-28 {minute}" for minute in minutes])
    elapsed = (index - pd.Timestamp("2026-12-28 09:00")) // pd.Timedelta(minutes=1)
    frame = pd.DataFrame(
        {"open": 1000.0, "high": 1000.0, "low": 1000.0, "close": 1000.0, "volume": (elapsed + 1) * 10.0}, index=index,
    )
    path = store / f".cache/1m/{CODE}.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(path)
    os.utime(path, (NOW.timestamp(), NOW.timestamp()))
    state = _intraday(store, NOW)
    return {bar["start"][11:16]: bar["volume"] for bar in state["stock"]["candles"]["bars"]}, state


@pytest.mark.parametrize(("minutes", "expected"), [
    (
        _minutes("09:00", "09:17") + _minutes("09:21", "09:39"),
        {"09:00": 100, "09:10": None, "09:20": None, "09:30": 100},
    ),
    (
        _minutes("09:00", "09:17") + _minutes("09:20", "09:39"),
        {"09:00": 100, "09:10": None, "09:20": None, "09:30": 100},
    ),
    (
        _minutes("09:00", "09:09") + _minutes("09:20", "09:39"),
        {"09:00": 100, "09:20": None, "09:30": 100},
    ),
    (
        _minutes("09:00", "09:13") + _minutes("09:16", "09:29"),
        {"09:00": 100, "09:10": 100, "09:20": 100},
    ),
    (
        _minutes("09:00", "09:09") + _minutes("09:12", "09:19"),
        {"09:00": 100, "09:10": 100},
    ),
], ids=["경계 양쪽", "앞 봉 끝", "봉 전체", "봉 안쪽", "뒤 봉 처음"])
def test_missing_minutes_do_not_leak_into_the_next_bar(
    store: Path, minutes: list[str], expected: dict[str, int | None],
) -> None:
    """신규 P1-5: 두 봉의 거래가 섞이는 누락만 비우고, 한 봉 안의 누락은 그 봉의 거래로 둔다."""
    volumes, state = _volumes(store, minutes)
    assert volumes == expected
    unknown = list(expected.values()).count(None)
    assert _reasons(state, "stock.candles.volume") == (
        [f"분봉이 비어 거래량을 나눌 수 없는 10분봉 {unknown}개"] if unknown else []
    )


# ---- 재판정 사유 (core/llm_delta) ----


def test_replaced_files_are_read_again(store: Path) -> None:
    """상태를 여러 번 만들 때 파일을 다시 파싱하지 않지만, 배치가 교체한 내용은 바로 쓴다."""
    assert _build(store)["stock"]["quote"]["price"] == 10000
    screen, snapshot = _screen(), _snapshot()
    screen["stocks"][0]["price"] = 10500
    snapshot["market_breadth"]["1d"]["up_ratio"] = 0.7
    _write(store / "data/judge_screen.json", screen)
    _write(store / "data/market_snapshot.json", snapshot)
    state = _build(store)
    assert (state["stock"]["quote"]["price"], state["market"]["breadth"]["up_ratio"]) == (10500, 0.7)
    for name in ("judge_screen", "market_snapshot"):
        (store / f"data/{name}.json").unlink()
    assert _build(store) == state
    Store(store / "data").db_path.unlink()
    state = _build(store)
    assert "quote" not in state["stock"] and "breadth" not in state["market"]


def test_다른_호환_파일이_남아도_DB_값만_읽는다(store: Path) -> None:
    """원시 상태는 DB 만 읽는다. 배치가 아닌 곳에서 바뀐 호환 파일을 다시 읽으면 안 된다."""
    screen, snapshot = _screen(), _snapshot()
    screen["stocks"][0]["price"] = 10500
    snapshot["market_breadth"]["1d"]["up_ratio"] = 0.7
    for name, payload in (("judge_screen", screen), ("market_snapshot", snapshot)):
        (store / f"data/{name}.json").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8",
        )
    state = _build(store)
    assert (state["stock"]["quote"]["price"], state["market"]["breadth"]["up_ratio"]) == (10000, 0.6)


def test_input_hash_ignores_time_market_and_quotes(store: Path) -> None:
    before = input_hash(_build(store))
    screen, snapshot = _screen(), _snapshot()
    screen["generated_at"] = snapshot["generated_at"] = "2026-12-28T16:50:00+09:00"
    screen["stocks"][0].update(price=10300, pct_change=4.2, volume_rank=99)
    snapshot["market_breadth"]["1d"]["up_ratio"] = 0.1
    snapshot["market_indices"]["vix"]["value"] = 40.0
    _write(store / "data/judge_screen.json", screen)
    _write(store / "data/market_snapshot.json", snapshot)
    raw = _raw()
    for item in raw.values():
        item["fetched_at"] = "2026-12-28T16:50:00+09:00"
    raw["integration"]["data"]["totalInfos"][0]["value"] = "99,999백만"
    _write(store / f"data/judge_cache/{CODE}.json", raw)
    assert input_hash(_build(store, NOW + timedelta(minutes=15))) == before


@pytest.mark.parametrize("section", ["candles", "flow", "levels", "range_52w"])
def test_input_hash_follows_stock_inputs(store: Path, section: str) -> None:
    before = input_hash(_build(store))
    screen, snapshot, raw = _screen(), _snapshot(), _raw()
    if section == "candles":
        _save_bars(store, "2026-12-28", NOW - timedelta(minutes=30), count=50)
    elif section == "flow":
        raw["trend"]["data"][0]["foreignerPureBuyQuant"] = "+9,000"
        _write(store / f"data/judge_cache/{CODE}.json", raw)
    elif section == "levels":
        screen["stocks"][0]["supports"][0]["price"] = 9500
        _write(store / "data/judge_screen.json", screen)
    else:
        snapshot["tickers"][CODE]["fundamentals"]["high_52w"] = 13000
        _write(store / "data/market_snapshot.json", snapshot)
    assert input_hash(_build(store)) != before


def test_unconfirmed_bar_is_not_hashed(store: Path) -> None:
    state = _build(store)
    last = state["stock"]["candles"]["bars"][-1]
    confirmed = input_hash(state)
    last["confirmed"] = False
    intraday = input_hash(state)
    last["close"] += 100
    assert input_hash(state) == intraday != confirmed


def test_running_bar_alone_does_not_change_the_hash(store: Path) -> None:
    """장중에 오늘 봉이 하나 붙어도 확정 봉 60개는 그대로다."""
    def digest(now: datetime) -> tuple[str, int]:
        state = build_state(CODE, now, data_dir=store / "data", cache_root=store / ".cache", candles=HASH_BARS + 1)
        return input_hash(state), sum(not bar["confirmed"] for bar in state["stock"]["candles"]["bars"])

    now = datetime(2026, 12, 28, 11, 0, tzinfo=KST)
    for item in (screen := _screen(), snapshot := _snapshot()):
        item["generated_at"] = "2026-12-28T08:30:00+09:00"
    _write(store / "data/judge_screen.json", screen)
    _write(store / "data/market_snapshot.json", snapshot)
    _save_bars(store, "2026-12-24", now - timedelta(hours=2), count=80)
    before, running = digest(now)
    assert running == 0
    _save_bars(store, "2026-12-28", now - timedelta(minutes=5), count=82)  # bdate_range 는 휴장한 25일도 넣는다
    path = store / f".cache/1D/{CODE}.parquet"
    pd.read_parquet(path).drop(pd.Timestamp("2026-12-25")).to_parquet(path)
    os.utime(path, ((now - timedelta(minutes=5)).timestamp(),) * 2)
    assert digest(now) == (before, 1)


def _quotes(**quotes: tuple[float, str | None]) -> dict[str, Any]:
    return {"stock": {key: {"price": price, "as_of": as_of} for key, (price, as_of) in quotes.items()}}


@pytest.mark.parametrize(("latest", "moved"), [
    (_quotes(live_quote=(10000, "2026-12-28T10:00:00+09:00"), quote=(10200, "2026-12-28T11:00:00+09:00")), True),
    (_quotes(live_quote=(10200, "2026-12-28T10:00:00+09:00"), quote=(10000, "2026-12-28T11:00:00+09:00")), False),
    (_quotes(live_quote=(10200, "2026-12-28T11:00:00+09:00"), quote=(10000, "2026-12-28T11:00:00+09:00")), True),
    (_quotes(live_quote=(10200, None), quote=(10000, "2026-12-28T11:00:00+09:00")), False),
    (_quotes(live_quote=(10200, "2026-12-28T11:00:00+09:00")), True),
    ({"stock": {}}, False),
], ids=["스크리너가 최신", "live 가 과거", "시각이 같으면 live", "시각 없음", "한 출처만", "가격 없음"])
def test_newest_price_source_is_compared(latest: dict[str, Any], moved: bool) -> None:
    assert price_moved(_judged(), latest) is moved


def test_latest_quotes_reads_both_sources(store: Path) -> None:
    snapshot = _snapshot()
    snapshot["tickers"][CODE].update(current_price=10300, change_pct=3.0, quoted_at="2026-12-28T16:40:00+09:00")
    _write(store / "data/market_snapshot.json", snapshot)
    built = _build(store)["stock"]
    assert latest_quotes(CODE, NOW, data_dir=store / "data") == {
        "stock": {key: built[key] for key in ("live_quote", "quote")},
    }
    assert latest_quotes("999999", NOW, data_dir=store / "data") == {"stock": {}}


def test_comparable_state_gives_the_same_reasons(store: Path) -> None:
    judged = _build(store)
    for state in (_judged(), _judged(9000, ("나",), ("공시",)), _build(store)):
        assert change_reasons(state, "a", comparable_state(judged), "b") == change_reasons(state, "a", judged, "b")
    for broken in ({}, {"stock": None}, {"stock": {"quote": [], "news": 1}}):
        assert change_reasons(_judged(), "a", comparable_state(broken), "a") == change_reasons(
            _judged(), "a", broken, "a",
        )


def _judged(price: float = 10000, news: tuple[str, ...] = ("가",), disclosures: tuple[str, ...] = ()) -> dict[str, Any]:
    def documents(titles: tuple[str, ...]) -> list[dict[str, str]]:
        return [{"title": title, "published_at": SAVED} for title in titles]

    return {"stock": {
        "code": CODE, "quote": {"price": price}, "news": documents(news), "disclosures": documents(disclosures),
    }}


@pytest.mark.parametrize(("state", "digest", "reasons"), [
    (_judged(), "a", []),
    (_judged(), "b", ["input_changed"]),
    (_judged(price=10199), "a", []),
    (_judged(price=10200), "a", ["price_move_2pct"]),
    (_judged(price=9800), "a", ["price_move_2pct"]),
    (_judged(news=("가", "나")), "a", ["new_news"]),
    (_judged(news=()), "a", []),
    (_judged(disclosures=("공시",)), "a", ["new_disclosure"]),
    (_judged(9000, ("나",), ("공시",)), "b", ["input_changed", "price_move_2pct", "new_news", "new_disclosure"]),
], ids=["같음", "해시", "2% 미만", "2% 상승", "2% 하락", "새 기사", "기사 빠짐", "공시", "모두"])
def test_change_reasons(state: dict[str, Any], digest: str, reasons: list[str]) -> None:
    assert change_reasons(state, digest, _judged(), "a") == reasons


@pytest.mark.parametrize("judged", [
    None, {}, {"stock": None}, {"stock": {"quote": {"price": "10000"}}}, {"stock": {"quote": [], "live_quote": 1}},
], ids=str)
def test_unusable_judged_price_is_not_compared(judged: dict[str, Any] | None) -> None:
    """받은 상태는 필드 이름만 검사하므로 값이 엉뚱해도 비교만 건너뛴다."""
    assert change_reasons(_judged(price=99999, news=()), "a", judged, "a") == []


def test_closing_auction_is_not_a_gap(store: Path) -> None:
    """15:20~15:29 는 단일가 접수 시간이라 분봉이 없는 것이 정상이다."""
    volumes, _ = _volumes(store, [*_minutes("15:00", "15:19"), "15:30"])
    assert (volumes["15:10"], volumes["15:30"]) == (100, 110)
    volumes, _ = _volumes(store, [*_minutes("15:00", "15:15"), "15:30"])
    assert (volumes["15:10"], volumes["15:30"]) == (None, None)
