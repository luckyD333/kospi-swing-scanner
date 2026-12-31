"""yfinance VIX 수집. DATA_SOURCE 일괄 설정의 대상이 아닌 고정 공급처다."""
from __future__ import annotations

import logging

import pandas as pd

logger = logging.getLogger(__name__)


def fetch_vix() -> dict | None:
    """VIX 현재값·등락률. 실패 시 None."""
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


def fetch_vix_history(period: str = "6mo") -> pd.DataFrame | None:
    """^VIX close history. market axes CRISIS 판정 입력.

    Returns: pandas.DataFrame(columns=['close'], index=date) or None on failure.
    """
    try:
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
