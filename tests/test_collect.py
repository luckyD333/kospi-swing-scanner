"""
Task 1: scripts/collect.py — 수집 Job 테스트.

검증:
  - run_collect() 실행 후 manifest.json 생성
  - manifest에 market, collected_at, base_tfs 포함
  - parquet 파일이 {cache_root}/1D/ 에 생성
"""
from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest

from core.store.ticker_info import read_ticker_list


@pytest.fixture(autouse=True)
def _prevent_vkospi_network_call(monkeypatch):
    """run_collect 단위 테스트는 Stockplus 실제 네트워크를 호출하지 않는다."""
    monkeypatch.setattr("scripts.collect._fetch_v_kospi", lambda _target_date: None)
    monkeypatch.setattr("scripts.collect._fetch_market_phase", lambda _target_date: None)
    monkeypatch.setattr("scripts.collect._fetch_kospi_close", lambda _target_date: None)
    # DataClient와 별도로 실행되는 지수 조회도 외부 네트워크에서 격리한다.
    monkeypatch.setattr("scripts.collect._fetch_market_indices", lambda _target_date: {})
    ticker = MagicMock()
    ticker.return_value.history.return_value = pd.DataFrame()
    monkeypatch.setattr("yfinance.Ticker", ticker)


@pytest.fixture(autouse=True)
def _run_in_tmp_path(monkeypatch, tmp_path):
    """run_collect 는 현재 폴더 기준 data/market_snapshot.json 에 쓰므로 임시 폴더에서 실행한다."""
    monkeypatch.chdir(tmp_path)


def _make_mock_client(tickers=("005930", "000660"), with_fundamentals=True):
    client = MagicMock()
    client.get_tickers.return_value = list(tickers)
    client.get_ticker_name.side_effect = lambda t: f"종목{t}"
    caps = {t: 5_000 * 1e8 for t in tickers}
    cap_df = pd.DataFrame(
        {t: {"시가총액": caps[t], "종목명": f"종목{t}"} for t in tickers}
    ).T
    client.get_market_cap.return_value = cap_df
    idx = pd.date_range("2026-01-01", periods=120, freq="B")
    ohlcv = pd.DataFrame(
        {
            "open": [100.0] * 120,
            "high": [101.0] * 120,
            "low": [99.0] * 120,
            "close": [100.0] * 120,
            "volume": [1_000_000] * 120,
        },
        index=idx,
    )
    client.get_ohlcv.return_value = ohlcv
    if with_fundamentals:
        funda = {}
        for i, t in enumerate(tickers):
            funda[t] = {
                "per": 33.59 + i,
                "roe": 10.85 + i,
                "foreign_pct": 49.27 + i,
                "naver_url": f"https://finance.naver.com/item/main.naver?code={t}",
            }
        client.get_fundamentals.return_value = pd.DataFrame(funda).T
    else:
        client.get_fundamentals.return_value = pd.DataFrame(
            columns=["per", "roe", "foreign_pct", "naver_url"]
        )
    return client


def test_collect_defaults_to_200_stocks_and_100_etfs():
    from scripts.collect import CollectConfig

    cfg = CollectConfig()
    assert cfg.max_universe_size == 200
    assert cfg.max_etf_size == 100


def test_collect_keeps_enough_daily_history_for_fng(tmp_path):
    """짧은 scan lookback을 요청해도 1D 이력은 760일(주봉 S6 80주분) 확보한다."""
    from scripts.collect import CollectConfig, run_collect

    cache = MagicMock()
    cache.get_or_fetch.return_value = pd.DataFrame()
    cfg = CollectConfig(
        cache_root=tmp_path / ".cache",
        max_universe_size=2,
        base_tfs=["1D"],
        lookback_days=60,
        include_etf=False,
        min_market_cap_bil=0.0,
        max_market_cap_bil=999999.0,
    )

    with patch(
        "scripts.collect.DataClient", return_value=_make_mock_client()
    ), patch("scripts.collect.OhlcvCache", return_value=cache), patch(
        "scripts.collect._update_dynamic_weights_status"
    ), patch("scripts.collect._fetch_market_indices", return_value={}), patch(
        "scripts.collect._fetch_vix_history", return_value=None
    ):
        run_collect(cfg, target_date="20260430")

    daily_starts = {
        call.args[1]
        for call in cache.get_or_fetch.call_args_list
        if call.kwargs["timeframe"] == "1D"
    }
    assert daily_starts == {"20240331"}


