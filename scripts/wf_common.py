"""scripts/wf_common.py — WF 스크립트 공용 헬퍼 (일봉 이력 로드 + 전략 6·7 factory)."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd  # noqa: E402

from strategies.strategy_seven_cfi import (  # noqa: E402
    StrategySevenCfi,
    StrategySevenConfig,
)
from strategies.strategy_six_channel_grid import (  # noqa: E402
    StrategySixChannelGrid,
    StrategySixConfig,
)


def load_history(cache_root: Path) -> dict[str, pd.DataFrame]:
    """`{cache_root}/1D/*.parquet` → {ticker: df}."""
    files = sorted((cache_root / "1D").glob("*.parquet"))
    data: dict[str, pd.DataFrame] = {}
    for f in files:
        df = pd.read_parquet(f)
        if not isinstance(df.index, pd.DatetimeIndex):
            df.index = pd.to_datetime(df.index)
        data[f.stem] = df
    return data


def _s6_factory(params: dict):
    base = StrategySixConfig()
    merged = {**base.__dict__, **params}
    return StrategySixChannelGrid(config=StrategySixConfig(**merged), timeframe="1D")


def _s7_factory(params: dict):
    base = StrategySevenConfig()
    merged = {**base.__dict__, **params}
    return StrategySevenCfi(config=StrategySevenConfig(**merged), timeframe="1D")
