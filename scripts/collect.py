"""
scripts/collect.py — OHLCV 데이터 수집 Job.

사용:
    python scripts/collect.py --market ALL --max-etf 100 \\
        --cache-root .cache --timeframes 1D 1W 1h

TF 매핑: 1D/1W → base_tf=1D, 1h/2h/4h → base_tf=1m
수집된 데이터는 {cache_root}/{base_tf}/{ticker}.parquet 에 증분 저장.
"""
from __future__ import annotations

import argparse
import json
import logging
import pathlib
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

# 프로젝트 루트를 sys.path에 추가 (scripts/ 하위에서 직접 실행 지원)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.cache.ohlcv_disk import OhlcvDiskCache
from core.cache.universe_cache import UniverseCache
from core.data_fetch import DataClient, OhlcvCache
from core.data_sources.base import EtfListUnavailable
from core.data_sources.naver import naver_detail_url
from core.dates import latest_business_day
from core.decision.product_type import is_swing_ineligible_product_name
from core.judge_screen_file import load_judge_screen
from core.paper_trading import account_tickers
from core.plan_ledger import active_tickers
from core.universe import UniverseFilter, build_universe, from_judge_screen
from output.snapshot_builder import KST, build_market_snapshot

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

# TF별 최소 재수집 주기 (--smart-skip 용)
_TF_MIN_INTERVAL: dict[str, timedelta] = {
    "1m":  timedelta(minutes=1),
    "1h":  timedelta(hours=1),
    "2h":  timedelta(hours=2),
    "4h":  timedelta(hours=4),
    "1D":  timedelta(hours=20),
    "1W":  timedelta(days=6),
}

# 전략 TF → 수집 base TF 매핑
_TF_TO_BASE = {
    "1D": "1D", "1W": "1D",
    "1m": "1m",
    "1h": "1m", "2h": "1m", "4h": "1m",
}

_VKOSPI_CANDLES_URL = (
    "https://mweb-api.stockplus.com/api/securities/"
    "KOREA-O2901P/day_candles.json"
)

# 시장 장세 진행도는 과거 같은 국면들의 지속 기간과 비교하므로 긴 이력이 필요하다.
_MARKET_PHASE_HISTORY_START = "20000101"

# F&G 90일 percentile + 20일 rolling 준비 구간을 거래일 기준으로 확보한다.
# 주봉 전략 S6(strategy_six_channel_grid_w)가 80주 필요. 2년 + 버퍼.
_DAILY_HISTORY_FLOOR_DAYS = 760


@dataclass
class CollectConfig:
    market: str = "KOSPI"
    cache_root: Path = Path(".cache")
    max_universe_size: int = 200  # 판정 파일이 없을 때의 거래량 상위 N. 시장 지표는 수집한 주식 전체로 계산한다
    max_etf_size: int = 100  # 거래대금 상위 N (주식과 별도)
    min_etf_volatility_pct: float = 0.5
    # 1D+1W는 base 1D로, 1h는 base 1m으로 저장 후 리샘플링
    base_tfs: list[str] = field(default_factory=lambda: ["1D", "1m"])
    lookback_days: int = 90
    min_market_cap_bil: float = 0.0
    max_market_cap_bil: float = 9_999_999.0
    min_daily_volume: int = 50_000  # 거래량 중간 필터
    skip_collected: bool = False
    smart_skip: bool = True
    include_etf: bool = True
    force_refetch: bool = False  # True면 기존 parquet 무시하고 전 구간 재수집
    max_cache_days: int = 800   # 0이면 비활성화
    scan_root: Path = field(default_factory=lambda: Path("scan_results"))


_VOLATILITY_WINDOW_BARS = 120  # 일봉 이력이 2년으로 늘어도 ETF 변동성 측정 창은 최근 120 거래일(종전 유효 창)로 고정


def _realized_volatility_pct(df) -> float | None:
    """1D close 일간 수익률 표준편차를 % 단위로 계산."""
    if df is None or df.empty or "close" not in df.columns:
        return None
    close = df["close"].dropna().astype(float)
    close = close[close > 0]
    close = close.tail(_VOLATILITY_WINDOW_BARS)
    if len(close) < 2:
        return None
    returns = close.pct_change().dropna()
    if returns.empty:
        return 0.0
    return float(returns.std(ddof=0) * 100)


def _filter_low_volatility_etfs(
    client: DataClient,
    tickers: list[str],
    start: str,
    end: str,
    min_volatility_pct: float,
) -> list[str]:
    """저변동 ETF를 수집 대상에서 제외한다."""
    if min_volatility_pct <= 0 or not tickers:
        return tickers

    kept: list[str] = []
    excluded: list[tuple[str, float]] = []
    for ticker in tickers:
        try:
            df = client.get_ohlcv(ticker, start, end, timeframe="1D")
            volatility_pct = _realized_volatility_pct(df)
        except Exception as e:
            logger.debug(f"ETF 변동성 계산 실패 ({ticker}): {e}")
            kept.append(ticker)
            continue

        if volatility_pct is not None and volatility_pct < min_volatility_pct:
            excluded.append((ticker, volatility_pct))
            continue
        kept.append(ticker)

    if excluded:
        sample = ", ".join(
            f"{ticker}({volatility_pct:.3f}%)"
            for ticker, volatility_pct in excluded[:5]
        )
        suffix = "..." if len(excluded) > 5 else ""
        logger.info(
            f"ETF 저변동성 필터: {len(excluded)}개 제외 "
            f"(1D 수익률 표준편차 < {min_volatility_pct:.3f}%, 예: {sample}{suffix})"
        )
    return kept


