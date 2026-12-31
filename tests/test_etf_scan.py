"""ETF 스캔 복구 수용 테스트: 선정 → 수집 → 스캔 → 표시 → 가상 계좌.

네이버 응답은 requests 단계에서 가짜로 바꾼다 (실제 호출 금지).
"""
from __future__ import annotations

import json
import logging
from contextlib import ExitStack
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from core.data_fetch import DataClient
from core.data_sources.naver import NaverSource
from core.runner import RunnerConfig, ScanRunner, _scan_by_pool
from core.strategy_base import Candidate
from tests.fixtures_channel_grid import make_ctx, make_df

DAY = "20260430"
COVERED_CALL = "499999"
STOCKS = [f"{i:06d}" for i in range(100, 216)]  # 116개
ETFS = [f"{i:06d}" for i in range(400000, 400105)]  # 105개, 거래대금 내림차순
LOW_VOLATILITY = set(ETFS[:10])
BAR_DAYS = [day.strftime("%Y%m%d") for day in pd.bdate_range(end=DAY, periods=260)]


def _etf(code: str, value: float, name: str | None = None, volume: int = 1_000) -> dict:
    return {
        "itemcode": code, "itemname": name or f"KODEX 지수{code}",
        "marketSum": 5_000, "quant": volume, "amonut": value,
    }


class FakeNaver:
    """주식 116개 + 커버드콜(거래대금 1위) + ETF 105개를 돌려주는 네이버."""

    def __init__(self) -> None:
        self.etf_down = False
        self.etf_calls = 0
        self.etfs = [_etf(COVERED_CALL, 9_999, "KODEX 200타겟위클리커버드콜")]
        self.etfs += [_etf(code, 5_000 - i) for i, code in enumerate(ETFS)]

    def get(self, url, params=None, **_kwargs):
        response = MagicMock()
        if "etfItemList" in url:
            self.etf_calls += 1
            if self.etf_down:
                raise ConnectionError("ETF 목록 장애")
            response.json.return_value = {"result": {"etfItemList": self.etfs}}
        elif "stock/default" in url:
            response.json.return_value = [
                {
                    "itemcode": code, "itemname": f"종목{code}", "marketSum": 1_000_000_000_000,
                    "tradeVolume": 1_000_000, "per": 10, "eps": 100, "roe": 5, "frgnHoldRate": 10,
                }
                for code in (STOCKS if params["marketType"] == "KOSPI" else ["900010"])
            ]
        elif "siseJson" in url:
            response.text = self._bars(params)
        else:
            raise AssertionError(f"예상하지 못한 외부 호출: {url}")
        return response

    @staticmethod
    def _bars(params: dict) -> str:
        rows = [["날짜", "시가", "고가", "저가", "종가", "거래량"]]
        for i, key in enumerate(BAR_DAYS):
            if params["startTime"] <= key <= params["endTime"]:
                close = 10_000 if params["symbol"] in LOW_VOLATILITY else 10_000 + 200 * (i % 2)
                rows.append([key, close, close + 50, close - 50, close, 1_000_000])
        return json.dumps(rows)


@pytest.fixture(autouse=True)
def _run_in_tmp_path(monkeypatch, tmp_path):
    """신호를 만들 때 읽는 보유 기간 추천 DB도 임시 폴더에 둔다."""
    monkeypatch.chdir(tmp_path)


@pytest.fixture
def naver(monkeypatch):
    fake = FakeNaver()
    monkeypatch.setattr("core.data_sources.naver.requests.get", fake.get)
    return fake


