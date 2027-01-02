"""운영 호출처가 collector/engine 진입점을 실제로 쓰는지 검증.

네트워크는 쓰지 않는다. 종류별 fake 공급처를 등록해 어느 종류가 어느
공급처로 갔는지 확인하고, 운영 코드에 직접 생성·직접 import 가 남지
않았는지 정적으로도 확인한다.
"""
import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest
import requests

from core.collector import (
    DATA_KINDS,
    DailyDataSource,
    JudgeCollector,
    create_judge_collector,
    env_var_for,
    register_source,
    registry,
)
from core.data_fetch import DataClient
from tests.fixtures_judge_data import AFTER_CLOSE, FakeNaver, chart_rows, ranking_row

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def _격리된_공급처_설정(monkeypatch):
    """등록한 공급처와 환경변수를 다른 테스트에 남기지 않는다."""
    monkeypatch.setattr("core.collector.registry._FACTORIES", dict(registry._FACTORIES))
    for name in ("DATA_SOURCE", *map(env_var_for, DATA_KINDS)):
        monkeypatch.delenv(name, raising=False)


class _KindSource(DailyDataSource):
    """종류 라우팅 확인용. 호출을 기록하고 종류 태그를 돌려준다."""

    def __init__(self, tag):
        self.name = tag
        self.calls = []

    def get_tickers(self, market, target_date):
        self.calls.append(("tickers", market))
        return [self.name]

    def get_ticker_name(self, ticker):
        self.calls.append(("name", ticker))
        return self.name

    def get_ohlcv(self, ticker, start, end, timeframe="1D"):
        self.calls.append(("ohlcv", ticker, timeframe))
        return pd.DataFrame({"close": [1.0]})

    def get_market_cap(self, market, target_date):
        self.calls.append(("cap", market))
        return pd.DataFrame({"name": [self.name]})

    def get_fundamentals(self, market, target_date):
        self.calls.append(("fundamentals", market))
        return pd.DataFrame({"per": [1.0]})

    def get_etf_list(self, target_date):
        self.calls.append(("etf_list",))
        return {self.name}

    def get_current_quote(self, ticker):
        self.calls.append(("quote", ticker))
        return {"current_price": 100, "change_pct": 1.0}


@pytest.fixture
def naver_requests(monkeypatch):
    """네이버로 나가는 요청을 막고 (주소, params) 를 기록한다."""
    sent = []

    def fake_get(url, params=None, **kwargs):
        sent.append((url, params))
        raise requests.ConnectionError("테스트에서 네트워크 차단")

    monkeypatch.setattr("core.collector.naver.requests.get", fake_get)
    monkeypatch.setattr("time.sleep", lambda seconds: None)
    return sent


def _register_kind_sources(monkeypatch, kinds, prefix):
    sources = {}
    for kind in kinds:
        source = _KindSource(f"{prefix}-{kind}")
        sources[kind] = source
        register_source(f"{prefix}-{kind}", lambda s=source: s, kinds=[kind])
        monkeypatch.setenv(f"DATA_SOURCE_{kind.upper()}", f"{prefix}-{kind}")
    return sources


def test_data_client_종류별_라우팅(monkeypatch):
    kinds = ["universe", "etf", "financials", "daily", "minute", "index_daily"]
    src = _register_kind_sources(monkeypatch, kinds, "wiring")
    client = DataClient()

    assert client.get_tickers("KOSPI", "20261228") == ["wiring-universe"]
    assert client.get_tickers("ETF", "20261228") == ["wiring-etf"]
    assert client.get_etf_list("20261228") == {"wiring-etf"}
    assert client.get_market_cap("KOSPI", "20261228")["name"].tolist() == ["wiring-universe"]
    assert client.get_ticker_name("005930") == "wiring-universe"
    client.get_fundamentals("KOSPI", "20261228")
    assert src["financials"].calls == [("fundamentals", "KOSPI")]

    client.get_ohlcv("005930", "20260101", "20261228", timeframe="1D")
    client.get_ohlcv("005930", "202612280900", "202612281530", timeframe="1m")
    client.get_ohlcv("KOSPI", "20260101", "20261228", timeframe="1D")
    assert src["daily"].calls == [("ohlcv", "005930", "1D")]
    assert src["minute"].calls == [("ohlcv", "005930", "1m")]
    assert src["index_daily"].calls == [("ohlcv", "KOSPI", "1D")]