def _filter_swing_ineligible_etfs(
    client: DataClient,
    tickers: list[str],
) -> list[str]:
    """커버드콜처럼 단기 스윙에 부적합한 ETF를 제외한다."""
    if not tickers:
        return tickers

    kept: list[str] = []
    excluded: list[tuple[str, str]] = []
    for ticker in tickers:
        try:
            name = client.get_ticker_name(ticker)
        except Exception as e:
            logger.debug(f"ETF 상품명 조회 실패 ({ticker}): {e}")
            kept.append(ticker)
            continue
        if is_swing_ineligible_product_name(name):
            excluded.append((ticker, name))
            continue
        kept.append(ticker)

    if excluded:
        sample = ", ".join(
            f"{ticker}({name})"
            for ticker, name in excluded[:5]
        )
        suffix = "..." if len(excluded) > 5 else ""
        logger.info(
            f"ETF 스윙 부적합 상품명 필터: {len(excluded)}개 제외 "
            f"(예: {sample}{suffix})"
        )
    return kept


def _market_state_tickers(
    client: DataClient,
    target_date: str,
    tickers: list[str],
) -> list[str] | None:
    """ETF/ETN을 제외한 시장 상태 계산용 주식 목록. 분류 실패 시 None."""
    non_stocks = client.get_etf_list(target_date)
    if not non_stocks:
        return None
    return [ticker for ticker in tickers if ticker not in non_stocks]


