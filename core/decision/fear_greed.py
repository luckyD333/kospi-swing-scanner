"""Fear & Greed Index 컴포지트.

4 components (Momentum + Breadth + Volatility + Trend) 동일가중 평균으로 0-100 단일
score 를 산출한다. Momentum, Breadth, Volatility 는 90 일 시계열의 percentile rank 로
정규화 (Volatility 는 역방향: 변동성 상승 = fear). Trend 는 KOSPI 가 125 일 평균에서
떨어진 비율의 250 일 percentile rank 이며, 지수 일봉이 없으면 빼고 평균한다. 단계 라벨 (Extreme Fear / Fear / Neutral / Greed /
Extreme Greed) 은 CNN F&G 와 동일한 구간을 사용.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import numpy as np
import pandas as pd

from core.store.files import read_json_file, read_parquet_file

logger = logging.getLogger(__name__)

_MIN_CONSTITUENTS = 10
# 하루 상승 종목 비율은 10~90% 를 매일 오가므로 최근 5거래일 평균을 쓴다.
_UP_RATIO_WINDOW = 5
# 90일만 비교하면 하락장 안의 반등도 탐욕으로 나오므로 추세는 약 1년과 비교한다.
_TREND_MA_WINDOW = 125
_TREND_LOOKBACK = 250


def percentile_rank(history: Iterable[float], target: float | None) -> float:
    """target 이 history 분포에서 차지하는 백분위 (0-100, 동점은 절반 반영).

    history 가 비어있거나 target 이 None/NaN 이면 50 (중립).
    """
    if target is None or (isinstance(target, float) and np.isnan(target)):
        return 50.0
    arr = np.asarray(
        [v for v in history if v is not None and not (isinstance(v, float) and np.isnan(v))],
        dtype=float,
    )
    if arr.size == 0:
        return 50.0
    rank = ((arr < target).sum() + 0.5 * (arr == target).sum()) / arr.size * 100.0
    return float(rank)


def score_to_label(score: float) -> str:
    """0-100 score → 5단계 라벨.

    경계: 0–24 Extreme Fear / 25–44 Fear / 45–55 Neutral / 56–74 Greed / 75–100 Extreme Greed.
    """
    if score < 25:
        return "Extreme Fear"
    if score < 45:
        return "Fear"
    if score <= 55:
        return "Neutral"
    if score < 75:
        return "Greed"
    return "Extreme Greed"


@dataclass
class FearGreedSnapshot:
    """단일 시점 fear/greed 결과."""

    score: float
    label: str
    components: dict[str, float]
    history: list[dict[str, float | str]]


def _last_and_history(s: pd.Series, lookback: int) -> tuple[float, np.ndarray]:
    """series 의 마지막 값과 그 직전 lookback 일 history 분리."""
    if len(s) == 0:
        return float("nan"), np.empty(0)
    target = float(s.iloc[-1])
    start = max(0, len(s) - lookback - 1)
    history = s.iloc[start:-1].to_numpy(dtype=float)
    return target, history


def compute_components(
    momentum_series: pd.Series,
    breadth_series: pd.Series,
    volatility_series: pd.Series,
    *,
    lookback: int = 90,
) -> dict[str, float]:
    """각 series 의 last 값을 90 일 percentile rank 로 변환한 component score.

    - momentum_series: HMM regime score (0-100)
    - breadth_series: (up_ratio + above_ma20_ratio) / 2 (0-1 또는 0-100)
    - volatility_series: 시장 실현변동성

    Volatility 는 invert (`100 − rank`) — 변동성↑ = fear.
    """
    mom_t, mom_hist = _last_and_history(momentum_series, lookback)
    brd_t, brd_hist = _last_and_history(breadth_series, lookback)
    vol_t, vol_hist = _last_and_history(volatility_series, lookback)

    momentum = percentile_rank(mom_hist, mom_t)
    breadth = percentile_rank(brd_hist, brd_t)
    volatility = 100.0 - percentile_rank(vol_hist, vol_t)

    return {
        "momentum": round(momentum, 1),
        "breadth": round(breadth, 1),
        "volatility": round(volatility, 1),
    }


def composite(components: dict[str, float]) -> float:
    """component 동일가중 평균."""
    return float(np.mean(list(components.values())))


def compute_trend_scores(index_close: pd.Series) -> pd.Series:
    """KOSPI 종가의 125일 평균 대비 이격률을 직전 250일 percentile rank 로 변환한다."""
    close = index_close.dropna().sort_index()
    gap = (close / close.rolling(_TREND_MA_WINDOW).mean() - 1.0).dropna()
    values = gap.to_numpy(dtype=float)
    return pd.Series(
        [
            round(percentile_rank(values[i - _TREND_LOOKBACK:i], values[i]), 1)
            for i in range(_TREND_LOOKBACK, len(values))
        ],
        index=gap.index[_TREND_LOOKBACK:],
        dtype=float,
    )


def compute_with_history(
    momentum_series: pd.Series,
    breadth_series: pd.Series,
    volatility_series: pd.Series,
    *,
    lookback: int = 90,
    history_window: int = 30,
    trend_scores: pd.Series | None = None,
) -> FearGreedSnapshot:
    """현재 score + 직전 history_window 일 sparkline.

    trend_scores 가 표시 구간 전체를 덮지 못하면 날짜마다 구성이 달라지지 않도록
    모든 날짜에서 trend 를 뺀다.

    각 시점의 score 는 그 시점까지의 시계열 슬라이스로 동일 알고리즘 재계산
    (backfill = realtime 알고리즘).
    """
    aligned = pd.concat(
        {"momentum": momentum_series, "breadth": breadth_series, "volatility": volatility_series},
        axis=1, join="inner",
    ).dropna().sort_index()

    if len(aligned) <= lookback:
        return FearGreedSnapshot(
            score=50.0,
            label="Neutral",
            components={"momentum": 50.0, "breadth": 50.0, "volatility": 50.0},
            history=[],
        )

    target_dates = aligned.index[lookback:][-history_window:]
    history: list[dict[str, float | str]] = []
    last_components: dict[str, float] = {}
    trend: pd.Series | None = None
    if trend_scores is not None and not trend_scores.empty:
        trend = trend_scores.reindex(target_dates, method="ffill")
    if trend is None or trend.isna().any():
        logger.warning("[fear_greed] KOSPI 지수 이력 부족: trend 를 빼고 계산")
        trend = None

    for d in target_dates:
        comps = compute_components(
            aligned.loc[:d, "momentum"],
            aligned.loc[:d, "breadth"],
            aligned.loc[:d, "volatility"],
            lookback=lookback,
        )
        if trend is not None:
            comps["trend"] = float(trend.loc[d])
        score_d = composite(comps)
        history.append({"date": pd.Timestamp(d).strftime("%Y-%m-%d"), "score": round(score_d, 1)})
        last_components = comps

    current_score = float(history[-1]["score"])
    return FearGreedSnapshot(
        score=current_score,
        label=score_to_label(current_score),
        components=last_components,
        history=history,
    )


def _normalize_dates(idx: pd.Index) -> pd.DatetimeIndex:
    """timezone-aware/naive 무관 일자 단위 DatetimeIndex 로 정규화 (intersection 안전)."""
    dt = pd.to_datetime(idx)
    if getattr(dt, "tz", None) is not None:
        dt = dt.tz_localize(None)
    return dt.normalize()


def _load_momentum_history(cache_root: Path) -> pd.Series:
    """regime_analysis.json 의 history 에서 momentum (regime score) 시계열."""
    path = cache_root / "regime_analysis.json"
    if not path.exists():
        return pd.Series(dtype=float)
    try:
        data = read_json_file(path)
        history = data.get("history") or []
        if not history:
            return pd.Series(dtype=float)
        dates = _normalize_dates(pd.Index([h["date"] for h in history]))
        scores = [float(h["score"]) for h in history]
        return pd.Series(scores, index=dates).sort_index()
    except Exception as e:
        logger.warning(f"momentum history 로드 실패: {e}")
        return pd.Series(dtype=float)


def _load_universe_closes(
    cache_root: Path, tickers: list[str]
) -> pd.DataFrame:
    """주식 universe 전체 ticker의 1D close를 로드한다."""
    closes: dict[str, pd.Series] = {}
    for ticker in tickers:
        path = cache_root / "1D" / f"{ticker}.parquet"
        if not path.exists():
            continue
        try:
            df = read_parquet_file(path)
            if df.empty or "close" not in df.columns:
                continue
            s = df["close"].copy()
            s.index = _normalize_dates(s.index)
            closes[ticker] = s
        except Exception:
            continue

    if not closes:
        return pd.DataFrame()

    return pd.DataFrame(closes).sort_index()


def _compute_breadth_from_closes(close_df: pd.DataFrame) -> pd.Series:
    """1D close 로 breadth 시계열을 계산한다.

    상승 종목 비율(최근 5거래일 평균)과 20일선 위 종목 비율의 평균이다.
    """
    if close_df.empty:
        return pd.Series(dtype=float)

    returns = close_df.pct_change(fill_method=None)
    up_ratio = returns.gt(0).where(returns.notna()).mean(axis=1)
    ma20 = close_df.rolling(window=20, min_periods=20).mean()
    valid_ma20 = close_df.notna() & ma20.notna()
    above_ma20 = close_df.gt(ma20).where(valid_ma20).mean(axis=1)
    returns_ok = returns.notna().mean(axis=1).ge(0.80)
    coverage_ok = returns_ok & valid_ma20.mean(axis=1).ge(0.80)
    up_ratio = up_ratio.where(returns_ok).rolling(_UP_RATIO_WINDOW, min_periods=1).mean()
    return ((up_ratio + above_ma20) / 2.0).loc[coverage_ok].dropna()


def build_fear_greed_payload(
    cache_root: Path,
    tickers: list[str],
    *,
    volatility_series: pd.Series,
    index_close: pd.Series | None = None,
    target_date: str | None = None,
    lookback: int = 90,
    history_window: int = 30,
) -> dict | None:
    """주식 universe와 공유 시장 변동성으로 F&G snapshot을 생성한다.

    regime_analysis.json, 1D close, volatility_series 중 하나라도 부족하거나
    수집 대상일을 포함한 공통 이력이 lookback+1 미만이면 None을 반환한다.
    index_close(KOSPI 일봉 종가)가 없거나 짧으면 trend 만 빼고 계산한다.
    """
    cache_root = Path(cache_root)
    momentum = _load_momentum_history(cache_root)
    close_df = _load_universe_closes(cache_root, tickers)
    if close_df.shape[1] < _MIN_CONSTITUENTS:
        logger.info(
            f"[fear_greed] 구성 종목 부족: {close_df.shape[1]} < {_MIN_CONSTITUENTS}"
        )
        return None
    breadth = _compute_breadth_from_closes(close_df)
    volatility = volatility_series
    target = pd.Timestamp(target_date) if target_date is not None else None
    if target is not None:
        momentum = momentum.loc[:target]
        breadth = breadth.loc[:target]
        volatility = volatility.loc[:target]

    trend_scores: pd.Series | None = None
    if index_close is not None and not index_close.empty:
        close = index_close.copy()
        close.index = _normalize_dates(close.index)
        trend_scores = compute_trend_scores(close)

    snap = compute_with_history(
        momentum, breadth, volatility,
        lookback=lookback, history_window=history_window, trend_scores=trend_scores,
    )
    if not snap.history or (
        target is not None and snap.history[-1]["date"] != target.strftime("%Y-%m-%d")
    ):
        logger.info(f"[fear_greed] 대상일 또는 공통 이력 부족: {target_date=}")
        return None
    return {
        "score": snap.score,
        "label": snap.label,
        "components": snap.components,
        "history": snap.history,
        "status": "informational",
    }
