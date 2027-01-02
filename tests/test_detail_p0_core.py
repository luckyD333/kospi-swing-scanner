"""종목 상세 P0 core 계약: 공시 중요도, 시세 시각·등락 근거, 재무 주입, 최종 값 출처."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from core.dates import KST
from core.engine.llm_delta import input_hash
from core.judge_data.convert import disclosure_importance, parse_disclosures
from core.llm_state import SCHEMA_VERSION, ensure_raw_state
from core.store import Store, connect
from core.store.ticker_values import (
    Recommendation,
    TickerValues,
    apply_judgment,
    apply_recommendation,
    expire_early,
    load_values,
    patch_values,
    read_values,
    with_judgment,
)
from output.snapshot_builder import build_market_snapshot


# -- 공시 고중요 규칙 ---------------------------------------------------------
@pytest.mark.parametrize("title", [
    "단기차입금증가결정", "장기차입금증가결정", "차입결정",
    "유상증자결정", "무상증자결정", "전환사채권발행결정", "신주인수권부사채권발행결정", "교환사채권발행결정",
    "채무보증결정", "담보제공결정", "채무인수결정",
    "영업(잠정)실적(공정공시)", "매출액또는손익구조30%이상변경",
    "관리종목지정", "투자주의환기종목지정", "거래정지", "상장폐지",
    "횡령·배임혐의발생", "감자결정", "중대재해발생", "소송등의제기",
    "자기주식취득결정", "자기주식처분결정", "주식소각결정",
    "[기재정정]유상증자결정", "유상증자결정철회", "주요사항보고서(채무보증결정)",
])
def test_high_importance_disclosures(title: str) -> None:
    assert disclosure_importance(title)


@pytest.mark.parametrize("title", ["공급계약체결", "기업설명회개최", "정기주주총회결과", "최대주주변경"])
def test_ordinary_disclosures_are_not_high_importance(title: str) -> None:
    assert disclosure_importance(title) is None


def test_bad_disclosure_rule_is_independent() -> None:
    now = datetime(2026, 12, 28, tzinfo=KST)
    rows = [{"title": "유상증자결정철회", "datetime": "2026-12-28T10:00:00+09:00"}]
    bad, _ = parse_disclosures(rows, now)
    assert bad == []  # 기존 악재 규칙은 철회를 제외한다
    assert disclosure_importance(rows[0]["title"])  # 중요도 보류는 정정·철회를 일괄 제외하지 않는다


# -- 시장 스냅샷 시세 근거 ------------------------------------------------------
def _snapshot(ohlcv: dict) -> dict:
    result = build_market_snapshot(
        {"tickers": {"000010": {"name": "가나"}}}, {"000010": ohlcv}, {},
    )
    return result.tickers["000010"].model_dump()


def test_snapshot_minute_quote_keeps_observed_time_and_real_zero() -> None:
    today = datetime.now(KST).strftime("%Y-%m-%d")
    ticker = _snapshot({
        "close": [10000, 10000], "high": [10100, 10100], "low": [9900, 9900], "volume": [10, 20],
        "change_pct": [0.0, 0.0], "last_date": today,
        "minute_close": 10000, "minute_close_at": f"{today}T10:05:00", "minute_volume_today": 30,
    })
    assert ticker["current_price"] == 10000 and ticker["change_pct"] == 0.0
    assert ticker["quoted_at"] == f"{today}T10:05:00+09:00"
    assert ticker["quote_source"] == "minute"


def test_snapshot_unverified_change_is_none_not_zero() -> None:
    today = datetime.now(KST).strftime("%Y-%m-%d")
    minute = _snapshot({
        "close": [], "high": [], "low": [], "volume": [], "change_pct": [], "last_date": None,
        "minute_close": 10000, "minute_close_at": f"{today}T10:05:00",
    })
    assert minute["change_pct"] is None
    daily = _snapshot({
        "close": [10000], "high": [10100], "low": [9900], "volume": [10],
        "change_pct": [0.0], "last_date": "2026-12-24",
    })
    assert daily["change_pct"] is None  # 첫 봉 합성 0 을 실제 보합으로 보지 않는다
    assert daily["quoted_at"] == "2026-12-24T15:30:00+09:00"
    assert daily["quote_source"] == "daily_close"


def test_snapshot_supplement_change_is_none(tmp_path: Path) -> None:
    folder = tmp_path / "1D"
    folder.mkdir()
    frame = pd.DataFrame(
        {"open": [10000], "high": [10100], "low": [9900], "close": [10000], "volume": [10]},
        index=pd.DatetimeIndex(["2026-12-24"]),
    )
    frame.to_parquet(folder / "000010.parquet")
    result = build_market_snapshot(
        {"tickers": {}}, {}, {}, signal_tickers=["000010"], cache_root=tmp_path,
    )
    ticker = result.tickers["000010"].model_dump()
    assert ticker["change_pct"] is None
    assert ticker["quoted_at"] == "2026-12-24T15:30:00+09:00"
    assert ticker["quote_source"] == "supplement_close"


def test_save_market_keeps_quote_source_with_price(tmp_path: Path) -> None:
    store = Store(tmp_path)
    day = "2026-12-30T"
    store.save_market({"tickers": {"005930": {
        "current_price": 1000, "change_pct": 1.0, "quoted_at": f"{day}09:00:00+09:00", "quote_source": "minute",
    }}, "market_indices": {}}, f"{day}09:00:00+09:00", full=True)
    store.save_market({"tickers": {"005930": {
        "current_price": 1050, "change_pct": 5.0, "quoted_at": f"{day}10:05:00+09:00", "quote_source": "live_quote",
    }}, "market_indices": {}}, f"{day}10:05:00+09:00", full=False)
    # 봉 수집 시작 시각이 이른 전체 수집이 늦게 도착해도 가격·등락·시각·출처가 한 후보로 남는다.
    store.save_market({"tickers": {"005930": {
        "current_price": 1100, "change_pct": 10.0, "quoted_at": f"{day}09:30:00+09:00", "quote_source": "minute",
    }}, "market_indices": {}}, f"{day}10:00:00+09:00", full=True)
    ticker = store.read("market_snapshot")["tickers"]["005930"]
    assert (ticker["current_price"], ticker["change_pct"]) == (1050, 5.0)
    assert ticker["quoted_at"] == f"{day}10:05:00+09:00" and ticker["quote_source"] == "live_quote"


# -- 재무 주입 ------------------------------------------------------------------
def _finance_table(periods: list[str], rows: dict[str, list[str]]) -> dict:
    return {"financeInfo": {
        "trTitleList": [{"key": p, "isConsensus": "N"} for p in periods],
        "rowList": [{"title": title, "columns": {p: {"value": v} for p, v in zip(periods, values)}}
                    for title, values in rows.items()],
    }}


def test_fundamentals_from_parse_finance_basis() -> None:
    from core.llm_state import _fundamentals

    now = datetime(2026, 12, 28, 17, 0, tzinfo=KST)
    stored = {
        "integration": {"fetched_at": "2026-12-28T16:00:00+09:00", "data": {"totalInfos": [
            {"code": "per", "value": "12.3"}, {"code": "pbr", "value": "1.1"},
            {"code": "eps", "value": "800"}, {"code": "dividendYieldRatio", "value": "2.5"},
        ]}},
        "finance_annual": {"fetched_at": "2026-12-28T15:00:00+09:00", "data": _finance_table(
            ["2024.12", "2025.12"],
            {"ROE": ["9.0", "10.5"], "부채비율": ["50", "45"], "당좌비율": ["120", "130"],
             "영업이익률": ["8", "9.5"], "유보율": ["300", "350"]},
        )},
    }
    assert _fundamentals(stored, now) == {
        "per": 12.3, "pbr": 1.1, "eps": 800, "roe": 10.5, "debt_ratio": 45, "quick_ratio": 130,
        "op_margin": 9.5, "reserve_ratio": 350, "dividend_yield": 2.5,
        "latest_year": "2025.12", "as_of": "2026-12-28T16:00:00+09:00",
    }
    assert SCHEMA_VERSION == "1.2"


def test_fundamentals_allowed_structure() -> None:
    ensure_raw_state({"stock": {"code": "000010", "fundamentals": {"per": 12.3, "latest_year": "2025.12"}}})
    for bad in (
        {"market": {"fundamentals": {"per": 1}}},
        {"stock": {"fundamentals": {"price": 10000}}},
        {"stock": {"fundamentals": {"per": "12.3"}}},
        {"stock": {"fundamentals": {"eps_growth": 3}}},
        {"stock": {"quote": {"fundamentals": {"per": 1}}}},
    ):
        with pytest.raises(ValueError):
            ensure_raw_state(bad)


def test_input_hash_fundamentals() -> None:
    base = {"stock": {"code": "000010", "candles": {"bars": []}, "flow": {}, "levels": {}, "range_52w": {}}}
    legacy = input_hash(base)
    empty = {"stock": {**base["stock"], "fundamentals": {"per": None, "as_of": "2026-12-28T16:00:00+09:00"}}}
    assert input_hash(empty) == legacy  # 무재무 구형 해시 유지
    with_per = {"stock": {**base["stock"], "fundamentals": {"per": 12.3, "as_of": "2026-12-28T16:00:00+09:00"}}}
    later = {"stock": {**base["stock"], "fundamentals": {"per": 12.3, "as_of": "2026-12-29T16:00:00+09:00"}}}
    assert input_hash(with_per) != legacy
    assert input_hash(with_per) == input_hash(later)  # 수집 시각만 바뀌면 같다


# -- 최종 값 가격 출처 ------------------------------------------------------------
NOW = datetime(2026, 12, 28, 17, 0, tzinfo=KST)


def _values(**changes) -> TickerValues:
    return TickerValues(**{
        "passed": True, "entry": 10009, "stop": 9591, "target": 10800,
        "judged_at": NOW - timedelta(hours=1), "expires_at": NOW + timedelta(days=1), **changes,
    })


def test_ticker_values_price_origin_transitions(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite3"
    judged = _values(price_origin="llm", price_judgment_id="rep-1", price_as_of=NOW, value_origin="llm")
    with closing(connect(db)) as conn:
        apply_judgment(conn, "000010", judged)
    assert load_values(db)["000010"].price_origin == "llm"

    # 근거만 고치면 가격 출처 유지, 가격을 고치면 PATCH 출처로 바뀐다.
    version = read_values(db, NOW, ["000010"])["000010"]["version"]
    with closing(connect(db)) as conn:
        patch_values(conn, "000010", version, {"reason": "근거 수정"}, NOW)
    assert load_values(db)["000010"].price_origin == "llm"
    version = read_values(db, NOW, ["000010"])["000010"]["version"]
    with closing(connect(db)) as conn:
        patch_values(conn, "000010", version, {"entry": 10009}, NOW)  # 같은 가격이어도 PATCH 가 확정
    values = load_values(db)["000010"]
    assert values.price_origin == "patch" and values.price_judgment_id is None

    # Muse 추천이 가격을 바꾸지 않으면 출처 유지, 새 가격이면 Muse 출처.
    with closing(connect(db)) as conn:
        apply_recommendation(conn, "000010", Recommendation(judged_at=NOW, score=80), NOW)
    assert load_values(db)["000010"].price_origin == "patch"
    with closing(connect(db)) as conn:
        apply_recommendation(conn, "000010", Recommendation(
            judged_at=NOW, entry=10100, stop=9700, target=10900), NOW)
    values = load_values(db)["000010"]
    assert values.price_origin == "muse" and values.price_as_of == NOW

    # 가격 없는 대표 판정은 만료 전 기존 가격과 그 출처를 승계한다.
    priceless = _values(entry=None, stop=None, target=None, value_origin="llm")
    merged = with_judgment(values, priceless)
    assert merged.prices == values.prices and merged.price_origin == "muse"


def test_expire_early_requires_judgment_link(tmp_path: Path) -> None:
    db = tmp_path / "db.sqlite3"
    judged = _values(price_origin="muse", price_judgment_id=None, value_origin="muse")
    with closing(connect(db)) as conn:
        apply_judgment(conn, "000010", judged)
        # 판정 시각이 같아도 다른 출처의 최종 값은 만료시키지 않는다.
        expire_early(conn, "000010", judged.judged_at, NOW, judgment_id="rep-1")
    assert load_values(db)["000010"].expires_at == judged.expires_at
    with closing(connect(db)) as conn:
        apply_judgment(conn, "000020", _values(
            price_origin="llm", price_judgment_id="rep-1", value_origin="llm"))
        expire_early(conn, "000020", judged.judged_at, NOW, judgment_id="rep-1")
    assert load_values(db)["000020"].expires_at == NOW


def test_ticker_values_old_db_read_and_migration(tmp_path: Path) -> None:
    db = tmp_path / "old.sqlite3"
    with closing(sqlite3.connect(db)) as conn:
        conn.execute(
            "CREATE TABLE ticker_values (code TEXT PRIMARY KEY, version INTEGER NOT NULL, passed INTEGER NOT NULL,"
            " confidence REAL, score REAL, entry INTEGER, stop INTEGER, target INTEGER, reason TEXT,"
            " judged_at TEXT NOT NULL, expires_at TEXT NOT NULL)")
        conn.execute("INSERT INTO ticker_values VALUES ('000010', 3, 1, 70, NULL, 10009, 9591, 10800, NULL, ?, ?)",
                     ((NOW - timedelta(hours=1)).isoformat(), (NOW + timedelta(days=1)).isoformat()))
        conn.commit()
    values = load_values(db)["000010"]  # 구형 DB 도 읽힌다 (출처 미확인)
    assert values.price_origin is None and values.entry == 10009
    with closing(connect(db)) as conn:  # 쓰기 연결에서 nullable 열이 추가된다
        columns = {row[1] for row in conn.execute("PRAGMA table_info(ticker_values)")}
    assert {"price_origin", "price_judgment_id", "price_as_of", "value_origin"} <= columns
    assert load_values(db)["000010"].entry == 10009


def test_build_algorithms_is_core() -> None:
    from scripts.build_judge import build_algorithms

    algorithms = build_algorithms([])
    assert len(algorithms) == 77
    assert {row["id"] for row in algorithms if row["isCore"]} == {"R1", "R5", "R3", "R4"}