def run_collect(cfg: CollectConfig, target_date: str | None = None) -> None:
    if target_date is None:
        target_date = latest_business_day()

    target_dt = datetime.strptime(target_date, "%Y%m%d")
    daily_history_days = max(
        cfg.lookback_days + 30,
        _DAILY_HISTORY_FLOOR_DAYS,
    )
    day_start = (target_dt - timedelta(days=daily_history_days)).strftime("%Y%m%d")
    # 분봉(1m) lookback. HMM 학습용 1h regime, 1h RSI(14) 안정성을 위해 30일치.
    min_start = (target_dt - timedelta(days=30)).strftime("%Y%m%d")

    start_ts = time.monotonic()
    logger.info(f"수집 시작: {cfg.market} @ {target_date}")

    client = DataClient()

    uc = UniverseCache(cfg.cache_root)
    cached = uc.load(cfg.market, target_date)
    screen = load_judge_screen(target_date=target_date, allow_previous=cfg.market == "ALL")
    market = "ALL" if screen else cfg.market
    if screen:
        univ = from_judge_screen(screen)
        universe_cache_tickers = univ.tickers
    elif cfg.market == "ALL":
        raise RuntimeError("500∩500 판정 유니버스 없음")
    elif (
        cached
        and cached.get("selection") == "volume"
        and len(cached["tickers"]) >= cfg.max_universe_size
    ):
        from core.universe import UniverseResult
        from core.decision.product_type import classify, ProductType
        logger.info(
            f"유니버스 캐시 히트: {len(cached['tickers'])}종목 → "
            f"상위 {cfg.max_universe_size}개 사용 (크롤 skip)"
        )
        # 캐시 생성 시점 코드와 현재 ETN 분류 로직 차이 방어 — 이름 키워드로 재필터
        _name_lkp = cached["name_lookup"]
        _etn_filtered = [
            t for t in cached["tickers"]
            if classify(t, _name_lkp.get(t, "")) != ProductType.ETN
        ]
        if len(_etn_filtered) < len(cached["tickers"]):
            logger.info(
                f"  캐시 ETN 재필터: "
                f"{len(cached['tickers']) - len(_etn_filtered)}건 제외"
            )
        _eligible = [
            t for t in _etn_filtered
            if not is_swing_ineligible_product_name(_name_lkp.get(t, ""))
        ]
        if len(_eligible) < len(_etn_filtered):
            logger.info(
                f"  캐시 스윙 부적합 상품명 재필터: "
                f"{len(_etn_filtered) - len(_eligible)}건 제외"
            )
        universe_cache_tickers = cached["tickers"]
        univ = UniverseResult(
            tickers=_eligible[:cfg.max_universe_size],
            cap_lookup=cached["cap_lookup"],
            name_lookup=_name_lkp,
        )
    else:
        univ = build_universe(
            client,
            target_date,
            UniverseFilter(
                min_market_cap_bil=cfg.min_market_cap_bil,
                max_market_cap_bil=cfg.max_market_cap_bil,
                min_daily_volume=cfg.min_daily_volume,
                market=cfg.market,
                max_universe_size=cfg.max_universe_size,
                max_etf_size=0,
            ),
        )
        universe_cache_tickers = univ.tickers
        uc.save(
            market=cfg.market,
            date=target_date,
            tickers=univ.tickers,
            cap_lookup=univ.cap_lookup,
            name_lookup=univ.name_lookup,
        )
        logger.info(f"유니버스 캐시 저장: {len(univ.tickers)}종목")

    logger.info(f"주식 유니버스: {len(univ.tickers)}종목")

    market_state_ticker_list: list[str] | None = None
    try:
        market_state_ticker_list = univ.tickers if screen else _market_state_tickers(
            client, target_date, univ.tickers
        )
        if market_state_ticker_list is None:
            # 조회 실패 경고는 데이터 소스가 이미 남긴다 (경고 1건 유지)
            logger.info("시장 상태용 ETF/ETN 분류 불가: F&G 계산 생략")
    except Exception as e:
        logger.warning(f"시장 상태용 ETF/ETN 분류 실패: {e}")
    # 국면·상승 비율은 주식만으로 계산한다. 분류에 실패해도 수집 목록(ETF·신호 종목 포함)
    # 전체로 넓히지 않고 주식 유니버스(ETF 미포함으로 구성됨)를 쓴다.
    indicator_tickers = (
        univ.tickers if market_state_ticker_list is None else market_state_ticker_list
    )

    # ETF 별도 선정: 거래대금 순 → 커버드콜 제외 → 상위 N → 저변동 제외 (빈자리는 채우지 않음)
    etf_tickers: list[str] = []
    # 스캔이 같은 실패를 다시 경고하지 않도록 manifest 에 남긴다
    etf_list_failed = market_state_ticker_list is None
    if cfg.include_etf:
        try:
            etf_tickers = client.get_tickers("ETF", target_date)
            etf_list_failed = False
            etf_tickers = _filter_swing_ineligible_etfs(client, etf_tickers)
            if cfg.max_etf_size > 0:
                etf_tickers = etf_tickers[:cfg.max_etf_size]
            etf_tickers = _filter_low_volatility_etfs(
                client,
                etf_tickers,
                day_start,
                target_date,
                cfg.min_etf_volatility_pct,
            )
            logger.info(f"ETF 유니버스: {len(etf_tickers)}개 (거래대금 상위 {cfg.max_etf_size}개 제한)")
        except EtfListUnavailable:
            etf_tickers = []
            etf_list_failed = True
            logger.info("ETF 없이 주식만 수집한다")
        except Exception as e:
            etf_tickers = []
            etf_list_failed = True
            logger.warning(f"ETF 유니버스 수집 실패, 주식만 수집: {e}")

    # 스캔은 ETF 이름을 유니버스 캐시에서 찾는다. 캐시를 만들 때 ETF 목록 조회가 실패했거나
    # KOSDAQ 처럼 목록에 ETF 가 섞이지 않는 시장이면 이름이 빠져 있으므로 채운다.
    missing_names = {
        t: name for t in etf_tickers
        if not univ.name_lookup.get(t) and (name := client.get_ticker_name(t)) != t
    }
    if missing_names:
        univ.name_lookup.update(missing_names)
        uc.save(
            market=market,
            date=target_date,
            tickers=universe_cache_tickers,
            cap_lookup=univ.cap_lookup,
            name_lookup=univ.name_lookup,
        )

    # 주식 + ETF 합산 (중복 제거, 순서 유지)
    combined_tickers = list(dict.fromkeys(univ.tickers + etf_tickers))
    if etf_tickers:
        logger.info(
            f"합산 유니버스: 주식 {len(univ.tickers)} + ETF {len(etf_tickers)}"
            f" = {len(combined_tickers)}개"
        )

    # signals.json 시그널 종목을 combined_tickers에 강제 포함
    # (유니버스 상위 N개 밖으로 밀린 종목도 펀더멘털/snapshot에 포함되도록)
    signal_tickers: list[str] = []
    signals_path = pathlib.Path(cfg.cache_root).parent / "data" / "signals.json"
    if signals_path.exists():
        try:
            signals_data = json.loads(signals_path.read_text(encoding="utf-8"))
            signal_tickers = [
                s["ticker"]
                for s in (signals_data.get("signals") if isinstance(signals_data, dict) else signals_data)
                if isinstance(s, dict) and s.get("ticker")
            ]
            extra = [t for t in signal_tickers if t not in set(combined_tickers)]
            if extra:
                combined_tickers = list(dict.fromkeys(combined_tickers + extra))
                logger.info(f"시그널 종목 {len(extra)}개 추가 (유니버스 외 종목 포함)")
        except Exception as e:
            logger.warning(f"signals.json 시그널 종목 추가 실패 (skip): {e}")

    # 유니버스를 이탈해도 보유·주문 종목의 정산용 일봉은 필요하다.
    accounts = signals_path.with_name("paper_trading.json")
    if accounts.exists():
        held = account_tickers(json.loads(accounts.read_text(encoding="utf-8")))
        combined_tickers.extend(sorted(held.difference(combined_tickers)))
    ledger = signals_path.with_name("plan_ledger.json")
    if ledger.exists():
        try:
            planned = active_tickers(json.loads(ledger.read_text(encoding="utf-8")))
            combined_tickers.extend(sorted(planned.difference(combined_tickers)))
        except (OSError, ValueError, KeyError, TypeError) as e:
            # 원장은 참고용 기록이라 손상돼도 수집과 계좌 정산을 막지 않는다. 정산 단계가 실패로 알린다
            logger.warning(f"계획 원장 종목 추가 실패 (skip): {e}")

    disk = OhlcvDiskCache(cfg.cache_root)
    cache = OhlcvCache(client, disk=disk)
    timestamps = _load_timestamps(cfg.cache_root)

    # 오늘이면 미완료 봉이 갱신되어야 하므로 cooldown 무시 (사용자 의도: 매 주기 갱신)
    target_is_today = (target_date == datetime.now().strftime("%Y%m%d"))

    for tf in cfg.base_tfs:
        start = min_start if tf == "1m" else day_start
        to_collect = combined_tickers

        if cfg.smart_skip and not target_is_today:
            last = timestamps.get(tf)
            min_interval = _TF_MIN_INTERVAL.get(tf, timedelta(0))
            if last and (datetime.now() - last) < min_interval:
                # 주기 미달 — 캐시 없는 신규 종목만 수집, 기존 종목은 skip
                new_tickers = [t for t in combined_tickers if not disk.has_cache(t, tf)]
                if not new_tickers:
                    remaining = min_interval - (datetime.now() - last)
                    logger.info(
                        f"  {tf}: smart_skip (마지막 수집 {last.strftime('%H:%M:%S')}, "
                        f"{str(remaining).split('.')[0]} 남음)"
                    )
                    continue
                logger.info(
                    f"  {tf}: smart_skip 중 신규 종목 {len(new_tickers)}개 수집"
                )
                to_collect = new_tickers

        if cfg.skip_collected and to_collect is combined_tickers:
            to_collect = [t for t in combined_tickers if not disk.has_cache(t, tf)]
            skipped = len(combined_tickers) - len(to_collect)
            logger.info(f"  {tf}: {skipped}개 캐시 존재 skip, {len(to_collect)}개 수집 예정")
        if cfg.force_refetch:
            cleared = 0
            for ticker in to_collect:
                if disk.has_cache(ticker, tf):
                    disk.clear(ticker, tf)
                    cleared += 1
            logger.info(f"  {tf}: --force-refetch 로 {cleared}개 캐시 삭제")
        success, failed = 0, 0
        for ticker in to_collect:
            try:
                cache.get_or_fetch(
                    ticker,
                    start,
                    target_date,
                    timeframe=tf,
                    refresh_last_bar=(tf == "1D" and target_is_today),
                )
                success += 1
            except Exception as e:
                failed += 1
                logger.debug(f"  {ticker}/{tf} 실패: {e}")
        logger.info(f"  {tf}: 성공 {success}, 실패 {failed}")

        timestamps[tf] = datetime.now()
        _save_timestamps(cfg.cache_root, timestamps)

    # 펀더멘털 (PER/ROE/외인비율/naver_url) 1회 수집 — UI 인덱스용
    fundamentals = _collect_fundamentals(client, market, target_date, combined_tickers)
    fundamentals_collected_at = datetime.now().isoformat()

    # manifest 저장
    tickers_meta = _build_tickers_metadata(
        disk, combined_tickers, cfg.base_tfs, fundamentals=fundamentals,
    )
    duration_sec = int(time.monotonic() - start_ts)

    manifest = {
        "collected_at": datetime.now().isoformat(),
        "market": market,
        "include_etf": cfg.include_etf,
        "stock_count": len(univ.tickers),
        "etf_count": len(etf_tickers),
        "target_date": target_date,
        # 판정 목록을 쓰면 주식만 남긴다 (신호·계좌용 추가 종목은 tickers_meta 에만 있다)
        "tickers": univ.tickers if screen else combined_tickers,
        "etf_tickers": etf_tickers,  # 스캔(core/runner)이 이 목록을 그대로 쓴다
        "etf_list_failed": etf_list_failed,
        "base_tfs": cfg.base_tfs,
        "tickers_meta": tickers_meta,
        "fundamentals_collected_at": fundamentals_collected_at,
        "summary": {
            "total_tickers": len(tickers_meta),
            "duration_sec": duration_sec,
        },
    }
    manifest_path = Path(cfg.cache_root) / "manifest.json"
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
    logger.info(f"manifest 저장: {manifest_path}")

    # 시장 국면 저장 (weights.yml 불필요)
    try:
        from core.decision.market_regime import save_regime_analysis
        save_regime_analysis(
            Path(cfg.cache_root),
            allowed_tickers=indicator_tickers,
        )
        _patch_manifest(manifest_path, {"regime_collected_at": datetime.now().isoformat()})
    except Exception as e:
        logger.warning(f"시장 국면 계산 실패 (skip): {e}")

    _update_dynamic_weights_status(cfg, manifest_path)

    # Job A: market_snapshot.json 저장 (선택 단계)
    try:
        ohlcv_latest = _extract_ohlcv_latest(str(cfg.cache_root), tickers_meta)
        market_indices = _fetch_market_indices(target_date)
        v_kospi_payload = _fetch_v_kospi(target_date)
        market_phase_payload = _fetch_market_phase(target_date)
        market_indices_collected_at = datetime.now().isoformat()

        # VIX 90일 close history → market axes CRISIS 판정 입력
        vix_last: float | None = None  # axes CRISIS 판정 입력 (수집 실패 시 None 유지)
        try:
            vix_history = _fetch_vix_history()
            vix_last = _vix_last_from_history(vix_history)
            if vix_history is not None and not vix_history.empty:
                macro_dir = Path(cfg.cache_root) / "macro"
                macro_dir.mkdir(parents=True, exist_ok=True)
                vix_path = macro_dir / "vix.parquet"
                vix_history.to_parquet(vix_path)
                logger.info(
                    f"[collect] VIX history 저장 → {vix_path} ({len(vix_history)} rows)"
                )
        except Exception as e:
            logger.warning(f"VIX history 저장 실패 (skip): {e}")

        # regime_analysis.json 이 있으면 snapshot 에도 함께 박아 signal-api join 으로 latest 응답
        regime_payload: dict | None = None
        regime_path = Path(cfg.cache_root) / "regime_analysis.json"
        if regime_path.exists():
            try:
                regime_data = json.loads(regime_path.read_text())
                regime_payload = regime_data.get("timeframe_scores")
            except Exception as e:
                logger.debug(f"regime_analysis.json 로드 실패 (skip): {e}")

        # breadth/axes 계산 (1D 기준)
        breadth_payload: dict | None = None
        axes_payload: dict | None = None
        proxy_1d = pd.DataFrame()
        try:
            from core.decision.market_breadth import compute_market_breadth
            from core.decision.market_axes import (
                compute_trend_score,
                compute_volatility_regime_with_vix,
            )
            from core.decision.market_regime import (
                REGIME_LOOKBACK_DAYS,
                _clip_recent,
                build_market_proxy,
            )

            breadth_1d = compute_market_breadth(
                cfg.cache_root, tf="1D", allowed_tickers=indicator_tickers,
            )
            if breadth_1d:
                breadth_payload = {"1d": breadth_1d}

            proxy_1d = build_market_proxy(
                cfg.cache_root,
                allowed_tickers=indicator_tickers,
            )
            # HMM 과 같은 180일 창. compute_volatility_regime_with_vix 백분위가 전체
            # 시계열 기준이라 캐시 깊이에 따라 라벨이 움직이는 것을 막는다.
            proxy_1d = _clip_recent(proxy_1d, REGIME_LOOKBACK_DAYS)
            if not proxy_1d.empty:
                trend_1d = compute_trend_score(proxy_1d["mean_return"])
                vol_1d = compute_volatility_regime_with_vix(
                    proxy_1d["rolling_std"], vix_last,
                )
                axes_payload = {"1d": {"trend_score": trend_1d, "volatility_regime": vol_1d}}
        except Exception as e:
            logger.warning(f"breadth/axes 계산 실패 (skip): {e}")

        # Fear & Greed 컴포지트 (Momentum + Breadth + Volatility + Trend)
        fear_greed_payload: dict | None = None
        try:
            from core.decision.fear_greed import build_fear_greed_payload
            if market_state_ticker_list is not None and not proxy_1d.empty:
                fear_greed_payload = build_fear_greed_payload(
                    cfg.cache_root,
                    market_state_ticker_list,
                    volatility_series=proxy_1d["rolling_std"],
                    index_close=_fetch_kospi_close(target_date),
                    # 공휴일, 장 시작 전, 1D 를 갱신하지 않는 장중 수집에는 target_date 의 종목
                    # 일봉이 없다. target_date 이하인 종목 일봉의 마지막 날짜를 기준일로 쓴다.
                    target_date=proxy_1d.loc[:target_dt].index.max().strftime("%Y%m%d"),
                )
        except Exception as e:
            logger.warning(f"fear/greed 계산 실패 (skip): {e}")

        snapshot = build_market_snapshot(
            universe={"tickers": tickers_meta},
            ohlcv_latest=ohlcv_latest,
            market_indices=market_indices,
            market_regime=regime_payload,
            market_breadth=breadth_payload,
            market_axes=axes_payload,
            fear_greed=fear_greed_payload,
            v_kospi=v_kospi_payload,
            market_phase=market_phase_payload,
            signal_tickers=signal_tickers,
            cache_root=str(cfg.cache_root),
        )

        data_dir = pathlib.Path("data")
        data_dir.mkdir(exist_ok=True)
        snapshot_path = data_dir / "market_snapshot.json"
        tmp = snapshot_path.with_suffix(".collect.tmp")
        tmp.write_text(snapshot.model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(snapshot_path)
        logger.info(f"[collect] market_snapshot.json 저장 → {snapshot_path}")
        _patch_manifest(manifest_path, {"market_indices_collected_at": market_indices_collected_at})
    except Exception as e:
        logger.warning(f"market_snapshot.json 저장 실패 (skip): {e}")

    if cfg.max_cache_days > 0:
        pruned_files, pruned_rows = disk.prune_old(max_days=cfg.max_cache_days, tf="1D")
        if pruned_files:
            logger.info(f"캐시 정리(1D): {pruned_files}개 파일, {pruned_rows}행 삭제 ({cfg.max_cache_days}일 초과)")
        # 1m 은 종전 365일 유지 (디스크 증가 방지) — 1D/1W 창 확장(max_cache_days)과 무관
        pruned_files_1m, pruned_rows_1m = disk.prune_old(max_days=365, tf="1m")
        if pruned_files_1m:
            logger.info(f"캐시 정리(1m): {pruned_files_1m}개 파일, {pruned_rows_1m}행 삭제 (365일 초과)")


def _subprocess_run(cmd: list[str], **kw):
    """테스트 monkeypatch 포인트 — subprocess.run 래퍼."""
    import subprocess as _subprocess
    return _subprocess.run(cmd, **kw)


def _patch_manifest(path: Path, patch: dict) -> None:
    """manifest.json 부분 갱신. 성공 전환 시 error 키 제거."""
    if not path.exists():
        return
    data = json.loads(path.read_text())
    data.update(patch)
    if patch.get("dynamic_weights_computed") is True:
        data.pop("dynamic_weights_error", None)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2))


