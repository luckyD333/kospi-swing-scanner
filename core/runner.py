"""
core/runner.py — 멀티 전략 + 멀티 타임프레임 스캔 오케스트레이터.

책임:
  1. 유니버스 필터 (시총·유동성) — TF 무관 1회
  2. OHLCV per-timeframe fetch (OhlcvCache + 옵션 OhlcvDiskCache)
  3. 각 전략의 self.timeframe 에 해당하는 ohlcv_by_tf 슬라이스로 scan 실행
  4. {(strategy_name, timeframe): list[Candidate]} 반환

설계 결정:
  - 전략 인스턴스는 호출자가 주입 (Strategy Protocol 충족 + .timeframe 속성)
  - Cache 는 인스턴스 생명주기 = run() 1회. cache_root 주어지면 디스크 영속화.
  - 1h 는 1m fetch 후 resample. 1W 는 1D fetch 후 resample.
  - run() 안에서 예외 → 해당 전략만 실패 표시, 다른 전략은 계속 진행
"""
from __future__ import annotations

import json
import logging
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from .cache.ohlcv_disk import OhlcvDiskCache
from .cache.resampler import resample_to
from .cache.universe_cache import UniverseCache
from .data_fetch import DataClient, OhlcvCache
from .data_sources.naver import naver_detail_url
from .dates import latest_business_day
from .decision.atr_volatility import bucket_atr, compute_atr_pct
from .decision.factors.liquidity import (
    compute_liquidity_score as _compute_liquidity_score,
)
from .decision.factors.momentum_3m import compute_momentum_3m as _compute_momentum_3m
from .decision.max_filter import MaxFilterConfig, evaluate_surge
from .decision.product_type import ProductType, is_inverse_product_name
from .decision.tradability_filter import enrich_metadata as _enrich_tradability
from .judge_screen_file import load_judge_screen
from .strategy_base import Candidate, ScanContext, Strategy
from .universe import UniverseFilter, UniverseResult, build_universe, from_judge_screen

logger = logging.getLogger(__name__)


_MAX_FILTER_CFG = MaxFilterConfig()


def _apply_max_guard(cand, ohlcv_1d, cfg=_MAX_FILTER_CFG) -> bool:
    """MAX effect 가드 적용. False 반환 시 후보 제외. metadata에 판정 기록."""
    v = evaluate_surge(ohlcv_1d, cfg)
    cand.metadata["surge_3d_pct"] = v.surge_3d_pct
    cand.metadata["max_daily_5d_pct"] = v.max_daily_5d_pct
    cand.metadata["max_guard"] = v.action
    if v.action == "EXCLUDE":
        return False
    if v.action == "PENALTY":
        cand.score *= v.score_mult
    return True


# 추세 추종 전략군 — 인버스 상품은 기초 지수와 반대로 움직여 진입 논리와 충돌한다.
# 핵심 조합은 주식만 판정하므로 인버스가 들어올 일이 없지만 같은 규칙을 명시해 둔다.
_INVERSE_EXCLUDED_FAMILIES = ("strategy_six", "strategy_seven", "strategy_core")

# 1D/1W 창 확장(600일)과 무관하게 분봉 읽기 창은 120일 유지 (종전 lookback_days(90)+30 과 동일값 보존)
_MINUTE_LOOKBACK_DAYS = 120


def _drop_inverse_for_trend(
    strategy_name: str, candidates: list[Candidate],
) -> list[Candidate]:
    """추세 추종 전략의 후보에서 인버스 상품을 제거한다."""
    if not strategy_name.startswith(_INVERSE_EXCLUDED_FAMILIES):
        return candidates
    return [c for c in candidates if not is_inverse_product_name(c.name)]


