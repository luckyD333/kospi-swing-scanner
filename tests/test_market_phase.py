"""core/decision/market_phase.py — KOSPI 장세(큰 흐름 + 세부 장세) 판정 테스트."""
from __future__ import annotations

import numpy as np
import pandas as pd

from core.decision.market_phase import (
    build_market_phase,
    classify_stages,
    merge_runs,
)


def _series(values: list[float], start: str = "2020-01-01") -> pd.Series:
    idx = pd.bdate_range(start, periods=len(values))
    return pd.Series(values, index=idx, dtype=float)


def _path(*legs: tuple[int, float], start_price: float = 1000.0) -> list[float]:
    """(일수, 하루 수익률) 구간을 이어 붙인 가격 경로."""
    prices = [start_price]
    for days, daily in legs:
        for _ in range(days):
            prices.append(prices[-1] * (1 + daily))
    return prices


# ---------------------------------------------------------------- classify_stages


def test_완만한_상승은_상승장():
    close = _series(_path((200, 0.002)))
    assert classify_stages(close).iloc[-1] == "상승장"


def test_20일_10퍼센트_이상_오르면_급등장():
    close = _series(_path((150, 0.001), (20, 0.008)))
    assert classify_stages(close).iloc[-1] == "급등장"


def test_20일_10퍼센트_이상_내리면_급락장():
    close = _series(_path((150, 0.001), (20, -0.008)))
    assert classify_stages(close).iloc[-1] == "급락장"


def test_완만한_하락은_지속하락장():
    close = _series(_path((100, 0.001), (150, -0.002)))
    assert classify_stages(close).iloc[-1] == "지속하락장"


def test_고점대비_20퍼센트_이하면_60일선_위여도_지속하락장():
    # 큰 하락 뒤 완만한 반등: 60일선 위로 올라와도 1년 고점 대비 −20% 이하면 지속하락장
    close = _series(_path((100, 0.002), (60, -0.008), (60, 0.0015)))
    assert classify_stages(close).iloc[-1] == "지속하락장"


def test_라벨은_그날까지의_정보만_쓴다():
    close = _series(_path((150, 0.002), (40, -0.006)))
    full = classify_stages(close)
    cut = classify_stages(close.iloc[:170])
    pd.testing.assert_series_equal(full.iloc[:170], cut)


# ---------------------------------------------------------------- merge_runs


def test_짧은_구간은_직전_구간에_흡수된다():
    labels = pd.Series(["A"] * 10 + ["B"] * 3 + ["A"] * 5)
    runs = merge_runs(labels, min_days=4)
    assert [(r.label, r.days) for r in runs] == [("A", 18)]


def test_최소일수_이상이면_새_구간이_된다():
    labels = pd.Series(["A"] * 10 + ["B"] * 4)
    runs = merge_runs(labels, min_days=4)
    assert [(r.label, r.days) for r in runs] == [("A", 10), ("B", 4)]


# ---------------------------------------------------------------- build_market_phase


def _cycle_history() -> list[float]:
    """상승·하락 국면이 여러 번 반복된 뒤 하락 국면으로 끝나는 경로."""
    legs: list[tuple[int, float]] = []
    for _ in range(8):
        legs += [(120, 0.002), (80, -0.003)]
    legs += [(120, 0.002), (60, -0.004)]
    return _path(*legs)


def test_페이로드_기본_구조():
    payload = build_market_phase(_series(_cycle_history()))
    assert payload is not None
    assert payload["cycle"]["label"] == "하락"
    assert payload["cycle"]["days"] > 0
    assert payload["cycle"]["progress"] in {"초입", "중간", "후반"}
    assert payload["stage"]["label"] in {"급등장", "상승장", "횡보", "지속하락장", "급락장"}
    assert payload["asof"] == _series(_cycle_history()).index[-1].strftime("%Y-%m-%d")
    assert payload["status"] == "informational"


def test_진행도는_과거_같은_국면_기간과_비교한다():
    payload = build_market_phase(_series(_cycle_history()))
    cyc = payload["cycle"]
    assert cyc["history_count"] >= 5
    # 과거 하락 국면보다 짧으면 초입이나 중간
    if cyc["days"] < cyc["history_median_days"]:
        assert cyc["progress"] in {"초입", "중간"}
    assert 0.0 <= cyc["percentile"] <= 100.0


def test_이력이_짧으면_None():
    assert build_market_phase(_series(_path((50, 0.001)))) is None