def _collect(tmp_path, **config) -> tuple[dict, dict[str, list[str]]]:
    """운영 기본 종목 상한으로 수집 1회. (manifest, 지표 계산에 전달된 종목 목록) 을 돌려준다."""
    from scripts.collect import CollectConfig, run_collect

    dates = pd.bdate_range(end=DAY, periods=100)
    proxy = pd.DataFrame({"mean_return": 0.001, "rolling_std": 0.01}, index=dates)
    with ExitStack() as stack:
        for name in ("_fetch_vix_history", "_fetch_v_kospi", "_fetch_market_phase", "_fetch_kospi_close"):
            stack.enter_context(patch(f"scripts.collect.{name}", return_value=None))
        stack.enter_context(patch("scripts.collect._fetch_market_indices", return_value={}))
        stack.enter_context(patch("scripts.collect._update_dynamic_weights_status"))
        regime = stack.enter_context(patch("core.decision.market_regime.save_regime_analysis"))
        breadth = stack.enter_context(
            patch("core.decision.market_breadth.compute_market_breadth", return_value={}))
        market = stack.enter_context(
            patch("core.decision.market_regime.build_market_proxy", return_value=proxy))
        greed = stack.enter_context(
            patch("core.decision.fear_greed.build_fear_greed_payload", return_value=None))
        run_collect(
            CollectConfig(
                cache_root=tmp_path / ".cache", base_tfs=["1D"], max_cache_days=0, **config,
            ),
            target_date=DAY,
        )
    manifest = json.loads((tmp_path / ".cache" / "manifest.json").read_text())
    used = {
        "regime": list(regime.call_args.kwargs["allowed_tickers"]),
        "breadth": list(breadth.call_args.kwargs["allowed_tickers"]),
        "proxy": list(market.call_args.kwargs["allowed_tickers"]),
    }
    if greed.called:
        used["fear_greed"] = list(greed.call_args.args[1])
    return manifest, used


class _Seen:
    """전략에 전달된 종목을 기록한다."""

    name = "seen"
    timeframe = "1D"

    def __init__(self) -> None:
        self.tickers: list[str] = []

    def scan(self, ctx, top_n):
        self.tickers += ctx.universe
        return []


def _write_judge(path):
    """주식 116개가 모두 든 판정 유니버스 파일."""
    path.write_text(json.dumps({
        "generated_at": "2026-04-30T16:30:00+09:00",
        "stocks": [{"code": code} for code in STOCKS], "failed": [],
    }))
    return path


def _scan(tmp_path):
    """판정 유니버스(주식 116개)가 있는 상태의 스캔 1회. 종목 상한은 운영 기본값이다."""
    seen = _Seen()
    result = ScanRunner(DataClient(), RunnerConfig(
        cache_root=tmp_path / ".cache", judge_screen_path=_write_judge(tmp_path / "judge.json"),
    )).run([seen], target_date=DAY)
    assert result.errors == {}
    return result, seen.tickers


def _etf_warnings(caplog) -> list[str]:
    return [
        r.getMessage() for r in caplog.records
        if r.levelno >= logging.WARNING and "ETF" in r.getMessage()
        and r.name != "core.judge_screen_file"  # 판정 파일 경고의 임시 경로에 테스트 이름(ETF)이 들어간다
    ]


# ── 1. 대상 선정 ─────────────────────────────────────────────────────────────

def test_거래대금_1위가_커버드콜인_101개면_나머지_100개를_고른다(naver, tmp_path):
    naver.etfs = naver.etfs[:101]
    with patch("scripts.collect._filter_low_volatility_etfs", side_effect=lambda _c, t, *_: t):
        manifest, _ = _collect(tmp_path)
    assert manifest["etf_tickers"] == ETFS[:100]


def test_거래량보다_거래대금이_많은_ETF가_앞선다(naver):
    naver.etfs = [_etf("400001", 100, volume=9_000), _etf("400002", 900, volume=10)]
    assert NaverSource().get_tickers("ETF", DAY) == ["400002", "400001"]


def test_거래대금_필드가_없으면_현재가와_거래량으로_추정한다(naver):
    naver.etfs = [
        {"itemcode": "400001", "itemname": "A", "nowVal": 100, "quant": 9_000},
        {"itemcode": "400002", "itemname": "B", "nowVal": 50_000, "quant": 1_000},
    ]
    assert NaverSource().get_tickers("ETF", DAY) == ["400002", "400001"]


def test_ETN은_고르지_않는다(naver):
    naver.etfs = [
        _etf("700001", 900, "KODEX 이름만ETF"), _etf("590010", 800, "신한 ETN 원유"), _etf("400001", 1),
    ]
    assert NaverSource().get_tickers("ETF", DAY) == ["400001"]