def _update_dynamic_weights_status(cfg: "CollectConfig", manifest_path: Path) -> None:
    """compute_weights.py subprocess 실행 후 manifest 에 결과 기록."""
    try:
        result = _subprocess_run(
            [sys.executable, str(Path(__file__).parent / "compute_weights.py"),
             "--cache-root", str(cfg.cache_root),
             "--scan-root", str(cfg.scan_root)],
            capture_output=True,
            text=True,
            timeout=120,
        )
    except Exception as e:
        logger.warning(f"동적 가중치 계산 실패 (skip): {e}")
        _patch_manifest(manifest_path, {
            "dynamic_weights_computed": False,
            "dynamic_weights_error": str(e),
        })
        return

    if result.returncode != 0:
        logger.warning(
            f"동적 가중치 계산 실패 (code {result.returncode}): {result.stderr.strip()}"
        )
        _patch_manifest(manifest_path, {
            "dynamic_weights_computed": False,
            "dynamic_weights_error": (result.stderr or "").strip()[:500],
        })
    else:
        logger.info("동적 가중치 계산 완료")
        _patch_manifest(manifest_path, {"dynamic_weights_computed": True})


def _load_timestamps(cache_root: Path) -> dict[str, datetime]:
    path = Path(cache_root) / "collect_timestamps.json"
    if not path.exists():
        return {}
    raw = json.loads(path.read_text())
    return {tf: datetime.fromisoformat(ts) for tf, ts in raw.items()}