def test_상승_국면에서_하락_전환_조건이_진행되면_신호를_낸다():
    # 긴 상승 뒤 마지막 6일 급락: 국면은 아직 상승, 하락 전환 조건 진행 중
    legs: list[tuple[int, float]] = []
    for _ in range(6):
        legs += [(120, 0.002), (80, -0.003)]
    legs += [(200, 0.002), (6, -0.03)]
    payload = build_market_phase(_series(_path(*legs)))
    assert payload["cycle"]["label"] == "상승"
    codes = {s["code"] for s in payload["signals"]}
    assert "cycle_turning" in codes
    turning = next(s for s in payload["signals"] if s["code"] == "cycle_turning")
    assert "하락" in turning["label"]


def test_하락_국면에서_20일선_위로_오르면_반등_시도_신호():
    legs: list[tuple[int, float]] = []
    for _ in range(6):
        legs += [(120, 0.002), (80, -0.003)]
    legs += [(80, -0.004), (10, 0.008)]
    payload = build_market_phase(_series(_path(*legs)))
    assert payload["cycle"]["label"] == "하락"
    codes = {s["code"] for s in payload["signals"]}
    assert "rebound_attempt" in codes


def test_상승_국면에서_20일선이_꺾이면_상승_둔화_신호():
    legs: list[tuple[int, float]] = []
    for _ in range(6):
        legs += [(120, 0.002), (80, -0.003)]
    legs += [(200, 0.002), (15, -0.004)]
    payload = build_market_phase(_series(_path(*legs)))
    assert payload["cycle"]["label"] == "상승"
    codes = {s["code"] for s in payload["signals"]}
    assert "uptrend_slowing" in codes


def test_결측치가_있어도_동작한다():
    values = _cycle_history()
    s = _series(values)
    s.iloc[100] = np.nan
    assert build_market_phase(s) is not None


# ---------------------------------------------------------------- 주봉 장세


from core.decision.market_phase import build_weekly_outlook, classify_weekly_stages  # noqa: E402


def _weekly(values: list[float]) -> pd.Series:
    return pd.Series(values, index=pd.date_range("2015-01-02", periods=len(values), freq="W-FRI"))


def test_주봉_완만한_하락은_지속하락장():
    w = _weekly(_path((40, 0.005), (30, -0.004)))
    assert classify_weekly_stages(w).iloc[-1] == "지속하락장"


def test_주봉_4주_10퍼센트_급락은_급락장():
    w = _weekly(_path((40, 0.003), (4, -0.04)))
    assert classify_weekly_stages(w).iloc[-1] == "급락장"


def test_주간_전망은_이번_주_장세와_과거_다음_주_통계를_준다():
    close = _series(_cycle_history())
    out = build_weekly_outlook(close)
    assert out is not None
    assert out["label"] in {"급등장", "상승장", "횡보", "지속하락장", "급락장"}
    assert out["weeks"] >= 1
    nxt = out["next_week"]
    assert nxt["samples"] > 0
    assert 0 <= nxt["up_ratio"] <= 100
    assert nxt["bias"] in {"상승 우위", "하락 우위", "평균 수준", None}


def test_주간_통계는_이번_주를_예측_대상에_넣지_않는다():
    close = _series(_cycle_history())
    full = build_weekly_outlook(close)
    # 마지막 주 가격만 크게 바꿔도 과거 통계는 그대로여야 한다
    bumped = close.copy()
    last_week = bumped.index[-1].to_period("W-FRI")
    mask = bumped.index.to_period("W-FRI") == last_week
    bumped[mask] = bumped[mask] * 1.5
    out = build_weekly_outlook(bumped)
    assert out["next_week"]["base_up_ratio"] == full["next_week"]["base_up_ratio"]


def test_페이로드에_주간_전망이_포함된다():
    payload = build_market_phase(_series(_cycle_history()))
    assert payload["weekly"]["label"] in {"급등장", "상승장", "횡보", "지속하락장", "급락장"}


def test_지난주가_지속하락장이면_이번_주_신규_매수를_쉰다():
    # 마지막 주만 소폭 반등해도 판단 근거는 지난주 장세다
    w_path = _path((300, 0.002), (150, -0.003), (3, 0.001))
    out = build_weekly_outlook(_series(w_path))
    assert out["prev_label"] == "지속하락장"
    assert out["action"] == {"rest": True, "label": "신규 매수 쉬기", "basis": "지난주 지속하락장"}


def test_상승장이면_매수_가능이고_다음_주도_이번_주_장세로_판단한다():
    out = build_weekly_outlook(_series(_path((400, 0.002))))
    assert out["label"] == "상승장"
    assert out["action"]["rest"] is False
    assert out["action"]["label"] == "매수 가능"
    assert out["next_week"]["action"] == {"rest": False, "label": "매수 가능", "basis": "이번 주 상승장"}


def test_급락장_다음_주는_반등이_잦아_쉬지_않는다():
    out = build_weekly_outlook(_series(_path((400, 0.002), (12, -0.012))))
    assert out["label"] == "급락장"
    assert out["next_week"]["action"]["rest"] is False