# ── 2. 변동 필터 · 수집 목록 재사용 / 4. 주식 전용 지표 ─────────────────────

def test_저변동_10개를_빼면_90개이고_지표는_주식_116개로_계산한다(naver, tmp_path):
    manifest, used = _collect(tmp_path)
    assert manifest["etf_tickers"] == ETFS[10:100]  # 101위부터 채워 넣지 않는다
    assert used == {key: STOCKS for key in ("regime", "breadth", "proxy", "fear_greed")}

    result, seen = _scan(tmp_path)
    assert result.universe_size == 206
    assert sorted(seen) == sorted(STOCKS + ETFS[10:100])


def test_운영_cron_명령_그대로_206개를_스캔하고_지표는_실제로_주식_116개를_쓴다(naver, tmp_path, monkeypatch):
    """종목 상한 옵션이 없는 deploy/crontab.example 명령을 실행한다. 지표 함수는 mock 하지 않는다."""
    import cli
    from core.decision import fear_greed, market_breadth, market_regime
    from scripts import collect

    def random_walk(params):
        rows = [["날짜", "시가", "고가", "저가", "종가", "거래량"]]
        if params["timeframe"] == "day":
            sigma = 0.001 if params["symbol"] in LOW_VOLATILITY else 0.02
            closes = 10_000 * np.exp(np.cumsum(
                np.random.default_rng(int(params["symbol"])).normal(0, sigma, len(BAR_DAYS))))
            rows += [
                [day, c, c * 1.01, c * 0.99, c, 1_000_000]
                for day, c in zip(BAR_DAYS, closes, strict=True)
            ]
        return json.dumps(rows)

    naver._bars = random_walk
    for name in ("_fetch_vix_history", "_fetch_v_kospi", "_fetch_market_phase", "_fetch_kospi_close"):
        monkeypatch.setattr(collect, name, lambda *_: None)
    monkeypatch.setattr(collect, "_fetch_market_indices", lambda *_: {})
    monkeypatch.setattr(collect, "_update_dynamic_weights_status", lambda *_: None)
    for module in ("scripts.collect", "core.runner"):
        monkeypatch.setattr(f"{module}.latest_business_day", lambda: DAY)

    used: dict[str, set[str]] = {"regime": set(), "breadth": set()}
    for key, module in (("regime", market_regime), ("breadth", market_breadth)):
        class RecordingCache(module.OhlcvDiskCache):
            seen = used[key]

            def read(self, ticker, tf):
                if tf == "1D":
                    self.seen.add(ticker)
                return super().read(ticker, tf)

        monkeypatch.setattr(module, "OhlcvDiskCache", RecordingCache)
    greed_tickers: set[str] = set()
    greed_breadth = fear_greed._compute_breadth_from_closes

    def recording_breadth(closes):
        greed_tickers.update(closes.columns)
        return greed_breadth(closes)

    monkeypatch.setattr(fear_greed, "_compute_breadth_from_closes", recording_breadth)

    # 마감 배치 순서: 판정 → 수집 → 스캔
    (tmp_path / "data").mkdir()
    _write_judge(tmp_path / "data" / "judge_screen.json")
    monkeypatch.delenv("JUDGE_SCREEN_PATH", raising=False)
    monkeypatch.setattr("sys.argv", [
        "collect.py", "--market", "ALL", "--cache-root", ".cache", "--timeframes", "1D", "1W", "1h",
    ])
    collect.main()
    regime = json.loads((tmp_path / ".cache" / "regime_analysis.json").read_text())
    assert regime["n_tickers"] == 116
    assert used == {"regime": set(STOCKS), "breadth": set(STOCKS)}
    assert greed_tickers == set(STOCKS)

    seen = _Seen()
    monkeypatch.setattr(cli, "resolve_strategies", lambda *_: [seen])
    assert cli.main([
        "--market", "ALL", "--strategy", "all", "--cache-root", ".cache", "--output-dir", "data", "--format", "signals_ui",
    ]) == 0
    assert len(seen.tickers) == 206
    assert set(seen.tickers) == set(STOCKS + ETFS[10:100])