def _save_timestamps(cache_root: Path, timestamps: dict[str, datetime]) -> None:
    path = Path(cache_root) / "collect_timestamps.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(
        {tf: ts.isoformat() for tf, ts in timestamps.items()},
        indent=2,
    ))


def _collect_fundamentals(
    client: DataClient, market: str, target_date: str, tickers: list[str],
) -> dict[str, dict]:
    """펀더멘털 1회 fetch → ticker별 dict (per/roe/foreign_pct/naver_url).

    source 미지원/실패 시 모든 ticker를 None 으로 채우되 naver_url만 ticker 패턴으로
    항상 채워 UI 일관성을 보장한다. (NaN → None 정규화)
    """
    try:
        df = client.get_fundamentals(market, target_date)
    except Exception as e:
        logger.warning(f"펀더멘털 fetch 실패 (skip): {e}")
        df = None

    out: dict[str, dict] = {}
    for ticker in tickers:
        row = (df.loc[ticker].to_dict()
               if (df is not None and not df.empty and ticker in df.index)
               else {})
        out[ticker] = {
            "per": _none_if_nan(row.get("per")),
            "roe": _none_if_nan(row.get("roe")),
            "foreign_pct": _none_if_nan(row.get("foreign_pct")),
            "market_cap_bil": _none_if_nan(row.get("market_cap_bil")),
            "naver_url": row.get("naver_url") or naver_detail_url(ticker),
        }
    return out