def test_market_state_tickers_exclude_etf_and_etn():
    """시장 상태 계산 목록에서는 ETF/ETN 전체 명단을 제외한다."""
    from scripts.collect import _market_state_tickers

    client = MagicMock()
    client.get_etf_list.return_value = {"069500", "700001"}

    result = _market_state_tickers(
        client,
        "20260715",
        ["005930", "069500", "700001", "000660"],
    )

    assert result == ["005930", "000660"]


def test_market_state_tickers_fail_closed_without_product_list():
    """상품 분류 명단이 없으면 혼합 proxy를 만들지 않는다."""
    from scripts.collect import _market_state_tickers

    client = MagicMock()
    client.get_etf_list.return_value = set()

    assert _market_state_tickers(client, "20260715", ["005930"]) is None


def test_collect_writes_vkospi_as_separate_snapshot_field(tmp_path, monkeypatch):
    """V-KOSPI는 market_indices나 F&G에 합치지 않고 별도 필드로 저장한다."""
    from scripts.collect import CollectConfig, run_collect

    monkeypatch.chdir(tmp_path)
    payload = {
        "value": 35.2,
        "change_pct": 2.1,
        "asof": "2026-04-30",
        "percentile_90d": 88.9,
        "status": "informational",
    }
    cfg = CollectConfig(
        cache_root=tmp_path / ".cache",
        max_universe_size=10,
        base_tfs=["1D"],
        include_etf=False,
        min_market_cap_bil=0.0,
        max_market_cap_bil=999999.0,
    )
    with patch("scripts.collect.DataClient", return_value=_make_mock_client()), patch(
        "scripts.collect._fetch_market_indices", return_value={}
    ), patch("scripts.collect._fetch_vix_history", return_value=None), patch(
        "scripts.collect._fetch_v_kospi", return_value=payload
    ):
        run_collect(cfg, target_date="20260430")

    snapshot = json.loads((tmp_path / "data" / "market_snapshot.json").read_text())
    assert snapshot["v_kospi"] == payload
    assert "v_kospi" not in snapshot["market_indices"]


def test_collect_creates_manifest(tmp_path):
    from scripts.collect import CollectConfig, run_collect

    cfg = CollectConfig(
        market="KOSPI",
        cache_root=tmp_path / ".cache",
        max_universe_size=10,
        base_tfs=["1D"],
        lookback_days=60,
        min_market_cap_bil=0.0,
        max_market_cap_bil=999999.0,
    )
    with patch("scripts.collect.DataClient", return_value=_make_mock_client()):
        run_collect(cfg, target_date="20260430")

    manifest = tmp_path / ".cache" / "manifest.json"
    assert manifest.exists()
    data = json.loads(manifest.read_text())
    assert data["market"] == "KOSPI"
    assert "collected_at" in data
    assert "1D" in data["base_tfs"]


def test_collect_creates_parquet_files(tmp_path):
    from scripts.collect import CollectConfig, run_collect

    cfg = CollectConfig(
        market="KOSPI",
        cache_root=tmp_path / ".cache",
        max_universe_size=10,
        base_tfs=["1D"],
        lookback_days=60,
        min_market_cap_bil=0.0,
        max_market_cap_bil=999999.0,
    )
    with patch("scripts.collect.DataClient", return_value=_make_mock_client()):
        run_collect(cfg, target_date="20260430")

    parquet_dir = tmp_path / ".cache" / "1D"
    assert parquet_dir.exists()
    parquet_files = list(parquet_dir.glob("*.parquet"))
    assert len(parquet_files) == 2  # 005930, 000660


def test_collect_refreshes_only_today_daily_bar(tmp_path):
    """오늘 수집의 1D만 마지막 봉 갱신을 요청하고 1m는 기존 증분 방식을 쓴다."""
    from datetime import datetime

    from scripts.collect import CollectConfig, run_collect

    cache = MagicMock()
    cache.get_or_fetch.return_value = pd.DataFrame()
    cfg = CollectConfig(
        market="KOSPI",
        cache_root=tmp_path / ".cache",
        max_universe_size=1,
        base_tfs=["1D", "1m"],
        lookback_days=60,
        min_market_cap_bil=0.0,
        max_market_cap_bil=999999.0,
    )

    with patch(
        "scripts.collect.DataClient",
        return_value=_make_mock_client(tickers=("005930",)),
    ), patch("scripts.collect.OhlcvCache", return_value=cache), patch(
        "scripts.collect._update_dynamic_weights_status"
    ), patch("scripts.collect._fetch_market_indices", return_value={}), patch(
        "scripts.collect._fetch_vix_history", return_value=None
    ):
        run_collect(cfg, target_date=datetime.now().strftime("%Y%m%d"))

    calls_by_timeframe = {
        call.kwargs["timeframe"]: call.kwargs for call in cache.get_or_fetch.call_args_list
    }
    assert calls_by_timeframe["1D"]["refresh_last_bar"] is True
    assert calls_by_timeframe["1m"]["refresh_last_bar"] is False