def test_국면_1시간봉과_상승_비율도_대상_주식_전체로_계산한다(tmp_path):
    """시총이 작은 종목일수록 많이 오르게 해, 상위 일부만 쓰면 평균이 달라지게 한다."""
    from core.cache.ohlcv_disk import OhlcvDiskCache
    from core.decision.market_breadth import compute_market_breadth
    from core.decision.market_regime import _build_proxy_1h, build_market_proxy

    stocks = [f"{i:06d}" for i in range(100, 350)]  # 상승 비율의 종전 상한 200개도 넘긴다
    returns = np.array([(i - 220) * 1e-5 for i in range(len(stocks))])
    disk = OhlcvDiskCache(tmp_path)
    for tf, index in (
        ("1D", pd.bdate_range(end=DAY, periods=60)), ("1m", pd.date_range(end=DAY, periods=60, freq="h")),
    ):
        for ticker, daily in zip(stocks, returns, strict=True):
            close = 100 * np.exp(daily * np.arange(60))
            disk.write(ticker, tf, pd.DataFrame(
                {"open": close, "high": close, "low": close, "close": close, "volume": 1.0}, index=index))
    (tmp_path / "manifest.json").write_text(json.dumps({
        "tickers_meta": {t: {"market_cap_bil": 1_000 - i} for i, t in enumerate(stocks)},
    }))
    daily_proxy = build_market_proxy(tmp_path, allowed_tickers=stocks)
    assert daily_proxy.attrs["n_tickers"] == len(stocks)
    assert daily_proxy["mean_return"].iloc[-1] == pytest.approx(returns.mean())
    hourly_proxy = _build_proxy_1h(tmp_path, allowed_tickers=stocks)
    assert hourly_proxy["mean_return"].iloc[-1] == pytest.approx(returns.mean())
    up_ratio = compute_market_breadth(tmp_path, allowed_tickers=stocks)["up_ratio"]
    assert up_ratio == pytest.approx((returns > 0).mean())


def test_판정_파일이_없으면_기본_상한은_종전처럼_주식_100개다(naver, tmp_path):
    seen = _Seen()
    ScanRunner(DataClient(), RunnerConfig(
        max_etf_size=0, judge_screen_path=tmp_path / "없음.json",
    )).run([seen], target_date=DAY)
    assert len(seen.tickers) == 100


def test_기준일이_다른_수집_목록은_재사용하지_않고_직접_고른다(naver, tmp_path):
    _collect(tmp_path)
    path = tmp_path / ".cache" / "manifest.json"
    manifest = json.loads(path.read_text())
    manifest["target_date"] = "20260429"
    path.write_text(json.dumps(manifest))
    for i, item in enumerate(naver.etfs):
        item["amonut"] = i  # 순위를 뒤집는다: 당일 상위 100개는 ETFS[5:], 그중 저변동은 스캔이 제외한다
    _, seen = _scan(tmp_path)
    assert {t for t in seen if t in ETFS} == set(ETFS[10:])


def test_ETF_이름은_manifest가_아니라_유니버스_캐시에서_찾는다(naver, tmp_path):
    """유니버스 캐시를 만들 때 ETF 조회가 실패했어도 다음 수집이 이름을 채운다."""
    for item in naver.etfs[11:]:
        item["itemname"] = f"TIGER 지수{item['itemcode']} 인버스"
    naver.etf_down = True
    _collect(tmp_path, max_universe_size=100)
    naver.etf_down = False
    manifest, _ = _collect(tmp_path, max_universe_size=100)
    assert "etf_names" not in manifest
    cached = json.loads((tmp_path / ".cache" / "universe" / f"KOSPI_{DAY}.json").read_text())
    assert len(cached["tickers"]) == 100

    naver.etf_down = True  # 스캔 시점에는 이름을 조회할 수 없다
    result = ScanRunner(DataClient(), RunnerConfig(cache_root=tmp_path / ".cache", top_n=200)).run(
        [_Always("strategy_one_d_v2"), _Always("strategy_seven_cfi")], target_date=DAY)
    names = {c.ticker: c.name for c in result.candidates_by_strategy["strategy_one_d_v2"]}
    assert names[ETFS[10]] == f"TIGER 지수{ETFS[10]} 인버스"
    assert not {c.ticker for c in result.candidates_by_strategy["strategy_seven_cfi"]} & set(ETFS)