def _none_if_nan(value):
    """pandas NaN/numpy.nan을 JSON 호환 None으로 정규화."""
    if value is None:
        return None
    try:
        import pandas as _pd
        if _pd.isna(value):
            return None
    except (TypeError, ValueError, ImportError):
        pass
    return value


def _build_tickers_metadata(
    disk_cache: OhlcvDiskCache,
    tickers: list[str],
    base_tfs: list[str],
    fundamentals: dict[str, dict] | None = None,
) -> dict[str, dict]:
    """ticker별 base_tf마다 row_count와 last_date를 manifest용 dict로 빌드.

    각 (ticker, tf) 조합에서 데이터가 존재하면:
    - row_count_<tf>: 행 개수
    - last_date_<tf>: 마지막 날짜 (YYYY-MM-DD 문자열)
    - base_tfs: 해당 ticker에서 데이터가 있는 tf 목록

    데이터가 없으면 해당 ticker는 tickers_meta에서 제외.

    fundamentals (선택): ticker → {per, roe, foreign_pct, naver_url}.
    OHLCV 데이터가 있는 ticker에만 merge (UI는 OHLCV+펀더멘털 동시 보유 종목 표시).
    """
    tickers_meta: dict[str, dict] = {}

    for ticker in tickers:
        ticker_data: dict = {}
        found_tfs: list[str] = []

        for tf in base_tfs:
            try:
                df = disk_cache.read(ticker, tf)
                if df.empty:
                    continue

                row_count = len(df)
                last_date = df.index.max()
                if hasattr(last_date, "strftime"):
                    last_date_str = last_date.strftime("%Y-%m-%d")
                else:
                    last_date_str = str(last_date)

                ticker_data[f"row_count_{tf}"] = row_count
                ticker_data[f"last_date_{tf}"] = last_date_str
                found_tfs.append(tf)
            except Exception as e:
                logger.debug(f"메타 추출 실패 ({ticker}/{tf}): {e}")
                continue

        if found_tfs:
            ticker_data["base_tfs"] = found_tfs
            if fundamentals and ticker in fundamentals:
                ticker_data.update(fundamentals[ticker])
            tickers_meta[ticker] = ticker_data

    return tickers_meta