def test_collect_excludes_ineligible_etf_from_cache_and_manifest(tmp_path):
    """저변동/커버드콜 ETF는 수집 대상에서 제외."""
    from scripts.collect import CollectConfig, run_collect

    idx = pd.date_range("2026-01-01", periods=30, freq="B")
    stock_df = pd.DataFrame(
        {
            "open": [100.0] * 30,
            "high": [101.0] * 30,
            "low": [99.0] * 30,
            "close": [100.0] * 30,
            "volume": [1_000_000] * 30,
        },
        index=idx,
    )
    high_vol_etf_df = stock_df.copy()
    high_vol_etf_df["close"] = [100.0 if i % 2 == 0 else 102.0 for i in range(30)]
    low_vol_etf_df = stock_df.copy()
    low_vol_etf_df["close"] = [100.0] * 30
    covered_call_etf_df = high_vol_etf_df.copy()

    client = MagicMock()
    client.get_tickers.side_effect = (
        lambda market, target_date: ["069500", "486290", "123456"]
        if market == "ETF"
        else ["005930"]
    )
    client.get_ticker_name.side_effect = lambda t: {
        "486290": "TIGER 미국나스닥100타겟데일리커버드콜",
    }.get(t, f"종목{t}")
    client.get_etf_list.return_value = {"069500", "486290", "123456"}
    client.get_market_cap.return_value = pd.DataFrame(
        {"005930": {"시가총액": 5_000 * 1e8, "종목명": "종목005930"}}
    ).T
    client.get_fundamentals.return_value = pd.DataFrame(
        columns=["per", "roe", "foreign_pct", "naver_url"]
    )
    client.get_ohlcv.side_effect = lambda ticker, start, end, timeframe="1D": {
        "005930": stock_df,
        "069500": high_vol_etf_df,
        "486290": covered_call_etf_df,
        "123456": low_vol_etf_df,
    }[ticker]

    cfg = CollectConfig(
        market="KOSPI",
        cache_root=tmp_path / ".cache",
        max_universe_size=10,
        base_tfs=["1D"],
        lookback_days=60,
        min_market_cap_bil=0.0,
        max_market_cap_bil=999999.0,
        min_etf_volatility_pct=0.5,
    )
    with patch("scripts.collect.DataClient", return_value=client), \
            patch("scripts.collect._update_dynamic_weights_status"), \
            patch("scripts.collect._fetch_market_indices", return_value={}), \
            patch("scripts.collect._fetch_vix_history", return_value=None):
        run_collect(cfg, target_date="20260430")

    manifest = json.loads((tmp_path / ".cache" / "manifest.json").read_text())
    assert manifest["etf_tickers"] == ["069500"]
    assert "486290" not in manifest["tickers"]
    assert "123456" not in manifest["tickers"]
    assert (tmp_path / ".cache" / "1D" / "069500.parquet").exists()
    assert not (tmp_path / ".cache" / "1D" / "486290.parquet").exists()
    assert not (tmp_path / ".cache" / "1D" / "123456.parquet").exists()


def test_collect_tf_to_base_mapping():
    """--timeframes 1D 1W 1h → base_tfs = ["1D", "1m"]."""
    from scripts.collect import _TF_TO_BASE

    assert _TF_TO_BASE["1D"] == "1D"
    assert _TF_TO_BASE["1W"] == "1D"
    assert _TF_TO_BASE["1h"] == "1m"


def test_manifest_includes_tickers_meta(tmp_path):
    """수집 manifest에 tickers_meta dict가 포함되고 row_count/last_date가 정확한지."""
    from scripts.collect import CollectConfig, run_collect

    cfg = CollectConfig(
        market="KOSPI",
        cache_root=tmp_path / ".cache",
        max_universe_size=10,
        base_tfs=["1D"],
        lookback_days=60,
        min_market_cap_bil=0.0,
        max_market_cap_bil=999999.0,
    )
    with patch("scripts.collect.DataClient", return_value=_make_mock_client()):
        run_collect(cfg, target_date="20260430")

    manifest = tmp_path / ".cache" / "manifest.json"
    data = json.loads(manifest.read_text())

    assert "tickers_meta" in data
    assert isinstance(data["tickers_meta"], dict)
    assert "summary" in data
    assert "total_tickers" in data["summary"]
    assert "duration_sec" in data["summary"]

    # 각 ticker의 메타 검증
    for meta in data["tickers_meta"].values():
        assert "row_count_1D" in meta
        assert "last_date_1D" in meta
        assert "base_tfs" in meta
        assert "1D" in meta["base_tfs"]
        assert meta["row_count_1D"] > 0
        assert len(meta["last_date_1D"]) == 10  # YYYY-MM-DD


