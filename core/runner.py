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

import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd

from .cache.ohlcv_disk import OhlcvDiskCache
from .cache.resampler import resample_to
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
from .universe import UniverseFilter, build_universe, from_judge_screen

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


@dataclass
class RunnerConfig:
    """Runner 실행 설정."""
    market: str = "KOSPI"
    min_market_cap_bil: float = 5000.0
    max_market_cap_bil: float = 30000.0
    min_daily_volume: int = 100_000
    lookback_days: int = 600  # 1W 전략 80봉 = 약 560 캘린더일
    top_n: int = 20
    max_universe_size: int = 100
    max_etf_size: int = 30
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
        if screen:
            univ = from_judge_screen(screen)
            for market in ("KOSPI", "KOSDAQ"):
                caps = self.client.get_market_cap(market, target_date)
                if "시가총액" in caps:
                    univ.cap_lookup.update(caps["시가총액"].to_dict())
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
                    max_universe_size=self.config.max_universe_size,
                    max_etf_size=self.config.max_etf_size,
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
            "universe_cap_limit": 500 if screen else self.config.max_universe_size or 0,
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
        atr_distribution: dict[str, float] = {}
        for ticker, df_1d in ohlcv_1d.items():
            if not {"high", "low", "close"}.issubset(df_1d.columns):
                continue
            pct = compute_atr_pct(df_1d, period=14)
            if not pd.isna(pct):
                atr_distribution[ticker] = pct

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
                candidates = strat.scan(ctx, self.config.top_n)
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

                # fallback: 0개면 완화 버전 순차 시도
                if not candidates and fallbacks and strat.name in fallbacks:
                    for fb_strat in fallbacks[strat.name]:
                        fb_tf = getattr(fb_strat, "timeframe", "1D")
                        try:
                            fb_candidates = fb_strat.scan(ctx, self.config.top_n)
                            for cand in fb_candidates:
                                cand.metadata.update(fundamentals_lookup.get(cand.ticker, {
                                    "per": None, "roe": None, "foreign_pct": None,
                                    "naver_url": naver_detail_url(cand.ticker),
                                }))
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
                            if fb_candidates:
                                break
                        except Exception as e:
                            logger.exception(f"❌ fallback {fb_strat.name}/{fb_tf} 실패")
                            result.errors[fb_strat.name] = str(e)
            except Exception as e:
                logger.exception(f"❌ {strat.name}/{tf} 실패")
                result.errors[strat.name] = str(e)

        return result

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