def _extract_ohlcv_latest(cache_root: str, tickers_meta: dict) -> dict[str, dict]:
    """parquet에서 각 ticker 최근 252행 OHLCV + 1m 마지막 분봉 + timeframe 별 RSI(14) 추출."""
    import pandas as pd
    from core.indicators import calc_rsi
    from core.cache.resampler import resample_to

    result = {}
    cache = pathlib.Path(cache_root) / "1D"
    minute_cache = pathlib.Path(cache_root) / "1m"

    def _rsi_last(close_series: pd.Series) -> float | None:
        if close_series is None or len(close_series) < 15:
            return None
        try:
            val = float(calc_rsi(close_series, period=14).iloc[-1])
            if val != val:  # NaN
                return None
            return round(val, 1)
        except Exception:
            return None

    for ticker in tickers_meta:
        pq = cache / f"{ticker}.parquet"
        if not pq.exists():
            continue
        # open 은 1W 리샘플(resample_to)이 요구 — RSI(1W) 산출용
        df = pd.read_parquet(pq, columns=["open", "close", "high", "low", "volume"])
        if df.empty:
            continue
        df = df.tail(252)  # 52주 = 약 252 거래일
        change_pct = df["close"].pct_change().fillna(0).mul(100).tolist()
        # last_date: snapshot_builder 가 분봉 close 사용 시 prev_close 가 closes[-2]
        # (오늘 row 존재) 인지 closes[-1] (오늘 row 없음) 인지 판단하는 키.
        last_date = df.index[-1].strftime("%Y-%m-%d") if len(df.index) else None
        entry = {
            "close":      df["close"].tolist(),
            "high":       df["high"].tolist(),
            "low":        df["low"].tolist(),
            "volume":     df["volume"].tolist(),
            "change_pct": change_pct,
            "last_date":  last_date,
        }

        # 1D RSI — strategy 후보 여부와 무관하게 ticker 의 indicator
        rsi_by_tf: dict[str, float | None] = {"1D": _rsi_last(df["close"])}

        # 1W RSI — 주봉 전략(strategy_one_w_v2, strategy_six_channel_grid_w)용.
        # runner 와 같은 resample_to 를 써서 W-FRI 봉 경계를 맞춘다.
        try:
            weekly = resample_to(df, "1W")
            rsi_by_tf["1W"] = _rsi_last(weekly["close"]) if not weekly.empty else None
        except Exception as e:
            logger.debug(f"  {ticker}/1W 리샘플 실패: {e}")
            rsi_by_tf["1W"] = None

        # 1m raw → 1h 리샘플 + 마지막 분봉 close
        mpq = minute_cache / f"{ticker}.parquet"
        if mpq.exists():
            try:
                mdf_full = pd.read_parquet(mpq)
                if not mdf_full.empty:
                    last_idx = mdf_full.index.max()
                    today = pd.Timestamp.now().date()
                    if hasattr(last_idx, "hour") and (last_idx.hour or last_idx.minute):
                        if last_idx.date() == today:
                            entry["minute_close"] = float(mdf_full.loc[last_idx, "close"])
                            entry["minute_close_at"] = last_idx.isoformat()
                            # 분봉 volume 은 누적 — 마지막 분봉의 volume = 그날 누적 거래량.
                            # 1D parquet 의 stale row volume 회피용으로 snapshot_builder 가 사용.
                            entry["minute_volume_today"] = float(mdf_full.loc[last_idx, "volume"])
                        try:
                            resampled = resample_to(mdf_full, "1h")
                            rsi_by_tf["1h"] = _rsi_last(resampled["close"]) if not resampled.empty else None
                        except Exception:
                            rsi_by_tf["1h"] = None
            except Exception as e:
                logger.debug(f"  {ticker}/1m 분봉 처리 실패: {e}")

        # 분봉 raw 가 없거나 리샘플 실패 시 1h 키는 None 으로 명시
        rsi_by_tf.setdefault("1h", None)
        rsi_by_tf.setdefault("1W", None)
        entry["rsi_by_tf"] = rsi_by_tf

        result[ticker] = entry
    return result


def _fetch_vix() -> dict | None:
    """yfinance로 VIX 수집. 실패 시 None."""
    try:
        import yfinance as yf
        ticker = yf.Ticker("^VIX")
        hist = ticker.history(period="5d")
        if hist.empty:
            return None
        close = float(hist["Close"].iloc[-1])
        prev = float(hist["Close"].iloc[-2]) if len(hist) >= 2 else close
        change_pct = ((close - prev) / prev * 100) if prev else 0.0
        return {"value": close, "change_pct": round(change_pct, 2)}
    except Exception as e:
        logger.warning(f"VIX 수집 실패 (skip): {e}")
        return None


def _fetch_v_kospi(target_date: str) -> dict | None:
    """증권플러스 일봉 JSON에서 V-KOSPI 정보용 snapshot을 만든다."""
    try:
        import requests

        target = datetime.strptime(target_date, "%Y%m%d").date()
        exclusive_to = (target + timedelta(days=1)).isoformat()
        response = requests.get(
            _VKOSPI_CANDLES_URL,
            params={"limit": 100, "to": exclusive_to},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=5,
        )
        response.raise_for_status()
        rows = response.json().get("dayCandles", [])

        by_date: dict[str, tuple[float, dict]] = {}
        for row in rows:
            try:
                asof = datetime.fromisoformat(str(row["date"]).replace("Z", "+00:00")).date()
                price = float(row["tradePrice"])
            except (KeyError, TypeError, ValueError):
                continue
            if asof <= target and price > 0:
                by_date[asof.isoformat()] = (price, row)

        recent = sorted(by_date.items(), reverse=True)[:90]
        if len(recent) < 90:
            logger.warning(f"V-KOSPI 이력 부족: {len(recent)} < 90")
            return None

        asof, (value, latest) = recent[0]
        change_pct = float(latest["changePriceRate"]) * 100.0
        prices = [price for _, (price, _) in recent]
        percentile = sum(price <= value for price in prices) / len(prices) * 100.0
        return {
            "value": value,
            "change_pct": round(change_pct, 2),
            "asof": asof,
            "percentile_90d": round(percentile, 1),
            "status": "informational",
        }
    except Exception as e:
        logger.warning(f"V-KOSPI 수집 실패 (skip): {e}")
        return None


def _fetch_market_phase(target_date: str) -> dict | None:
    """네이버 siseJson KOSPI 지수 일봉 → 장세 페이로드. 실패 시 None."""
    try:
        from core.data_sources.naver import NaverSource
        from core.decision.market_phase import build_market_phase

        df = NaverSource().get_ohlcv("KOSPI", _MARKET_PHASE_HISTORY_START, target_date)
        if df.empty:
            logger.warning("KOSPI 지수 일봉이 비어 있어 장세 계산 생략")
            return None
        return build_market_phase(df["close"])
    except Exception as e:
        logger.warning(f"시장 장세 계산 실패 (skip): {e}")
        return None


def _fetch_kospi_close(target_date: str) -> pd.Series | None:
    """F&G 추세 항목용 KOSPI 지수 최근 2년 일봉 종가. 실패 시 None."""
    try:
        from core.data_sources.naver import NaverSource

        start = datetime.strptime(target_date, "%Y%m%d") - timedelta(days=730)
        df = NaverSource().get_ohlcv("KOSPI", start.strftime("%Y%m%d"), target_date)
        return None if df.empty else df["close"]
    except Exception as e:
        logger.warning(f"KOSPI 지수 일봉 수집 실패 (skip): {e}")
        return None