def test_build_tickers_metadata_skips_empty(tmp_path):
    """빈 DataFrame이 반환되는 ticker는 tickers_meta에서 제외되는지."""
    from core.cache.ohlcv_disk import OhlcvDiskCache
    from scripts.collect import _build_tickers_metadata

    cache = OhlcvDiskCache(tmp_path / ".cache")

    # 한 ticker는 1D 데이터 있음, 한 ticker는 없음
    ticker1 = "005930"
    ticker2 = "000660"

    # ticker1에만 데이터 쓰기
    idx = pd.date_range("2026-01-01", periods=10, freq="B")
    df1 = pd.DataFrame(
        {
            "open": [100.0] * 10,
            "high": [101.0] * 10,
            "low": [99.0] * 10,
            "close": [100.0] * 10,
            "volume": [1_000_000] * 10,
        },
        index=idx,
    )
    cache.write(ticker1, "1D", df1)

    meta = _build_tickers_metadata(cache, [ticker1, ticker2], ["1D"])

    assert ticker1 in meta
    assert ticker2 not in meta
    assert meta[ticker1]["row_count_1D"] == 10


def test_build_tickers_metadata_handles_missing_parquet(tmp_path):
    """parquet 파일이 없는 (ticker, tf) 조합은 skip하는지."""
    from core.cache.ohlcv_disk import OhlcvDiskCache
    from scripts.collect import _build_tickers_metadata

    cache = OhlcvDiskCache(tmp_path / ".cache")
    meta = _build_tickers_metadata(cache, ["005930"], ["1D"])

    # 데이터 없으므로 빈 dict
    assert meta == {}


def test_manifest_includes_fundamentals_in_tickers_meta(tmp_path):
    """수집 manifest의 tickers_meta에 per/roe/foreign_pct/naver_url 포함 (UI 인덱스용)."""
    from scripts.collect import CollectConfig, run_collect

    cfg = CollectConfig(
        market="KOSPI",
        cache_root=tmp_path / ".cache",
        max_universe_size=10,
        base_tfs=["1D"],
        lookback_days=60,
        min_market_cap_bil=0.0,
        max_market_cap_bil=999999.0,
    )
    with patch("scripts.collect.DataClient", return_value=_make_mock_client()):
        run_collect(cfg, target_date="20260430")

    data = json.loads((tmp_path / ".cache" / "manifest.json").read_text())
    meta = data["tickers_meta"]

    # 005930 (삼성전자 mock)
    assert "005930" in meta
    assert meta["005930"]["per"] == 33.59
    assert meta["005930"]["roe"] == 10.85
    assert meta["005930"]["foreign_pct"] == 49.27
    assert meta["005930"]["naver_url"] == \
        "https://finance.naver.com/item/main.naver?code=005930"


def test_manifest_naver_url_present_even_without_fundamentals(tmp_path):
    """get_fundamentals가 빈 DataFrame이어도 naver_url은 ticker 기반으로 항상 채움."""
    from scripts.collect import CollectConfig, run_collect

    cfg = CollectConfig(
        market="KOSPI",
        cache_root=tmp_path / ".cache",
        max_universe_size=10,
        base_tfs=["1D"],
        lookback_days=60,
        min_market_cap_bil=0.0,
        max_market_cap_bil=999999.0,
    )
    with patch("scripts.collect.DataClient",
               return_value=_make_mock_client(with_fundamentals=False)):
        run_collect(cfg, target_date="20260430")

    data = json.loads((tmp_path / ".cache" / "manifest.json").read_text())
    meta = data["tickers_meta"]
    for ticker, m in meta.items():
        assert m["naver_url"] == \
            f"https://finance.naver.com/item/main.naver?code={ticker}"
        # 결측은 None (JSON null)
        assert m["per"] is None
        assert m["roe"] is None
        assert m["foreign_pct"] is None