@pytest.mark.parametrize("change", ["순위 변경", "조회 실패"])
def test_스캔은_수집_때_고른_ETF_목록을_그대로_쓴다(naver, tmp_path, change):
    _collect(tmp_path)
    if change == "조회 실패":
        naver.etf_down = True
    else:
        for i, item in enumerate(naver.etfs):
            item["amonut"] = i
    _, seen = _scan(tmp_path)
    assert [t for t in seen if t in ETFS] == ETFS[10:100]


def test_상승_종목_비율은_허용된_종목만_센다(tmp_path):
    from core.cache.ohlcv_disk import OhlcvDiskCache
    from core.decision.market_breadth import compute_market_breadth

    disk = OhlcvDiskCache(tmp_path)
    index = pd.bdate_range(end=DAY, periods=30)
    for ticker, closes in (("000100", range(100, 130)), ("400001", range(130, 100, -1))):
        disk.write(ticker, "1D", pd.DataFrame({"close": [float(c) for c in closes]}, index=index))
    (tmp_path / "manifest.json").write_text(json.dumps({
        "tickers_meta": {t: {"market_cap_bil": 1} for t in ("000100", "400001")},
    }))
    assert compute_market_breadth(tmp_path)["up_ratio"] == 0.5
    assert compute_market_breadth(tmp_path, allowed_tickers=["000100"])["up_ratio"] == 1.0


def test_통합_수집과_스캔은_판정_주식에_ETF를_더하고_지표는_주식만_쓴다(naver, tmp_path, monkeypatch):
    """직전 거래일 판정 목록을 쓰는 장중에도 ETF 는 유지되고, ETF 이름은 ALL 캐시에서 찾는다."""
    judge = _write_judge(tmp_path / "judge.json")
    judge.write_text(judge.read_text().replace("2026-04-30", "2026-04-29"))
    monkeypatch.setenv("JUDGE_SCREEN_PATH", str(judge))
    manifest, used = _collect(tmp_path, market="ALL")
    assert (manifest["market"], manifest["tickers"]) == ("ALL", STOCKS)
    assert manifest["etf_tickers"] == ETFS[10:100]
    assert used == {key: STOCKS for key in ("regime", "breadth", "proxy", "fear_greed")}

    naver.etf_down = True
    result = ScanRunner(DataClient(), RunnerConfig(
        market="ALL", cache_root=tmp_path / ".cache", top_n=500,
    )).run([_Always("strategy_one_d_v2")], target_date=DAY)
    found = {c.ticker: c for c in result.candidates_by_strategy["strategy_one_d_v2"]}
    assert set(found) == set(STOCKS + ETFS[10:100])
    assert found[ETFS[10]].name == f"KODEX 지수{ETFS[10]}"
    assert found[ETFS[10]].metadata["product_type"] == "ETF"


def test_대상_목록이_없어도_지표에서_ETF를_뺀다(tmp_path):
    from core.cache.ohlcv_disk import OhlcvDiskCache
    from core.decision.market_breadth import compute_market_breadth
    from core.decision.market_regime import _build_proxy_1h, build_market_proxy

    disk = OhlcvDiskCache(tmp_path)
    for tf, index in (
        ("1D", pd.bdate_range(end=DAY, periods=60)), ("1m", pd.date_range(end=DAY, periods=60, freq="h")),
    ):
        for ticker in STOCKS[:12] + ETFS[:3]:
            close = 100 * np.exp((0.01 if ticker in STOCKS else -0.05) * np.arange(60))
            disk.write(ticker, tf, pd.DataFrame(
                {"open": close, "high": close, "low": close, "close": close, "volume": 1.0}, index=index))
    tickers = STOCKS[:12] + ETFS[:3]
    (tmp_path / "manifest.json").write_text(json.dumps({
        "tickers": tickers, "etf_tickers": ETFS[:3], "tickers_meta": {t: {"market_cap_bil": 1} for t in tickers},
    }))
    assert compute_market_breadth(tmp_path)["up_ratio"] == 1.0
    assert build_market_proxy(tmp_path)["mean_return"].iloc[-1] == pytest.approx(0.01)
    assert _build_proxy_1h(tmp_path)["mean_return"].iloc[-1] == pytest.approx(0.01)


