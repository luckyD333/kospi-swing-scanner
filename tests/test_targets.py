"""
test_targets.py — PR-G: T1/T2 차별화 + T2 gap collapse 검증.

검증 항목:
  1. 평균 회귀(strategy_one): T1 = 20MA, T2 = 20MA + 1σ
  2. T2-T1 < 1.5% → signals_builder 에서 target_2=None
  3. target_*_rationale metadata 키 존재
"""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent))

from backtest_engine.scenarios import ScenarioBuilder
from core.strategy_base import ScanContext
from output.models import Fundamentals, Flow, MarketSnapshot, TickerSnapshot
from output.signals_builder import build_signals_payload
from strategies.strategy_one_d_v2 import StrategyOneDv2


# ============================================================================
# 공통 헬퍼
# ============================================================================

def _make_ctx(ticker_dfs: dict[str, pd.DataFrame]) -> ScanContext:
    return ScanContext(
        target_date="20260418",
        universe=tuple(ticker_dfs.keys()),
        ohlcv=ticker_dfs,
        names={t: t for t in ticker_dfs},
        market_caps={t: 5_000 * 1e8 for t in ticker_dfs},
        market="KOSPI",
    )


# ============================================================================
# 평균 회귀 (strategy_one) T1/T2
# ============================================================================

def test_mean_reversion_t1_is_20ma():
    """T1 ≈ 20MA — 평균 회귀 첫 번째 목표는 20일 이동평균."""
    scenario = ScenarioBuilder.perfect_double_bottom(seed=42)
    df = scenario.df.iloc[:33]
    ctx = _make_ctx({"MR": df})
    cands = StrategyOneDv2().scan(ctx, top_n=5)
    assert cands

    c = cands[0]
    sma_20 = float(df["close"].iloc[-20:].mean())
    expected_t1 = sma_20

    # tick 반올림 오차(최대 100원) 허용
    assert abs(c.target_1 - expected_t1) <= 100, (
        f"target_1={c.target_1}, expected≈{expected_t1:.1f}"
    )


def test_mean_reversion_t2_is_20ma_plus_1sigma():
    """T2 ≈ 20MA + 1σ — 평균 회귀 오버슈트 목표."""
    scenario = ScenarioBuilder.perfect_double_bottom(seed=42)
    df = scenario.df.iloc[:33]
    ctx = _make_ctx({"MR": df})
    cands = StrategyOneDv2().scan(ctx, top_n=5)
    assert cands

    c = cands[0]
    sma_20 = float(df["close"].iloc[-20:].mean())
    std_20 = float(df["close"].iloc[-20:].std(ddof=1))
    expected_t2 = sma_20 + std_20

    assert abs(c.target_2 - expected_t2) <= 100, (
        f"target_2={c.target_2}, expected≈{expected_t2:.1f}"
    )


def test_mean_reversion_t2_gte_t1():
    """T2 ≥ T1 항상 보장."""
    for seed in [42, 7, 99]:
        scenario = ScenarioBuilder.perfect_double_bottom(seed=seed)
        df = scenario.df.iloc[:33]
        ctx = _make_ctx({f"MR{seed}": df})
        cands = StrategyOneDv2().scan(ctx, top_n=5)
        for c in cands:
            assert c.target_2 >= c.target_1, f"seed={seed}: T2={c.target_2} < T1={c.target_1}"


# ============================================================================
# T2 gap collapse (signals_builder)
# ============================================================================

def _make_snapshot(ticker: str = "TEST01") -> MarketSnapshot:
    return MarketSnapshot(
        schema_version="1.0",
        generated_at="2026-05-07T22:00:00+09:00",
        source={},
        market_indices={},
        tickers={ticker: TickerSnapshot(
            ticker=ticker, name="테스트종목",
            current_price=10000, change_pct=0.0, volume=100_000,
            market_cap_krw=500_000_000_000,
            fundamentals=Fundamentals(),
            flow=Flow(),
        )},
    )


def _make_mock_candidate(
    ticker: str = "TEST01",
    entry: int = 10000,
    stop: int = 9750,
    t1: int = 10150,
    t2: int | None = 10250,
) -> MagicMock:
    c = MagicMock()
    c.ticker = ticker
    c.name = "테스트종목"
    c.score = 500.0
    c.timeframe = "1D"
    c.entry_price = entry
    c.stop_loss = stop
    c.target_1 = t1
    c.target_2 = t2
    c.signal_date = None
    c.metadata = {"rr_ratio": 2.0, "rr_band": "sweet", "atr_14": 200}
    return c


def test_t2_t1_gap_collapse_below_1_5pct():
    """T2-T1 < 1.5% × entry → signals_builder 에서 target_2=None."""
    # entry=10000, T1=10100, T2=10200 → gap=100 = 1.0% < 1.5% → collapse
    snap = _make_snapshot()
    c = _make_mock_candidate(entry=10000, stop=9750, t1=10100, t2=10200)
    payload = build_signals_payload(snap, {"strategy_one_d_v2": [c]})
    assert payload.signals
    assert payload.signals[0].trade_plan.target_2 is None, (
        "T2-T1=100 (1.0% of 10000) < 1.5% → target_2 should be None"
    )


def test_t2_t1_gap_preserved_above_1_5pct():
    """T2-T1 ≥ 1.5% × entry → target_2 유지."""
    # entry=10000, T1=10100, T2=10300 → gap=200 = 2.0% ≥ 1.5% → 유지
    snap = _make_snapshot()
    c = _make_mock_candidate(entry=10000, stop=9750, t1=10100, t2=10300)
    payload = build_signals_payload(snap, {"strategy_one_d_v2": [c]})
    assert payload.signals
    assert payload.signals[0].trade_plan.target_2 == 10300


# ============================================================================
# target_*_rationale metadata
# ============================================================================

def test_mean_reversion_target_rationale_in_metadata():
    """평균 회귀 Candidate 에 target_1_rationale / target_2_rationale 존재."""
    scenario = ScenarioBuilder.perfect_double_bottom(seed=42)
    df = scenario.df.iloc[:33]
    ctx = _make_ctx({"MR": df})
    cands = StrategyOneDv2().scan(ctx, top_n=5)
    assert cands
    c = cands[0]
    assert "target_1_rationale" in c.metadata, "target_1_rationale 키 부재"
    assert "target_2_rationale" in c.metadata, "target_2_rationale 키 부재"
    assert c.metadata["target_1_rationale"] == "20MA 회귀 가격"
    assert c.metadata["target_2_rationale"] == "20MA + 1σ"
