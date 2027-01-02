"""종목 상세 P1 코어: 5축 정의와 실측 차트 저장본(거래량 결측·선행 봉)."""
from __future__ import annotations

import os
from collections import Counter
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd

from core.engine.judge.definitions import ALL_SCREEN_DEFS, condition_axis
from core.llm_state import daily_snapshot
from scripts.build_judge import build_algorithms

KST = ZoneInfo("Asia/Seoul")


def test_condition_axis_mapping_counts() -> None:
    axes = Counter(condition_axis(d.id) for d in ALL_SCREEN_DEFS)
    # 스캔 3종(S1·S6·S7, 추세)을 더하면 49/10/7/13/1 = 80개다.
    assert axes == {"trend": 46, "flow": 10, "momentum": 7, "value": 13, "risk": 1}
    assert condition_axis("S1") == condition_axis("S6") == condition_axis("S7") == "trend"
    assert condition_axis("K50") == "risk"


def test_build_algorithms_includes_axis() -> None:
    algorithms = build_algorithms([])
    assert len(algorithms) == 77
    assert all(a["axis"] == condition_axis(a["id"]) for a in algorithms)


def test_daily_snapshot_keeps_close_with_missing_volume_and_119_bars(tmp_path: Path) -> None:
    index = pd.bdate_range(end="2026-12-28", periods=140)
    volume = [1000.0] * 140
    volume[-1] = float("nan")   # 거래량 결측: 종가는 유지, 거래량은 미제공
    volume[-2] = 0.0            # 실제 거래량 0
    frame = pd.DataFrame({
        "open": 9900.0, "high": 10100.0, "low": 9800.0,
        "close": [10000.0 + i for i in range(140)], "volume": volume,
    }, index=index)
    # OHLC 일부 결측이어도 종가선에는 쓸 수 있다.
    frame.loc[index[-3], "open"] = float("nan")
    folder = tmp_path / "1D"
    folder.mkdir()
    path = folder / "000010.parquet"
    frame.to_parquet(path)
    saved = datetime(2026, 12, 28, 16, 0, tzinfo=KST)
    os.utime(path, (saved.timestamp(), saved.timestamp()))

    result = daily_snapshot(tmp_path, "000010", datetime(2026, 12, 28, 17, 0, tzinfo=KST))
    assert result is not None
    bars = result["bars"]
    assert len(bars) == 119  # 60일 화면 + MA60 선행 59봉
    assert bars[-1]["close"] == 10139 and bars[-1]["volume"] is None
    assert bars[-2]["volume"] == 0
    assert bars[-3]["close"] == 10137
    assert [b["date"] for b in bars] == sorted(b["date"] for b in bars)