def _vix_last_from_history(vix_history: pd.DataFrame | None) -> float | None:
    """VIX 히스토리 DataFrame → 마지막 close. 결측/포맷 이상 시 None."""
    if vix_history is None or vix_history.empty or "close" not in vix_history.columns:
        return None
    try:
        return float(vix_history["close"].iloc[-1])
    except (TypeError, ValueError):
        return None


def _fetch_vix_history(period: str = "6mo"):
    """yfinance ^VIX close history. market axes CRISIS 판정 입력.

    Returns: pandas.DataFrame(columns=['close'], index=date) or None on failure.
    """
    try:
        import pandas as pd
        import yfinance as yf
        hist = yf.Ticker("^VIX").history(period=period)
        if hist.empty:
            return None
        return pd.DataFrame(
            {"close": hist["Close"].values},
            index=hist.index.normalize(),
        )
    except Exception as e:
        logger.warning(f"VIX history 수집 실패 (skip): {e}")
        return None


def _fetch_market_indices(target_date: str) -> dict[str, dict]:
    """KOSPI/KOSDAQ + 매크로 지수(USD/KRW, WTI, 국고채3Y, VIX) 수집. 지수마다 받은 시각 quoted_at 을 붙인다."""
    quoted_at = datetime.now(KST).isoformat()
    try:
        from core.data_sources.naver import NaverSource
        src = NaverSource()
        result = {}
        for market, key in [("KOSPI", "kospi"), ("KOSDAQ", "kosdaq")]:
            data = src.get_market_index(market, target_date)
            if data:
                result[key] = data
        macro = src.get_macro_indices()
        result.update(macro)
        vix = _fetch_vix()
        if vix:
            result["vix"] = vix
        return {key: {**index, "quoted_at": quoted_at} for key, index in result.items()}
    except Exception as e:
        logger.warning(f"시장 인덱스 수집 실패 (계속 진행): {e}")
        return {}


def main() -> None:
    parser = argparse.ArgumentParser(description="OHLCV 수집 Job")
    parser.add_argument("--market", default="ALL", choices=["KOSPI", "KOSDAQ", "ALL"])
    parser.add_argument("--cache-root", default=".cache")
    parser.add_argument(
        "--max-universe", type=int, default=200, help="판정 파일이 없는 단일 시장 수집에서 주식 거래량 상위 N개 (기본: 200)",
    )
    parser.add_argument(
        "--max-etf", type=int, default=100,
        help="커버드콜을 뺀 ETF 거래대금 상위 N개 제한 (0=제한 없음, 기본: 100)",
    )
    parser.add_argument(
        "--min-etf-volatility-pct", type=float, default=0.5,
        help="ETF 1D 수익률 표준편차 최소값(%%). 미만이면 수집 제외 (기본: 0.5, 0=비활성화)",
    )
    parser.add_argument(
        "--timeframes", nargs="+", default=["1D", "1W", "1h"],
        metavar="TF", help="1D 1W 1h → 내부에서 base TF로 변환 (기본: 전 구간)",
    )
    parser.add_argument(
        "--lookback-days", type=int, default=90,
        help="전략 lookback 최근 N일 (1D 시장지표는 최소 180일 수집)",
    )
    parser.add_argument("--min-volume", type=int, default=50_000, help="최소 거래량 (기본: 중간)")
    parser.add_argument("--date", help="기준일 YYYYMMDD")
    parser.add_argument(
        "--scan-root", default="scan_results",
        help="scan_results 디렉토리 경로 (compute_weights.py 전달용, 기본: scan_results)",
    )
    parser.add_argument(
        "--no-etf", action="store_true",
        help="ETF 전종목 합산 skip (기본: 포함)",
    )
    parser.add_argument(
        "--skip-collected", action="store_true",
        help="이미 캐시 파일이 있는 종목 skip (증분 수집용)",
    )
    parser.add_argument(
        "--no-smart-skip", action="store_true",
        help="smart-skip 비활성화 (기본: 활성화 — TF별 최소 주기 미달 시 기존 종목 skip)",
    )
    parser.add_argument(
        "--force-refetch", action="store_true",
        help="기존 parquet 캐시를 무시하고 전 구간 재수집 (schema migration 즉시 적용)",
    )
    parser.add_argument(
        "--max-cache-days", type=int, default=800,
        help="캐시 보관 기간 (일). 초과 데이터는 수집 완료 후 자동 삭제 (기본: 800, 0=비활성화)",
    )
    args = parser.parse_args()

    base_tfs = sorted(set(
        _TF_TO_BASE[tf] for tf in args.timeframes if tf in _TF_TO_BASE
    ))
    cfg = CollectConfig(
        market=args.market,
        cache_root=Path(args.cache_root),
        max_universe_size=args.max_universe,
        base_tfs=base_tfs,
        lookback_days=args.lookback_days,
        min_daily_volume=args.min_volume,
        include_etf=not args.no_etf,
        max_etf_size=args.max_etf,
        min_etf_volatility_pct=args.min_etf_volatility_pct,
        skip_collected=args.skip_collected,
        smart_skip=not args.no_smart_skip,
        force_refetch=args.force_refetch,
        max_cache_days=args.max_cache_days,
        scan_root=Path(args.scan_root),
    )
    run_collect(cfg, target_date=args.date)


if __name__ == "__main__":
    main()