# ── 5. 안전 조치 ─────────────────────────────────────────────────────────────

def test_ETF_목록_조회에_실패하면_수집과_스캔을_합쳐_경고_1건이고_주식만_스캔(naver, tmp_path, caplog):
    naver.etf_down = True
    with caplog.at_level(logging.INFO):
        manifest, used = _collect(tmp_path)
    assert len(_etf_warnings(caplog)) == 1
    assert naver.etf_calls == 1
    assert manifest["etf_tickers"] == []
    assert used["breadth"] == used["regime"] == STOCKS

    with caplog.at_level(logging.INFO):  # 기록을 비우지 않고 이어서 센다
        result, seen = _scan(tmp_path)
    assert len(_etf_warnings(caplog)) == 1
    assert naver.etf_calls == 1
    assert result.universe_size == 116
    assert sorted(seen) == STOCKS


def test_ETF_목록_조회에_실패해도_스캔_명령은_정상_종료(naver, tmp_path):
    import cli

    naver.etf_down = True
    _collect(tmp_path)
    assert cli.main([
        "--market", "KOSPI", "--strategy", "strategy_seven_cfi", "--date", DAY,
        "--cache-root", str(tmp_path / ".cache"), "--format", "json",
    ]) == 0


def test_수집은_성공하고_스캔만_실패하면_스캔이_경고_1건을_남긴다(naver, tmp_path, caplog):
    _collect(tmp_path)
    naver.etf_down = True
    with caplog.at_level(logging.INFO):
        _scan(tmp_path)
    assert len(_etf_warnings(caplog)) == 1


# ── 4. 인버스 · 주식 신호 불변 ───────────────────────────────────────────────

class _Always:
    """모든 종목이 조건을 충족하는 전략."""

    timeframe = "1D"

    def __init__(self, name: str) -> None:
        self.name = name

    def scan(self, ctx, top_n):
        return [
            Candidate(
                ticker=t, name=ctx.names[t], strategy=self.name, signal_date=pd.Timestamp(DAY),
                score=500.0, entry_price=100.0, stop_loss=95.0, target_1=105.0, target_2=110.0,
            )
            for t in ctx.universe
        ][:top_n]


@pytest.mark.parametrize(
    "name", ["strategy_six_channel_grid", "strategy_six_channel_grid_w", "strategy_seven_cfi"])
def test_인버스_ETF는_전략6과_7_신호가_0건이다(naver, tmp_path, name):
    for item in naver.etfs[11:]:
        item["itemname"] = f"TIGER 지수{item['itemcode']} 인버스"
    _collect(tmp_path)
    result = ScanRunner(DataClient(), RunnerConfig(cache_root=tmp_path / ".cache", top_n=200)).run(
        [_Always(name)], target_date=DAY)
    tickers = {c.ticker for c in result.candidates_by_strategy[name]}
    assert result.errors == {}
    assert tickers and not tickers & set(ETFS)


def test_ETF를_함께_스캔해도_주식_신호와_가격이_그대로다():
    """전략 7 의 손절·목표는 후보 전체의 점수 분포를 쓰므로 ETF 와 섞이면 달라진다."""
    from strategies.strategy_seven_cfi import StrategySevenCfi
    from tests.test_strategy_seven_unit import reversal_close

    close = reversal_close()
    frames = {}
    for ticker, last_volume in (("000100", 600_000.0), ("400001", 900_000.0), ("400002", 1_500_000.0)):
        volume = np.full(len(close), 200_000.0)
        volume[-1] = last_volume
        frames[ticker] = make_df(close, volume)
    strategy = StrategySevenCfi()
    [alone] = strategy.scan(make_ctx({"000100": frames["000100"]}), 1)
    mixed = _scan_by_pool(strategy, make_ctx(frames), 1, frozenset({"400001", "400002"}))
    assert len(mixed) == 2  # 상위 개수도 주식과 ETF 를 따로 센다
    [stock] = [c for c in mixed if c.ticker == "000100"]
    assert (stock.score, stock.stop_loss, stock.target_1, stock.target_2) == (
        alone.score, alone.stop_loss, alone.target_1, alone.target_2)