def test_data_client_주입이_설정보다_우선(monkeypatch):
    monkeypatch.setenv("DATA_SOURCE", "toss")
    injected = _KindSource("injected")
    client = DataClient(ticker_list_sources=[injected], ohlcv_sources=[injected])
    assert client.get_tickers("KOSPI", "20261228") == ["injected"]
    client.get_ohlcv("005930", "20260101", "20261228")
    assert ("ohlcv", "005930", "1D") in injected.calls


@pytest.mark.parametrize("name", ["fake-global", "toss"])
def test_DATA_SOURCE는_봉과_현재가만_바꾼다(monkeypatch, naver_requests, name):
    from scripts import collect_live

    fake = _KindSource(name)
    register_source(name, lambda: fake)
    monkeypatch.setenv("DATA_SOURCE", name)
    monkeypatch.setattr("core.collector.yfinance.fetch_vix", lambda: None)

    client = DataClient()
    client.get_ohlcv("005930", "20260101", "20261228", timeframe="1D")
    client.get_ohlcv("005930", "202612280900", "202612281530", timeframe="1m")
    prices = collect_live._fetch_current_prices(["005930"])
    assert prices["005930"]["current_price"] == 100
    expected = [("ohlcv", "005930", "1D"), ("ohlcv", "005930", "1m"), ("quote", "005930")]
    assert fake.calls == expected
    assert naver_requests == []

    judge = create_judge_collector(10)
    others = [
        lambda: client.get_tickers("KOSPI", "20261228"),
        lambda: client.get_tickers("ETF", "20261228"),
        lambda: client.get_fundamentals("KOSPI", "20261228"),
        lambda: client.get_ohlcv("KOSPI", "20260101", "20261228"),
        lambda: collect_live._fetch_market_indices("20261228"),
        lambda: judge.fetch_basic("005930"),
        lambda: judge.fetch_chart("item", "005930", "20260101", "20261228"),
    ]
    for call in others:
        naver_requests.clear()
        try:
            call()
        except (RuntimeError, requests.ConnectionError):
            pass  # 네트워크를 막아 실패한다. 요청이 네이버로 갔는지만 본다.
        assert naver_requests and all("naver.com" in url for url, _ in naver_requests)
    assert fake.calls == expected


def test_설정이_없으면_봉과_현재가를_네이버에_요청한다(naver_requests):
    from scripts import collect_live

    client = DataClient()
    for start, end, timeframe in (
        ("20260101", "20261228", "1D"), ("202612280900", "202612281530", "1m"),
    ):
        with pytest.raises(requests.ConnectionError):
            client.get_ohlcv("005930", start, end, timeframe=timeframe)
    collect_live._fetch_current_prices(["005930"])

    assert [params for _, params in naver_requests[:2]] == [
        {"symbol": "005930", "requestType": 1, "startTime": "20260101",
         "endTime": "20261228", "timeframe": "day"},
        {"symbol": "005930", "requestType": 1, "startTime": "202612280900",
         "endTime": "202612281530", "timeframe": "minute"},
    ]
    assert len(naver_requests) == 3
    assert all("naver.com" in url for url, _ in naver_requests)
    assert "005930" in naver_requests[2][0]


def test_등록하지_않은_DATA_SOURCE는_실패한다(monkeypatch):
    from scripts import collect_live

    monkeypatch.setenv("DATA_SOURCE", "toss")
    with pytest.raises(ValueError, match="toss"):
        DataClient()
    with pytest.raises(ValueError, match="toss"):
        collect_live._fetch_current_prices(["005930"])