def test_collect_force_refetch_replaces_existing_parquet(tmp_path):
    """--force-refetch: 기존 parquet 무시하고 새 fetch 결과로 덮어씀."""
    from core.cache.ohlcv_disk import OhlcvDiskCache
    from scripts.collect import CollectConfig, run_collect

    cache_root = tmp_path / ".cache"
    # 1) 기존 parquet 시뮬레이션 — 옛 schema (foreign_rate 없음)
    disk = OhlcvDiskCache(cache_root)
    old_df = pd.DataFrame(
        {"open": [50.0]*10, "high": [51.0]*10, "low": [49.0]*10,
         "close": [50.0]*10, "volume": [500]*10},
        index=pd.date_range("2025-01-01", periods=10, freq="B"),
    )
    disk.write("005930", "1D", old_df)
    assert disk.has_cache("005930", "1D")

    # 2) force_refetch=True 로 수집 → 기존 옛 데이터 사라지고 mock 의 새 데이터로 교체
    cfg = CollectConfig(
        market="KOSPI",
        cache_root=cache_root,
        max_universe_size=10,
        base_tfs=["1D"],
        lookback_days=60,
        min_market_cap_bil=0.0,
        max_market_cap_bil=999999.0,
        force_refetch=True,
    )
    with patch("scripts.collect.DataClient", return_value=_make_mock_client()):
        run_collect(cfg, target_date="20260430")

    # 새 fetch 결과 (mock: 120 rows, 2026 인덱스) 로 교체
    new_df = disk.read("005930", "1D")
    assert len(new_df) == 120  # mock 데이터
    # 옛 2025-01-01 인덱스는 사라짐
    assert pd.Timestamp("2025-01-01") not in new_df.index


def test_collect_default_no_force_refetch_preserves_existing(tmp_path):
    """default(force_refetch=False): 기존 parquet 유지 (incremental gap fetch)."""
    from core.cache.ohlcv_disk import OhlcvDiskCache
    from scripts.collect import CollectConfig, run_collect

    cache_root = tmp_path / ".cache"
    disk = OhlcvDiskCache(cache_root)
    old_idx = pd.date_range("2025-12-01", periods=10, freq="B")
    old_df = pd.DataFrame(
        {"open": [50.0]*10, "high": [51.0]*10, "low": [49.0]*10,
         "close": [50.0]*10, "volume": [500]*10},
        index=old_idx,
    )
    disk.write("005930", "1D", old_df)

    cfg = CollectConfig(
        market="KOSPI", cache_root=cache_root, max_universe_size=10,
        base_tfs=["1D"], lookback_days=60,
        min_market_cap_bil=0.0, max_market_cap_bil=999999.0,
        force_refetch=False,  # default
    )
    with patch("scripts.collect.DataClient", return_value=_make_mock_client()):
        run_collect(cfg, target_date="20260430")

    merged = disk.read("005930", "1D")
    # 옛 2025-12 인덱스 보존 + 새 데이터 union
    assert pd.Timestamp("2025-12-01") in merged.index


def test_manifest_summary_fields(tmp_path):
    """summary dict에 total_tickers, duration_sec가 포함되는지."""
    from scripts.collect import CollectConfig, run_collect

    cfg = CollectConfig(
        market="KOSPI",
        cache_root=tmp_path / ".cache",
        max_universe_size=10,
        base_tfs=["1D"],
        lookback_days=60,
        min_market_cap_bil=0.0,
        max_market_cap_bil=999999.0,
    )
    with patch("scripts.collect.DataClient", return_value=_make_mock_client()):
        run_collect(cfg, target_date="20260430")

    manifest = tmp_path / ".cache" / "manifest.json"
    data = json.loads(manifest.read_text())

    assert "summary" in data
    assert "total_tickers" in data["summary"]
    assert "duration_sec" in data["summary"]
    assert data["summary"]["total_tickers"] >= 0


def _write_parquet(path, index, closes):
    df = pd.DataFrame(
        {"open": closes, "high": closes, "low": closes, "close": closes, "volume": [1_000] * len(closes)},
        index=index,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path)


def test_extract_ohlcv_latest_skips_minute_close_for_previous_day(tmp_path, monkeypatch):
    """1m 마지막 바가 전일이면 minute_close를 설정하지 않아야 한다."""
    from scripts.collect import _extract_ohlcv_latest

    ticker = "005930"
    yesterday = pd.Timestamp.now().date() - pd.Timedelta(days=1)

    _write_parquet(
        tmp_path / "1D" / f"{ticker}.parquet",
        pd.date_range("2026-01-01", periods=10, freq="B"),
        [100.0] * 10,
    )
    _write_parquet(
        tmp_path / "1m" / f"{ticker}.parquet",
        pd.date_range(f"{yesterday} 09:00", periods=5, freq="1min"),
        [98.0] * 5,
    )

    result = _extract_ohlcv_latest(str(tmp_path), {ticker: {}})
    assert "minute_close" not in result[ticker]