def test_핵심_조합은_ETF_때문에_두_번_실행되지_않는다():
    strategy = _Always("strategy_core_r1")
    ctx = make_ctx({"000100": pd.DataFrame(), "400001": pd.DataFrame()})
    assert [c.ticker for c in _scan_by_pool(strategy, ctx, 20, frozenset({"400001"}))] == ["000100"]


class _Only(_Always):
    """정해진 종목만 조건을 충족하고, 전달받은 종목을 기록하는 전략."""

    def __init__(self, name: str, matches: list[str]) -> None:
        super().__init__(name)
        self.matches = matches
        self.seen: set[str] = set()

    def scan(self, ctx, top_n):
        self.seen |= set(ctx.universe)
        return [c for c in super().scan(ctx, 1_000) if c.ticker in self.matches][:top_n]


@pytest.mark.parametrize(("strict", "r1", "expected", "etf_scans"), [
    ([ETFS[20]], [], {"strict": [ETFS[20]], "r1": [], "r2": [STOCKS[1]]}, {"r1": False, "r2": False}),
    ([], [ETFS[21]], {"strict": [], "r1": [ETFS[21]], "r2": [STOCKS[1]]}, {"r1": True, "r2": False}),
    ([ETFS[20]], [STOCKS[0], ETFS[21]], {"strict": [ETFS[20]], "r1": [STOCKS[0]]}, {"r1": False}),
    ([STOCKS[0]], [STOCKS[1]], {"strict": [STOCKS[0]]}, {}),
], ids=["ETF만 충족", "완화 1단계도 ETF만", "완화 1단계에서 주식 발견", "주식 충족"])
def test_완화_전략은_주식_후보가_없을_때_ETF와_무관하게_실행된다(
    naver, tmp_path, strict, r1, expected, etf_scans,
):
    fallbacks = [_Only("r1", r1), _Only("r2", [STOCKS[1], ETFS[22]])]
    result = ScanRunner(DataClient(), RunnerConfig(
        judge_screen_path=_write_judge(tmp_path / "judge.json"),
    )).run([_Only("strict", strict)], target_date=DAY, fallbacks={"strict": fallbacks})
    assert result.errors == {}
    found = {name: [c.ticker for c in cands] for name, cands in result.candidates_by_strategy.items()}
    assert found == expected
    assert {f.name: bool(f.seen & set(ETFS)) for f in fallbacks if f.seen} == etf_scans


# ── 3. 표시 ──────────────────────────────────────────────────────────────────

def _payload(by_strategy: dict[str, list]):
    from core.decision.config import Priority, WeightConfig
    from output.signals_builder import build_signals_payload
    from tests.test_signals_builder import _multi_strategy_snapshot

    config = WeightConfig(priorities=[Priority("score", 100.0, "higher_better", "전략점수")])
    return build_signals_payload(_multi_strategy_snapshot(), by_strategy, weight_config=config)


def _candidate(ticker: str, score: float, **kwargs):
    from tests.test_signals_builder import _make_cand_for

    return _make_cand_for(ticker, score, **kwargs)


def test_서로_다른_지수_ETF_21개면_20개만_표시하고_주식은_밀어내지_않는다():
    etfs = [
        _candidate(f"E{i:03d}", 95.0 - i, product_type="ETF", name=f"KODEX 지수{i:02d}")
        for i in range(21)
    ]
    stocks = [_candidate(f"S{i:03d}", 40.0 + i) for i in range(20)]
    payload = _payload({
        "strategy_six_channel_grid": etfs[:11] + stocks, "strategy_seven_cfi": etfs[11:],
    })
    raw = [s for s in payload.signals if s.strategy.id != "all"]
    assert len([s for s in raw if s.pool == "ETN_ETF"]) == 20
    assert {s.ticker for s in raw if s.pool == "STOCK"} == {c.ticker for c in stocks}