def test_collect_live_현재가_지수_매크로_종류별(monkeypatch):
    from scripts import collect_live

    class Quote:
        name = "quote-src"

        def get_current_quote(self, ticker):
            return {"current_price": 100, "change_pct": 1.0}

    class IndexQuote:
        name = "index-src"

        def get_market_index(self, market, today):
            return {"value": 4000.0, "change_pct": 0.1}

    class Macro:
        name = "macro-src"

        def get_macro_indices(self):
            return {"usd_krw": {"value": 1450.0, "change_pct": 0.2}}

    register_source("wiring-quote", Quote, kinds=["quote"])
    register_source("wiring-index-quote", IndexQuote, kinds=["index_quote"])
    register_source("wiring-macro", Macro, kinds=["macro"])
    monkeypatch.setenv("DATA_SOURCE_QUOTE", "wiring-quote")
    monkeypatch.setenv("DATA_SOURCE_INDEX_QUOTE", "wiring-index-quote")
    monkeypatch.setenv("DATA_SOURCE_MACRO", "wiring-macro")
    monkeypatch.setattr("core.collector.yfinance.fetch_vix", lambda: None)

    before = datetime.now(collect_live.KST)
    prices = collect_live._fetch_current_prices(["005930"])
    received = datetime.fromisoformat(prices["005930"].pop("quoted_at"))
    assert before <= received <= datetime.now(collect_live.KST)
    assert prices == {"005930": {"current_price": 100, "change_pct": 1.0, "quote_source": "live_quote"}}
    indices = collect_live._fetch_market_indices("20261228")
    assert indices["kospi"]["value"] == 4000.0
    assert indices["usd_krw"]["value"] == 1450.0


def test_collect_live_설정_오류는_삼키지_않는다(monkeypatch):
    from scripts import collect_live

    monkeypatch.setenv("DATA_SOURCE_QUOTE", "toss")
    with pytest.raises(ValueError, match="toss"):
        collect_live._fetch_current_prices(["005930"])
    monkeypatch.setenv("DATA_SOURCE_INDEX_QUOTE", "toss")
    with pytest.raises(ValueError, match="toss"):
        collect_live._fetch_market_indices("20261228")


def test_판정_입력_종류별_공급처(tmp_path):
    """순위·기본·차트·수급·재무·뉴스·공시가 각자 종류 공급처로 간다."""
    from core.judge_data.collect import RawCache, collect_stock, fetch_index_bars
    from core.judge_data.universe import fetch_universe

    naver = FakeNaver([ranking_row("000010", "가나")])
    seen: dict[str, list] = {}

    def wrap(kind):
        class Provider:
            name = kind

            def fetch_ranking(self, *args):
                seen.setdefault(kind, []).append(("ranking", *args))
                return naver.fetch_ranking(*args)

            def fetch_basic(self, *args):
                seen.setdefault(kind, []).append(("basic", *args))
                return naver.fetch_basic(*args)

            def fetch_chart(self, *args):
                seen.setdefault(kind, []).append(("chart", *args))
                return naver.fetch_chart(*args)

            def fetch_item(self, *args):
                seen.setdefault(kind, []).append(("item", *args))
                return naver.fetch_item(*args)

        return Provider()

    kinds = ("ranking", "quote", "daily", "index_daily",
             "flow", "financials", "news", "disclosure")
    client = JudgeCollector({kind: wrap(kind) for kind in kinds})

    with ThreadPoolExecutor(max_workers=4) as executor:
        universe = fetch_universe(client, executor)
    assert universe is not None and [e.code for e in universe.entries] == ["000010"]
    assert seen["ranking"] and all(c[0] == "ranking" for c in seen["ranking"])

    index_bars = {"KOSPI": fetch_index_bars(client, "KOSPI", AFTER_CLOSE)}
    assert seen["index_daily"][0][0] == "chart"

    item = collect_stock(
        client, RawCache(tmp_path / "judge"), tmp_path / "ohlcv",
        index_bars, "000010", AFTER_CLOSE,
    )
    assert item.missing == []
    assert seen["quote"] == [("basic", "000010")]
    assert seen["daily"][0][1] == "item"
    assert [c[1] for c in seen["flow"]] == ["trend"]
    assert {c[1] for c in seen["financials"]} == {
        "integration", "finance_annual", "finance_quarter",
    }
    assert [c[1] for c in seen["news"]] == ["news"]
    assert [c[1] for c in seen["disclosure"]] == ["disclosure"]