def _load_collected_etfs(
    cache_root: Path | None, target_date: str,
) -> tuple[dict[str, str] | None, bool]:
    """collect.py 의 ETF 선정 결과: (ticker → 종목명 (거래대금 순), 수집 때 목록 조회 실패 여부).

    빈 dict 는 "수집 때 고른 ETF 가 없다"는 뜻이라 주식만 스캔한다. 목록 자체를 알 수 없으면
    (캐시 없음, 기준일이 다른 수집 결과) None 을 돌려주고 스캔이 같은 기준으로 직접 고른다.
    종목명은 수집이 함께 저장한 유니버스 캐시(.cache/universe)에서 찾고, 없으면 빈 문자열이다.
    """
    if cache_root is None:
        return None, False
    try:
        manifest = json.loads((Path(cache_root) / "manifest.json").read_text(encoding="utf-8"))
        if manifest.get("target_date") != target_date:
            return None, False
        market = manifest["market"]  # ETF 목록은 시장과 무관하다. 이름은 수집이 저장한 시장 파일에서 찾는다
        tickers = list(manifest["etf_tickers"])
        list_failed = bool(manifest.get("etf_list_failed"))
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
        logger.debug(f"수집 ETF 목록 로드 실패: {e}")
        return None, False
    names: dict[str, str] = {}
    try:
        cached = UniverseCache(cache_root).load(market, target_date) or {}
        names = cached.get("name_lookup") or {}
    except (OSError, ValueError, AttributeError) as e:
        logger.debug(f"ETF 종목명 로드 실패: {e}")
    return {ticker: names.get(ticker, "") for ticker in tickers}, list_failed


def _scan_by_pool(
    strat: Strategy, ctx: ScanContext, top_n: int, etfs: frozenset[str],
) -> list[Candidate]:
    """주식과 ETF 를 따로 스캔해 합친다.

    전략은 후보 전체의 점수 분포로 손절·목표를 정하고 상위 top_n 만 남긴다. 한 번에 스캔하면
    ETF 때문에 주식 신호와 가격이 달라지므로 나눠서 부른다. 핵심 조합은 판정 결과(주식)만 쓴다.
    """
    if not etfs:
        return strat.scan(ctx, top_n)
    stock_ctx = replace(ctx, universe=tuple(t for t in ctx.universe if t not in etfs))
    candidates = list(strat.scan(stock_ctx, top_n))
    if strat.name.startswith("strategy_core"):
        return candidates
    trend = strat.name.startswith(_INVERSE_EXCLUDED_FAMILIES)
    etf_universe = tuple(
        t for t in ctx.universe
        if t in etfs and not (trend and is_inverse_product_name(ctx.names.get(t, "")))
    )
    if etf_universe:
        candidates += strat.scan(replace(ctx, universe=etf_universe), top_n)
    return candidates


def _none_if_nan(value):
    """pandas NaN을 JSON 호환 None으로 정규화. 일반 값은 그대로 통과."""
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    return value


_VOLATILITY_WINDOW_BARS = 120  # 일봉 이력이 2년으로 늘어도 ETF 변동성 측정 창은 최근 120 거래일(종전 유효 창)로 고정


def _realized_volatility_pct(df: pd.DataFrame | None) -> float | None:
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


# 판정 파일이 없어 기존 유니버스로 폴백할 때의 주식 상한 (거래량 상위 N)
_FALLBACK_UNIVERSE_SIZE = 100


@dataclass
class RunnerConfig:
    """Runner 실행 설정."""
    market: str = "KOSPI"
    min_market_cap_bil: float = 5000.0
    max_market_cap_bil: float = 30000.0
    min_daily_volume: int = 100_000
    lookback_days: int = 600  # 1W 전략 80봉 = 약 560 캘린더일
    top_n: int = 20
    # 판정 목록은 자르지 않는다. 판정 파일이 없는 단일 시장 폴백에만 적용한다 (None 이면 _FALLBACK_UNIVERSE_SIZE)
    max_universe_size: int | None = None
    max_etf_size: int = 100
    min_etf_volatility_pct: float = 0.5
    timeframes: list[str] = field(default_factory=lambda: ["1D"])
    cache_root: Path | None = None  # 주어지면 .cache/ohlcv/ 디스크 영속
    judge_screen_path: Path | None = None  # None 이면 환경변수 JUDGE_SCREEN_PATH 또는 data/judge_screen.json