def test_collect_writes_vix_history_parquet(tmp_path):
    """yfinance ^VIX 90일+ close history가 .cache/macro/vix.parquet 로 저장된다.

    fear/greed 컴포지트의 Volatility 컴포넌트 입력 (90일 percentile rank).
    """
    from scripts.collect import CollectConfig, run_collect

    mock_hist = pd.DataFrame(
        {"Close": [15.0 + i * 0.1 for i in range(120)]},
        index=pd.date_range("2026-01-01", periods=120, freq="B"),
    )
    mock_yf_ticker = MagicMock()
    mock_yf_ticker.history.return_value = mock_hist

    cfg = CollectConfig(
        market="KOSPI",
        cache_root=tmp_path / ".cache",
        max_universe_size=10,
        base_tfs=["1D"],
        lookback_days=60,
        min_market_cap_bil=0.0,
        max_market_cap_bil=999999.0,
    )
    with patch("scripts.collect.DataClient", return_value=_make_mock_client()), \
            patch("yfinance.Ticker", return_value=mock_yf_ticker):
        run_collect(cfg, target_date="20260430")

    vix_path = tmp_path / ".cache" / "macro" / "vix.parquet"
    assert vix_path.exists(), f"VIX history parquet 부재: {vix_path}"
    df = pd.read_parquet(vix_path)
    assert len(df) >= 90, f"VIX history 90일 미만: {len(df)} rows"
    assert "close" in df.columns


def test_extract_ohlcv_latest_sets_minute_close_for_today(tmp_path):
    """1m 마지막 바가 오늘이면 minute_close를 설정해야 한다."""
    from scripts.collect import _extract_ohlcv_latest

    ticker = "005930"
    today = pd.Timestamp.now().date()

    _write_parquet(
        tmp_path / "1D" / f"{ticker}.parquet",
        pd.date_range("2026-01-01", periods=10, freq="B"),
        [100.0] * 10,
    )
    _write_parquet(
        tmp_path / "1m" / f"{ticker}.parquet",
        pd.date_range(f"{today} 10:00", periods=3, freq="1min"),
        [105.0, 106.0, 107.0],
    )

    result = _extract_ohlcv_latest(str(tmp_path), {ticker: {}})
    assert result[ticker]["minute_close"] == 107.0


def test_rsi_by_tf_computed_even_when_last_idx_is_not_today(tmp_path):
    """1m 마지막 바가 전일이어도 1h RSI가 None이 아니어야 한다.

    1h RSI(14기간)는 최소 15봉 필요 = 900분 이상의 1m 데이터.
    여러 날에 걸쳐 데이터를 생성해 리샘플 후 1h 봉 15개 이상 확보.
    """
    from scripts.collect import _extract_ohlcv_latest

    ticker = "005930"
    # 20거래일치 1m 데이터: 1일 390분(09:00~15:30) × 20일 = 7800봉 → 1h 130봉
    base = pd.Timestamp("2026-04-01 09:00")
    minute_idx = pd.date_range(base, periods=7800, freq="1min")
    closes = [100.0 + i * 0.01 for i in range(7800)]
    _write_parquet(tmp_path / "1m" / f"{ticker}.parquet", minute_idx, closes)
    _write_parquet(
        tmp_path / "1D" / f"{ticker}.parquet",
        pd.date_range("2026-01-01", periods=30, freq="B"),
        [100.0 + i * 0.1 for i in range(30)],
    )

    result = _extract_ohlcv_latest(str(tmp_path), {ticker: {}})

    # minute_close는 today가 아니므로 없어야 함
    assert "minute_close" not in result[ticker]
    # 1h RSI는 전일 데이터로도 계산되어야 함 (None이 아님)
    rsi = result[ticker]["rsi_by_tf"]
    assert rsi.get("1h") is not None, "전일 1m 데이터로도 1h RSI 계산되어야 함"


def test_rsi_by_tf_는_주봉_RSI도_채운다(tmp_path):
    """주봉 전략용 RSI(1W)가 일봉 parquet 리샘플로 계산돼야 한다.

    주봉 RSI(14)는 15봉 이상 필요 = 거래일 75일 이상.
    """
    from scripts.collect import _extract_ohlcv_latest

    ticker = "005930"
    _write_parquet(
        tmp_path / "1D" / f"{ticker}.parquet",
        pd.date_range("2026-01-01", periods=120, freq="B"),
        [100.0 + i * 0.3 for i in range(120)],
    )

    rsi = _extract_ohlcv_latest(str(tmp_path), {ticker: {}})[ticker]["rsi_by_tf"]

    assert rsi.get("1W") is not None, "일봉 120봉이면 주봉 RSI가 계산되어야 함"
    assert 0.0 <= rsi["1W"] <= 100.0