@pytest.mark.parametrize(("env", "names", "source"), [
    ({}, None, "cache"),
    ({"DATA_SOURCE": " NAVER "}, None, "cache"),
    ({"DATA_SOURCE_DAILY": "fake"}, None, "cache"),
    ({"DATA_SOURCE": "fake", "DATA_SOURCE_DAILY": "naver"}, None, "cache"),
    ({"DATA_SOURCE_QUOTE": "naver", "DATA_SOURCE_MINUTE": "fake"}, None, "cache"),
    ({"DATA_SOURCE": "fake"}, None, "chart"),
    ({}, {"daily": "fake"}, "chart"),
])
def test_판정은_전략용_일봉과_공급처가_같을_때만_캐시를_쓴다(monkeypatch, tmp_path, env, names, source):
    from core.judge_data.collect import RawCache, collect_stock, fetch_index_bars

    code = "000010"
    naver, fake = (FakeNaver([ranking_row(code, "가나")]) for _ in range(2))
    register_source("naver", lambda: naver)
    register_source("fake", lambda: fake)
    for key, value in env.items():
        monkeypatch.setenv(key, value)

    rows = chart_rows(450)
    path = tmp_path / "ohlcv" / "1D" / f"{code}.parquet"
    path.parent.mkdir(parents=True)
    pd.DataFrame(
        {name: [float(row[key]) for row in rows] for name, key in (
            ("open", "openPrice"), ("high", "highPrice"), ("low", "lowPrice"),
            ("close", "closePrice"), ("volume", "accumulatedTradingVolume"),
        )},
        index=pd.to_datetime([row["localDate"] for row in rows]),
    ).to_parquet(path)
    os.utime(path, (AFTER_CLOSE.timestamp(),) * 2)

    client = create_judge_collector(10, names=names)
    index_bars = {"KOSPI": fetch_index_bars(client, "KOSPI", AFTER_CLOSE)}
    item = collect_stock(
        client, RawCache(tmp_path / "judge"), tmp_path / "ohlcv", index_bars, code, AFTER_CLOSE,
    )

    assert item.bars_source == source
    assert len(item.bars) == (450 if source == "cache" else 300)
    judge_daily = fake if names else naver
    requested = [c for c in (naver, fake) if any("/domestic/item/" in url for url in c.calls)]
    assert requested == ([] if source == "cache" else [judge_daily])


# --- 정적 연결 확인 ---

_OPERATIONAL = [
    "cli.py",
    "core/data_fetch.py",
    "core/runner.py",
    "core/universe.py",
    "core/plan_ledger.py",
    "core/fear_greed_peers.py",
    "scripts/collect.py",
    "scripts/collect_live.py",
    "scripts/collect_wf_history.py",
    "scripts/build_judge.py",
    "output/signal_components.py",
    "output/signals_builder.py",
    "signal-api/app/api/llm_judgments.py",
    "signal-api/app/api/llm_targets.py",
    "signal-api/app/api/plan_judgments.py",
    "signal-api/app/api/plan_performance.py",
    "signal-api/app/services/llm_representative.py",
]


def _operational_sources():
    paths = [ROOT / p for p in _OPERATIONAL]
    paths += sorted((ROOT / "core" / "judge_data").glob("*.py"))
    return {p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8") for p in paths
            if p.name != "client.py"}  # client.py 는 호환 shim


def test_운영_호출처에_naver_직접_생성_없음():
    for name, text in _operational_sources().items():
        assert "NaverSource(" not in text, name
        assert "NaverJudgeClient(" not in text, name
        assert "data_sources" not in text, name
        assert not re.search(r"https?://[^\s\"']*naver\.com", text), name


def test_운영_호출처는_engine_진입점_사용():
    for name, text in _operational_sources().items():
        assert not re.search(r"from core\.(judge|llm_delta|llm_judgment|plan_judgments)\b", text), name
        assert not re.search(r"from \.judge import", text), name


def test_운영_호출처_collector_사용():
    sources = _operational_sources()
    for name in ("core/data_fetch.py", "scripts/collect.py", "scripts/collect_live.py",
                 "scripts/collect_wf_history.py", "scripts/build_judge.py",
                 "core/judge_data/collect.py", "core/judge_data/universe.py"):
        assert "collector" in sources[name], name