@dataclass
class RunResult:
    """전략별 × timeframe별 결과 + 메타."""
    target_date: str
    universe_size: int
    # legacy: {strategy_name: List[Candidate]} — 1D 기본 (회귀 호환)
    candidates_by_strategy: dict[str, list[Candidate]] = field(default_factory=dict)
    # multi-tf: {(strategy_name, timeframe): List[Candidate]}
    candidates_by_strategy_tf: dict[tuple[str, str], list[Candidate]] = field(
        default_factory=dict
    )
    errors: dict[str, str] = field(default_factory=dict)  # strategy_name → 에러 메시지
    cache_stats: dict[str, int] = field(default_factory=dict)
    funnel_stats: dict[str, Any] = field(default_factory=dict)
    regime: dict | None = None  # regime_analysis.json 로드 결과


class ScanRunner:
    """
    멀티 전략 스캔 진입점.

    사용 예:
        runner = ScanRunner(client, RunnerConfig(...))
        result = runner.run([strategy_d_v2, momentum_strat], target_date="20260418")
    """

    def __init__(
        self,
        client: DataClient,
        config: RunnerConfig | None = None,
    ):
        self.client = client
        self.config = config or RunnerConfig()

    def run(
        self,
        strategies: list[Strategy],
        target_date: str | None = None,
        fallbacks: dict[str, list[Strategy]] | None = None,
    ) -> RunResult:
        if target_date is None:
            target_date = latest_business_day()

        end_str = target_date
        target_dt = datetime.strptime(target_date, "%Y%m%d")
        # 1D/1W 용 long window (lookback_days + 버퍼)
        start_dt = target_dt - timedelta(days=self.config.lookback_days + 30)
        start_str = start_dt.strftime("%Y%m%d")
        # 디스크 캐시 모드: collect.py가 누적한 전체 1m 히스토리 활용 (lookback 확장)
        # live 모드: 네이버 API가 최근 ~3-7일만 반환하므로 7일 유지
        if self.config.cache_root:
            minute_start_str = (target_dt - timedelta(days=_MINUTE_LOOKBACK_DAYS)).strftime("%Y%m%d")
        else:
            minute_start_str = (target_dt - timedelta(days=7)).strftime("%Y%m%d")

        logger.info(
            f"🔍 ScanRunner 시작: {self.config.market} @ {target_date} "
            f"timeframes={self.config.timeframes}"
        )

        # 시장 국면 로드 (cache_root 지정 시)
        regime_data: dict | None = None
        if self.config.cache_root:
            try:
                from core.decision.market_regime import load_regime_analysis
                regime_data = load_regime_analysis(self.config.cache_root)
                if regime_data:
                    logger.info(
                        f"📊 시장 국면: {regime_data.get('current_regime')} "
                        f"(score={regime_data.get('current_score')})"
                    )
            except Exception as e:
                logger.debug(f"시장 국면 로드 실패: {e}", exc_info=True)

        # 1) 유니버스 필터 (TF 무관 1회)
        judge_screen = load_judge_screen(self.config.judge_screen_path, target_date=target_date)
        # 장중에는 직전 마감의 목록만 재사용하고 과거 핵심 조합 신호는 내지 않는다.
        screen = judge_screen
        if screen is None and self.config.market == "ALL":
            screen = load_judge_screen(self.config.judge_screen_path, target_date=target_date, allow_previous=True)
            if screen is None:
                raise RuntimeError("500∩500 판정 유니버스 없음")
        collected_etfs, etf_list_failed = _load_collected_etfs(self.config.cache_root, target_date)
        if etf_list_failed:
            self.client.skip_etf_list("수집 때 조회 실패")
        max_stocks = self.config.max_universe_size or _FALLBACK_UNIVERSE_SIZE
        if screen:
            univ = from_judge_screen(screen)
            for market in ("KOSPI", "KOSDAQ"):
                caps = self.client.get_market_cap(market, target_date)
                if "시가총액" in caps:
                    univ.cap_lookup.update(caps["시가총액"].to_dict())
            # 판정 목록에는 ETF 가 없으므로 수집 때 고른 ETF 를 별도로 더한다.
            self._add_etfs(univ, target_date, collected_etfs)
        else:
            logger.warning("판정 유니버스 없음 → 단일 시장 폴백")
            univ = build_universe(
                self.client,
                target_date,
                UniverseFilter(
                    min_market_cap_bil=self.config.min_market_cap_bil,
                    max_market_cap_bil=self.config.max_market_cap_bil,
                    min_daily_volume=self.config.min_daily_volume,
                    market=self.config.market,
                    max_universe_size=max_stocks,
                    max_etf_size=self.config.max_etf_size,
                    etf_names=collected_etfs,
                ),
            )
        logger.info(f"📊 유니버스: {len(univ.tickers)}종목")

        # 1b) 펀더멘털 (PER/ROE/외인비율/naver_url) — 1회 fetch, 후보 metadata에 사후 주입.
        # source 미지원 시 빈 결과 → naver_url만 ticker 패턴으로 채움 (UI 일관성).
        fundamentals_lookup = self._collect_fundamentals(univ.tickers, target_date, "ALL" if screen else self.config.market)

        # 2) OHLCV per-timeframe fetch — disk cache 옵션
        disk = OhlcvDiskCache(self.config.cache_root) if self.config.cache_root else None
        cache = OhlcvCache(self.client, disk=disk)
        ohlcv_by_tf: dict[str, dict[str, pd.DataFrame]] = {}

        # funnel 초기화 (모든 TF 의 fetch 결과 합산)
        funnel: dict[str, Any] = {
            "universe_size": len(univ.tickers),
            "pre_cap_limit_size": univ.pre_cap_limit_size,
            "universe_cap_limit": 500 if screen else max_stocks,
            "fetch_success": 0,
            "fetch_failed": 0,
            "short_bars": 0,
            "fetch_exceptions": Counter(),
            "source_counts": Counter(),
            "per_tf_size": {},
            "low_volatility_etf_excluded": 0,
        }

        for tf in self.config.timeframes:
            tf_data: dict[str, pd.DataFrame] = {}
            for ticker in univ.tickers:
                try:
                    df = self._fetch_for_tf(
                        cache, ticker, tf, start_str, end_str,
                        minute_start_str, funnel,
                    )
                except Exception as e:
                    funnel["fetch_failed"] += 1
                    funnel["fetch_exceptions"][type(e).__name__] += 1
                    logger.debug(f"  {ticker}/{tf} fetch 예외: {e}", exc_info=True)
                    continue

                if df is None or df.empty:
                    funnel["fetch_failed"] += 1
                elif len(df) < 30:
                    funnel["short_bars"] += 1
                else:
                    tf_data[ticker] = df
                    funnel["fetch_success"] += 1

            ohlcv_by_tf[tf] = tf_data
            funnel["per_tf_size"][tf] = len(tf_data)
            logger.info(f"📦 OHLCV/{tf}: {len(tf_data)}종목")

        logger.info(f"💾 cache stats={cache.stats}")

        if self.config.min_etf_volatility_pct > 0:
            low_volatility_etfs: list[tuple[str, float]] = []
            for ticker, df_1d in ohlcv_by_tf.get("1D", {}).items():
                if univ.product_type_lookup.get(ticker) != ProductType.ETF:
                    continue
                volatility_pct = _realized_volatility_pct(df_1d)
                if (
                    volatility_pct is not None
                    and volatility_pct < self.config.min_etf_volatility_pct
                ):
                    low_volatility_etfs.append((ticker, volatility_pct))

            if low_volatility_etfs:
                excluded_tickers = {ticker for ticker, _ in low_volatility_etfs}
                univ.tickers = [
                    ticker for ticker in univ.tickers
                    if ticker not in excluded_tickers
                ]
                for tf_data in ohlcv_by_tf.values():
                    for ticker in excluded_tickers:
                        tf_data.pop(ticker, None)
                funnel["universe_size"] = len(univ.tickers)
                funnel["per_tf_size"] = {
                    tf: len(tf_data) for tf, tf_data in ohlcv_by_tf.items()
                }
                sample = ", ".join(
                    f"{ticker}({volatility_pct:.3f}%)"
                    for ticker, volatility_pct in low_volatility_etfs[:5]
                )
                suffix = "..." if len(low_volatility_etfs) > 5 else ""
                funnel["low_volatility_etf_excluded"] = len(low_volatility_etfs)
                logger.info(
                    f"ETF 저변동성 필터: {len(low_volatility_etfs)}개 제외 "
                    f"(1D 수익률 표준편차 < "
                    f"{self.config.min_etf_volatility_pct:.3f}%, "
                    f"예: {sample}{suffix})"
                )

        # 3) Task 5a: Entry gate 용 Donchian 지표 빌드
        # 3a) 1d regime 분류 (전략별 게이트)
        from core.decision.donchian import compute_donchian
        from core.decision.per_ticker_regime import build_per_ticker_regime_map

        ohlcv_1d = ohlcv_by_tf.get("1D", {})
        per_ticker_regime = build_per_ticker_regime_map(ohlcv_1d)

        # 3b) 1h Donchian (setup quality 점수 산출용)
        ohlcv_1h = ohlcv_by_tf.get("1h", {})
        donchian_1h_by_ticker = {}
        for ticker, df_1h in ohlcv_1h.items():
            d_1h = compute_donchian(df_1h, timeframe="1h")
            donchian_1h_by_ticker[ticker] = d_1h

        # 3b-2) ATR% universe 분포 — holding_recommender modifier 입력
        # (holding feature spec: warm-percolating-cosmos.md)
        # ETF 가 섞이면 주식의 변동성 구간이 바뀌므로 분포를 따로 만든다
        etfs = frozenset(
            t for t in univ.tickers if univ.product_type_lookup.get(t) == ProductType.ETF
        )
        stock_atr: dict[str, float] = {}
        etf_atr: dict[str, float] = {}
        for ticker, df_1d in ohlcv_1d.items():
            if not {"high", "low", "close"}.issubset(df_1d.columns):
                continue
            pct = compute_atr_pct(df_1d, period=14)
            if not pd.isna(pct):
                (etf_atr if ticker in etfs else stock_atr)[ticker] = pct

        # 3c) ScanContext 1회 생성 (모든 TF 포함)
        legacy_ohlcv = ohlcv_by_tf.get("1D", {})
        # universe 는 어떤 TF 라도 데이터 있는 ticker 합집합 (univ.tickers 순서 유지)
        tickers_with_data: set = set()
        for tf_data in ohlcv_by_tf.values():
            tickers_with_data.update(tf_data.keys())
        ctx_universe = tuple(t for t in univ.tickers if t in tickers_with_data)
        # incomplete-bar 가드용 manifest.collected_at 주입 (없으면 None → 가드 비활성)
        ctx_meta: dict = {"judge_screen": judge_screen}
        if self.config.cache_root:
            try:
                import json as _json
                manifest_path = Path(self.config.cache_root) / "manifest.json"
                if manifest_path.exists():
                    ctx_meta["manifest_collected_at"] = _json.loads(
                        manifest_path.read_text()
                    ).get("collected_at")
            except Exception as e:
                logger.debug(f"manifest.collected_at 로드 실패: {e}", exc_info=True)
        ctx = ScanContext(
            target_date=target_date,
            universe=ctx_universe,
            ohlcv=legacy_ohlcv,
            names=univ.name_lookup,
            market_caps=univ.cap_lookup,
            market=self.config.market,
            ohlcv_by_tf=ohlcv_by_tf,
            fundamentals=fundamentals_lookup,
            regime=regime_data,
            per_ticker_regime=per_ticker_regime,  # Task 5a
            donchian_1h_by_ticker=donchian_1h_by_ticker,  # Task 5a
            meta=ctx_meta,
        )

        result = RunResult(
            target_date=target_date,
            universe_size=len(univ.tickers),
            cache_stats=cache.stats,
            funnel_stats=dict(funnel),  # Counter를 일반 dict로 변환
            regime=regime_data,
        )

        # 4) 전략 실행 — strategy 의 self.timeframe 으로 ohlcv_by_tf 슬라이스 자동 선택
        for strat in strategies:
            tf = getattr(strat, "timeframe", "1D")
            try:
                candidates = _scan_by_pool(strat, ctx, self.config.top_n, etfs)
                # 펀더멘털 사후 주입 — 전략 코드 무수정 원칙 (CLAUDE.md).
                # 전략은 metadata에 자체 키를 넣을 수 있고 보존된다 (update 만 함).
                for cand in candidates:
                    cand.metadata.update(fundamentals_lookup.get(cand.ticker, {
                        "per": None, "per_negative": False,
                        "roe": None, "foreign_pct": None,
                        "naver_url": naver_detail_url(cand.ticker),
                    }))
                    # PR-B: ProductType 메타 주입 — 풀 분리·NOT_APPLICABLE 분기 동력
                    # 스캔 유니버스 밖 종목(핵심 조합)은 전략이 채운 값을 유지한다
                    _product_type = univ.product_type_lookup.get(cand.ticker)
                    if _product_type is not None:
                        cand.metadata["product_type"] = _product_type.value
                    else:
                        cand.metadata.setdefault("product_type", ProductType.UNKNOWN.value)
                    # PR-D: 거래가능성 메타 주입 — 1D OHLCV 에서 거래대금·일중변동폭 계산
                    _ohlcv_1d = ohlcv_by_tf.get("1D", {}).get(cand.ticker)
                    _enrich_tradability(cand, _ohlcv_1d)
                    # 랭킹 factor 주입 — 모든 TF 후보에 1D 기준 momentum_3m + liquidity 계산.
                    # 인트라데이 후보도 1D 풀에서 공정 비교 가능하도록 동일 메트릭 사용.
                    cand.metadata["momentum_3m"] = _compute_momentum_3m(_ohlcv_1d)
                    _mkt = (cand.market_cap_bil or 0.0) * 1e9
                    _vol = cand.metadata.get("value_traded_20d_avg")
                    if _mkt and _vol:
                        cand.metadata["liquidity"] = _compute_liquidity_score(_mkt, _vol)
                    # holding_recommender modifier 입력 — runner 가 ctx 라벨을 candidate 에 사후 주입
                    cand.metadata["per_ticker_regime"] = per_ticker_regime.get(
                        cand.ticker, "MIXED",
                    )
                    atr_distribution = etf_atr if cand.ticker in etfs else stock_atr
                    cand.metadata["atr_bucket"] = bucket_atr(
                        atr_distribution.get(cand.ticker), atr_distribution,
                    )
                # MAX effect 가드 — 메타 주입 루프 종료 후 일괄 필터 (R1-1: 루프 내 변형 금지)
                candidates = [c for c in candidates if _apply_max_guard(
                    c, ohlcv_by_tf.get("1D", {}).get(c.ticker))]
                # 추세 추종 전략의 인버스 상품 제외 (방향 반대 → 진입 논리 충돌)
                candidates = _drop_inverse_for_trend(strat.name, candidates)
                result.candidates_by_strategy_tf[(strat.name, tf)] = candidates
                # legacy 1D alias
                if tf == "1D":
                    result.candidates_by_strategy[strat.name] = candidates
                logger.info(f"✅ {strat.name}/{tf}: 후보 {len(candidates)}개")

                # fallback: 주식 후보가 0개면 완화 버전 순차 시도. ETF 후보만 있어도 주식은 다시 찾는다.
                # ETF 후보를 이미 찾았으면 완화 버전은 주식만 스캔한다 (같은 ETF 중복 신호 방지).
                etf_found = any(c.ticker in etfs for c in candidates)
                stock_found = any(c.ticker not in etfs for c in candidates)
                if not stock_found and fallbacks and strat.name in fallbacks:
                    stock_ctx = replace(ctx, universe=tuple(t for t in ctx.universe if t not in etfs))
                    for fb_strat in fallbacks[strat.name]:
                        fb_tf = getattr(fb_strat, "timeframe", "1D")
                        try:
                            fb_candidates = (
                                list(fb_strat.scan(stock_ctx, self.config.top_n)) if etf_found
                                else _scan_by_pool(fb_strat, ctx, self.config.top_n, etfs)
                            )
                            for cand in fb_candidates:
                                cand.metadata.update(fundamentals_lookup.get(cand.ticker, {
                                    "per": None, "roe": None, "foreign_pct": None,
                                    "naver_url": naver_detail_url(cand.ticker),
                                }))
                                # ETF 표시가 없으면 가상 계좌가 주식으로 오인한다
                                if cand.ticker in etfs:
                                    cand.metadata["product_type"] = ProductType.ETF.value
                                _fb_ohlcv_1d = ohlcv_by_tf.get("1D", {}).get(cand.ticker)
                                _enrich_tradability(cand, _fb_ohlcv_1d)
                                cand.metadata["momentum_3m"] = _compute_momentum_3m(_fb_ohlcv_1d)
                                _fb_mkt = (cand.market_cap_bil or 0.0) * 1e9
                                _fb_vol = cand.metadata.get("value_traded_20d_avg")
                                if _fb_mkt and _fb_vol:
                                    cand.metadata["liquidity"] = _compute_liquidity_score(_fb_mkt, _fb_vol)
                                cand.metadata["per_ticker_regime"] = per_ticker_regime.get(
                                    cand.ticker, "MIXED",
                                )
                                atr_distribution = etf_atr if cand.ticker in etfs else stock_atr
                                cand.metadata["atr_bucket"] = bucket_atr(
                                    atr_distribution.get(cand.ticker), atr_distribution,
                                )
                            # MAX effect 가드 — fallback 경로에도 동일 적용
                            fb_candidates = [c for c in fb_candidates if _apply_max_guard(
                                c, ohlcv_by_tf.get("1D", {}).get(c.ticker))]
                            result.candidates_by_strategy_tf[(fb_strat.name, fb_tf)] = fb_candidates
                            if fb_tf == "1D":
                                result.candidates_by_strategy[fb_strat.name] = fb_candidates
                            logger.info(f"  ↳ fallback {fb_strat.name}/{fb_tf}: 후보 {len(fb_candidates)}개")
                            etf_found = etf_found or any(c.ticker in etfs for c in fb_candidates)
                            if any(c.ticker not in etfs for c in fb_candidates):
                                break
                        except Exception as e:
                            logger.exception(f"❌ fallback {fb_strat.name}/{fb_tf} 실패")
                            result.errors[fb_strat.name] = str(e)
            except Exception as e:
                logger.exception(f"❌ {strat.name}/{tf} 실패")
                result.errors[strat.name] = str(e)

        return result

    def _add_etfs(
        self, univ: UniverseResult, target_date: str, collected_etfs: dict[str, str] | None,
    ) -> None:
        """판정 주식 목록에 ETF 를 더한다. 실패해도 주식 스캔은 계속한다."""
        if self.config.max_etf_size <= 0:
            return
        try:
            # 네이버 ETF 는 KOSPI 목록에 합쳐져 있다. 빈 allowed_codes 로 주식을 모두 뺀다.
            etfs = build_universe(
                self.client,
                target_date,
                UniverseFilter(
                    market="KOSPI",
                    max_etf_size=self.config.max_etf_size,
                    allowed_codes=frozenset(),
                    etf_names=collected_etfs,
                ),
            )
        except Exception as e:  # noqa: BLE001 - 외부 조회·파싱 오류 종류와 무관하게 주식 스캔은 계속한다
            logger.warning(f"ETF 유니버스 구성 실패, 주식만 스캔: {e}")
            return
        known = set(univ.tickers)
        for ticker in etfs.tickers:
            if ticker in known:
                continue
            univ.tickers.append(ticker)
            univ.name_lookup[ticker] = etfs.name_lookup.get(ticker, ticker)
            univ.product_type_lookup[ticker] = ProductType.ETF
            if ticker in etfs.cap_lookup:
                univ.cap_lookup[ticker] = etfs.cap_lookup[ticker]
        univ.pre_cap_limit_size += etfs.pre_cap_limit_size

    def _collect_fundamentals(
        self, tickers: list[str], target_date: str, market: str,
    ) -> dict[str, dict]:
        """
        펀더멘털 1회 fetch 후 ticker별 dict로 정규화.

        - source가 데이터를 주면 per/roe/foreign_pct를 그대로 (None 가능)
        - 미지원/실패: 모든 ticker에 None
        - naver_url: 항상 ticker 기반 패턴 (UI 일관성)
        """
        try:
            df = self.client.get_fundamentals(market, target_date)
        except Exception as e:
            logger.warning(f"펀더멘털 fetch 실패: {e}", exc_info=True)
            df = pd.DataFrame()

        out: dict[str, dict] = {}
        for ticker in tickers:
            row = df.loc[ticker].to_dict() if (not df.empty and ticker in df.index) else {}
            out[ticker] = {
                "per": _none_if_nan(row.get("per")),
                "per_negative": bool(row.get("per_negative", False)),  # PR-A 적자 플래그
                "roe": _none_if_nan(row.get("roe")),
                "foreign_pct": _none_if_nan(row.get("foreign_pct")),
                "naver_url": row.get("naver_url") or naver_detail_url(ticker),
            }
        return out

    def _fetch_for_tf(
        self,
        cache: OhlcvCache,
        ticker: str,
        tf: str,
        start_str: str,
        end_str: str,
        minute_start_str: str,
        funnel: dict[str, Any],
    ) -> pd.DataFrame | None:
        """단일 ticker × 단일 tf 의 DataFrame 반환. resample 분기 처리."""
        if tf == "1D":
            source, df = cache.get_or_fetch_with_source(
                ticker, start_str, end_str, timeframe="1D"
            )
            funnel["source_counts"][source] += 1
            return df
        if tf == "1W":
            source, df_d = cache.get_or_fetch_with_source(
                ticker, start_str, end_str, timeframe="1D"
            )
            funnel["source_counts"][source] += 1
            return resample_to(df_d, "1W") if not df_d.empty else df_d
        if tf in ("1h", "2h", "4h"):
            # 분봉 end 는 YYYYMMDD2359 — 그 날 분봉 raw 끝까지 포함 (장중 미완료 분봉도)
            minute_end = f"{end_str}2359"
            source, df_m = cache.get_or_fetch_with_source(
                ticker, minute_start_str, minute_end, timeframe="1m"
            )
            funnel["source_counts"][source] += 1
            return resample_to(df_m, tf) if not df_m.empty else df_m
        raise ValueError(f"unsupported timeframe: {tf}")


def _classify_zero_candidate(result: RunResult) -> str:
    """
    후보 0개 결과의 funnel_stats 를 보고 4 분류 중 하나 반환.

    분류:
      - FETCH_FAILURE: fetch_failed 가 fetch_success 의 50% 초과 (네트워크/API 장애)
      - UNIVERSE_TOO_SMALL: fetch_success < 50 (시총 필터 과다)
      - NORMAL_NO_SIGNAL: 정상 작동 but 5조건 AND 미충족 (자연 시장에서 흔함)
    """
    f = result.funnel_stats
    fetch_success = f.get("fetch_success", 0)
    fetch_failed = f.get("fetch_failed", 0)
    if fetch_failed > max(fetch_success, 1) * 0.5:
        return "FETCH_FAILURE"
    if fetch_success < 50:
        return "UNIVERSE_TOO_SMALL"
    return "NORMAL_NO_SIGNAL"