def test_같은_지수_ETF는_순위가_높은_1개만_표시한다():
    payload = _payload({"strategy_six_channel_grid": [
        _candidate("069500", 60.0, product_type="ETF", name="KODEX 200"),
        _candidate("102110", 90.0, product_type="ETF", name="TIGER 200"),
    ]})
    assert {s.ticker for s in payload.signals} == {"102110"}


@pytest.mark.parametrize(("first", "second", "same"), [
    ("KODEX 200", "TIGER 코스피200", True),
    ("KODEX 200", "ACE KOSPI 200", True),
    ("KODEX 200", "KOSEF 200TR", True),
    ("KODEX 레버리지", "TIGER 200레버리지", True),
    ("KODEX 인버스", "RISE 200선물인버스", True),
    ("KODEX 코스닥150", "TIGER KOSDAQ150", True),
    ("KODEX 코스닥150레버리지", "TIGER 코스닥 150", True),
    ("KODEX 미국나스닥100TR", "TIGER 미국NASDAQ100", True),
    ("KODEX 미국S&P500(H)", "ACE S&P500", True),
    ("KODEX 200", "KODEX 코스피", False),
    ("KODEX 200", "TIGER 200 IT", False),
    ("KODEX 200", "KODEX 코스닥150", False),
    ("KODEX 200", "KODEX 인버스", False),
    ("KODEX 인버스", "KODEX 200선물인버스2X", False),
    ("KODEX 코스닥150", "KODEX 코스닥150선물인버스", False),
])
def test_지수_표기가_달라도_같은_지수면_1개만_표시한다(first, second, same):
    payload = _payload({"strategy_six_channel_grid": [
        _candidate("400001", 90.0, product_type="ETF", name=first),
        _candidate("400002", 60.0, product_type="ETF", name=second),
    ]})
    assert {s.ticker for s in payload.signals} == ({"400001"} if same else {"400001", "400002"})


# ── 4. 가상 계좌 ─────────────────────────────────────────────────────────────

def test_전략1_주식과_ETF_신호가_함께_나오면_주식만_주문한다():
    from core.paper_trading import ONE
    from tests.test_paper_trading import seeded, signal

    stock = dict(signal(1), pool="STOCK", product_type="STOCK")
    etf = dict(signal(2), pool="ETN_ETF", product_type="ETF")
    orders = seeded(stock, etf)["accounts"][ONE]["pending_orders"]
    assert [o["ticker"] for o in orders] == ["000001"]


# ── 6. 측정 ──────────────────────────────────────────────────────────────────

def test_모의_측정은_네트워크_없이_수집과_스캔을_끝낸다(tmp_path):
    from scripts.measure_intraday import run_mock

    with patch("requests.sessions.Session.request", side_effect=AssertionError("외부 호출 금지")), \
            patch("scripts.collect._update_dynamic_weights_status"):
        runs = run_mock(tmp_path, stocks=12, etfs=5)
    assert [r["label"] for r in runs] == ["캐시 없음", "캐시 있음"]
    assert all(r["scan_exit_code"] == 0 and r["requests"] > 0 for r in runs)
    assert all(r["etf_count"] == 5 and r["scanned_tickers"] == 17 for r in runs)


def test_모의_측정은_표본을_외삽하고_요청당_허용_평균을_낸다():
    from scripts import measure_intraday

    def fake_run(_workdir, stocks, etfs):
        n = stocks + etfs
        return [{"label": "캐시 없음", "requests": 3 + 4 * n, "compute_seconds": 10 + 0.1 * n, "scan_exit_code": 0}]

    with patch.object(measure_intraday, "run_mock", side_effect=fake_run) as run:
        [result] = measure_intraday.estimate_mock(100, 100, latency_ms=200)
    assert [call.args[1:] for call in run.call_args_list] == [(25, 25), (10, 10)]
    assert result["requests"] == 803
    assert result["compute_seconds"] == 30.0
    assert result["total_seconds"] == 190.6  # 30 + 803 × 0.2
    assert result["allowed_ms_per_request"] == 2204  # (1800 - 30) / 803