def test_rsi_by_tf_는_주봉_봉수가_모자라면_1W를_None으로_명시한다(tmp_path):
    """주봉 15봉 미만이면 키는 있고 값만 None — UI 가 키 부재와 값 부재를 구분하지 않도록."""
    from scripts.collect import _extract_ohlcv_latest

    ticker = "005930"
    _write_parquet(
        tmp_path / "1D" / f"{ticker}.parquet",
        pd.date_range("2026-01-01", periods=20, freq="B"),  # 주봉 4봉
        [100.0] * 20,
    )

    rsi = _extract_ohlcv_latest(str(tmp_path), {ticker: {}})[ticker]["rsi_by_tf"]

    assert "1W" in rsi
    assert rsi["1W"] is None


def test_realized_volatility_pct_는_최근_120봉_창으로_고정된다():
    """일봉 이력이 2년으로 늘어도 변동성 측정은 최근 _VOLATILITY_WINDOW_BARS 봉만 본다."""
    from scripts.collect import _realized_volatility_pct

    # 앞 80봉은 ±5% 급등락, 뒤 120봉은 +0.1% 로 평탄
    volatile = [100.0 * (1.05 if i % 2 == 0 else 0.95) for i in range(80)]
    calm = [100.0 * (1.001 ** i) for i in range(120)]
    closes = volatile + calm
    df = pd.DataFrame(
        {"close": closes},
        index=pd.date_range("2024-01-01", periods=len(closes), freq="B"),
    )

    assert _realized_volatility_pct(df) < 0.5


def test_collect_writes_market_phase_as_separate_snapshot_field(tmp_path, monkeypatch):
    """KOSPI 장세 페이로드는 market_snapshot.json 의 별도 필드로 저장한다."""
    from scripts.collect import CollectConfig, run_collect

    monkeypatch.chdir(tmp_path)
    payload = {
        "asof": "2026-04-30",
        "cycle": {"label": "하락", "days": 30, "progress": "중간"},
        "stage": {"label": "지속하락장", "days": 9, "progress": "초입"},
        "signals": [],
        "status": "informational",
    }
    cfg = CollectConfig(
        cache_root=tmp_path / ".cache",
        max_universe_size=10,
        base_tfs=["1D"],
        include_etf=False,
        min_market_cap_bil=0.0,
        max_market_cap_bil=999999.0,
    )
    with patch("scripts.collect.DataClient", return_value=_make_mock_client()), patch(
        "scripts.collect._fetch_market_indices", return_value={}
    ), patch("scripts.collect._fetch_vix_history", return_value=None), patch(
        "scripts.collect._fetch_market_phase", return_value=payload
    ):
        run_collect(cfg, target_date="20260430")

    snapshot = json.loads((tmp_path / "data" / "market_snapshot.json").read_text())
    assert snapshot["market_phase"] == payload


@pytest.mark.parametrize(
    ("last_bar", "target_date", "index_asof", "expected"),
    [
        pytest.param("2026-04-29", "20260430", "2026-04-30", "2026-04-29", id="장중-1D-미갱신"),
        pytest.param("2026-04-30", "20260501", "2026-04-30", "2026-04-30", id="공휴일"),
        pytest.param("2026-04-30", "20260430", None, "2026-04-30", id="장마감-지수조회실패"),
        pytest.param("2026-04-30", "20260428", "2026-04-28", "2026-04-28", id="과거날짜-수집"),
    ],
)
def test_collect_fear_greed_uses_last_stock_daily_bar(
    tmp_path, monkeypatch, last_bar, target_date, index_asof, expected,
):
    """F&G 기준일은 지수 날짜와 관계없이 target_date 이하인 종목 일봉의 마지막 날짜다."""
    from scripts.collect import CollectConfig, run_collect

    monkeypatch.chdir(tmp_path)
    cache_root = tmp_path / ".cache"
    tickers = [f"{i:06d}" for i in range(1, 13)]
    rng = np.random.default_rng(1)
    index = pd.bdate_range(end=last_bar, periods=150)
    for ticker in tickers:
        _write_parquet(
            cache_root / "1D" / f"{ticker}.parquet", index,
            list(1000 * (1 + rng.normal(0, 0.012, len(index))).cumprod()),
        )
    client = _make_mock_client(tickers)
    client.get_etf_list.return_value = ["069500"]
    cfg = CollectConfig(
        cache_root=cache_root,
        max_universe_size=20,
        base_tfs=["1h"],
        include_etf=False,
        min_market_cap_bil=0.0,
        max_market_cap_bil=999999.0,
    )
    with patch("scripts.collect.DataClient", return_value=client), patch(
        "scripts.collect._fetch_market_indices", return_value={}
    ), patch("scripts.collect._fetch_vix_history", return_value=None), patch(
        "scripts.collect._fetch_market_phase",
        return_value={"asof": index_asof} if index_asof else None,
    ), patch(
        "scripts.collect._fetch_kospi_close",
        return_value=pd.Series(
            np.linspace(2000, 3000, 450), index=pd.bdate_range(end=index_asof, periods=450),
        ) if index_asof else None,
    ), patch("core.decision.market_breadth.compute_market_breadth", return_value={}):
        run_collect(cfg, target_date=target_date)

    snapshot = json.loads((tmp_path / "data" / "market_snapshot.json").read_text())
    assert snapshot["fear_greed"] is not None
    assert snapshot["fear_greed"]["history"][-1]["date"] == expected
    # 지수 조회에 실패해도 trend 만 빠지고 F&G 는 표시한다.
    assert ("trend" in snapshot["fear_greed"]["components"]) == (index_asof is not None)


