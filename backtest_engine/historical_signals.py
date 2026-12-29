from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass
class SignalRecord:
    strategy: str
    ticker: str
    signal_date: pd.Timestamp
    score: float        # 0~1 신뢰도 (rank_bucket 계산에 사용)
    entry_price: float  # 당일 open 근처 진입 희망가


class HistoricalSignalGenerator:
    """전략별 역사적 신호 추출기 (rolling window, no network)."""

    STRATEGY_NAMES = [
        "strategy_one",
    ]

    def __init__(self, min_lookback: int = 25) -> None:
        self.min_lookback = min_lookback

    def extract(
        self,
        strategy_name: str,
        ohlcv_map: dict[str, pd.DataFrame],
    ) -> list[SignalRecord]:
        """캐시 1D OHLCV에서 전략 신호를 rolling으로 추출."""
        extractor = {
            "strategy_one": self._extract_strategy_one,
        }.get(strategy_name)
        if extractor is None:
            return []
        try:
            return extractor(ohlcv_map)
        except Exception as e:
            print(f"[warning] {strategy_name} 신호 추출 실패: {e}")
            return []

    # ── Strategy 1: RSI + BB 쌍바닥 ─────────────────────────────────────────

    def _extract_strategy_one(self, ohlcv_map: dict[str, pd.DataFrame]) -> list[SignalRecord]:
        from backtest_engine.strategy import StrategyD, StrategyDConfig

        strategy = StrategyD(config=StrategyDConfig(min_lookback_bars=self.min_lookback))
        records: list[SignalRecord] = []
        for ticker, df in ohlcv_map.items():
            try:
                prepared = strategy.prepare(df)
                for idx in range(self.min_lookback, len(prepared)):
                    sig = strategy.check_entry(prepared, idx, ticker=ticker)
                    if sig is not None:
                        records.append(
                            SignalRecord(
                                strategy="strategy_one",
                                ticker=ticker,
                                signal_date=prepared.index[idx],
                                score=float(sig.confidence),
                                entry_price=float(sig.entry_price),
                            )
                        )
            except Exception:
                continue
        return records