def test_판정_전체를_수집하고_계좌_종목은_시세만_추가한다(tmp_path, monkeypatch):
    from scripts.collect import CollectConfig, run_collect

    monkeypatch.chdir(tmp_path)
    data = tmp_path / "data"
    data.mkdir()
    screen = data / "judge_screen.json"
    monkeypatch.setenv("JUDGE_SCREEN_PATH", str(screen))
    screen.write_text(json.dumps({
        "generated_at": "2026-04-30T16:15:00+09:00",
        "stocks": [{"code": "005930"}], "failed": [{"code": "000660"}],
    }))
    (data / "paper_trading.json").write_text(json.dumps({
        "accounts": {"a": {"positions": [{"ticker": "111110"}], "pending_orders": []}},
    }))
    (data / "plan_ledger.json").write_text(json.dumps({"active": [{"code": "222220"}, {"code": "005930"}]}))
    client = _make_mock_client()
    client.get_tickers.return_value = ["069500"]
    cfg = CollectConfig(market="ALL", max_universe_size=1, base_tfs=["1D"], min_etf_volatility_pct=0)
    with patch("scripts.collect.DataClient", return_value=client):
        run_collect(cfg, target_date="20260430")
    manifest = json.loads((cfg.cache_root / "manifest.json").read_text())
    assert manifest["tickers"] == ["005930", "000660"]
    assert "111110" in manifest["tickers_meta"]
    assert "222220" in manifest["tickers_meta"], "계획 원장에서 진행 중인 종목"
    # 주식 목록은 판정 파일만 쓰고, ETF 는 별도로 고른다.
    assert manifest["include_etf"]
    assert manifest["etf_tickers"] == ["069500"]
    client.get_tickers.assert_called_once_with("ETF", "20260430")
    assert read_ticker_list(data / "sigbora.sqlite3") == [
        {"code": "005930", "name": "005930", "market": None, "type": "stock"},
        {"code": "000660", "name": "000660", "market": None, "type": "stock"},
        {"code": "069500", "name": "종목069500", "market": "KOSPI", "type": "etf"},
    ]


def test_종목_목록_DB_저장이_실패해도_수집을_끝낸다(tmp_path, monkeypatch, caplog):
    from scripts.collect import CollectConfig, run_collect

    screen = tmp_path / "judge_screen.json"
    monkeypatch.setenv("JUDGE_SCREEN_PATH", str(screen))
    screen.write_text(json.dumps({
        "generated_at": "2026-04-30T16:15:00+09:00",
        "stocks": [{"code": "005930", "name": "삼성전자", "market": "KOSPI"}], "failed": [],
    }))
    monkeypatch.setenv("SIGBORA_DB_PATH", str(tmp_path))  # 폴더라서 DB 로 열 수 없다
    client = _make_mock_client()
    client.get_tickers.return_value = ["069500"]
    cfg = CollectConfig(market="ALL", base_tfs=["1D"], min_etf_volatility_pct=0)
    with patch("scripts.collect.DataClient", return_value=client):
        run_collect(cfg, target_date="20260430")
    assert "종목 목록 DB 저장 실패" in caplog.text
    assert json.loads((cfg.cache_root / "manifest.json").read_text())["etf_tickers"] == ["069500"]
    assert (tmp_path / "data" / "market_snapshot.json").exists()
