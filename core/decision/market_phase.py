"""
core/decision/market_phase.py — KOSPI 지수 일봉으로 시장 장세를 판정한다 (화면 표시용).

세부 장세 5단계 (위에서부터 먼저 걸리는 것):
  급락장     20일 수익률 −10% 이하
  급등장     20일 수익률 +10% 이상
  지속하락장 종가 < 60일선 이고 60일선이 20일 전보다 낮음, 또는 1년 고점 대비 −20% 이하
  상승장     종가 > 60일선 이고 60일선이 20일 전보다 높음
  횡보       나머지

큰 흐름: 급등장·상승장 → 상승 국면, 급락장·지속하락장 → 하락 국면, 횡보는 직전 국면 유지.

짧은 구간은 직전 구간에 흡수한다 (세부 장세 3일 이하, 큰 흐름 10일 이하). 진행도는
과거 같은 이름의 완료된 구간들의 지속 기간과 비교해 하위 1/3 이면 초입, 2/3 까지 중간,
그 이상이면 후반이다. 전환 신호는 미래 예측이 아니라 조건 충족 여부다.

전략 가중치(weights.yml) 국면 판정은 market_regime(HMM)이 맡는다. 이 모듈은 정보용이다.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

STAGE_UP_FAST = "급등장"
STAGE_UP = "상승장"
STAGE_SIDEWAYS = "횡보"
STAGE_DOWN = "지속하락장"
STAGE_DOWN_FAST = "급락장"

CYCLE_UP = "상승"
CYCLE_DOWN = "하락"

_CYCLE_OF_STAGE: dict[str, str] = {
    STAGE_UP_FAST: CYCLE_UP,
    STAGE_UP: CYCLE_UP,
    STAGE_DOWN_FAST: CYCLE_DOWN,
    STAGE_DOWN: CYCLE_DOWN,
}

FAST_MOVE_PCT = 0.10          # 20일 수익률 ±10%
DRAWDOWN_BEAR_PCT = -0.20     # 1년 고점 대비 −20%
STAGE_MIN_DAYS = 4            # 3일 이하 세부 장세는 직전 장세에 흡수
CYCLE_MIN_DAYS = 11           # 10일 이하 큰 흐름은 직전 국면에 흡수
MIN_HISTORY_RUNS = 5          # 진행도 판정에 필요한 과거 구간 수
_MIN_BARS = 260               # 60일선 + 1년 고점 계산에 필요한 최소 봉 수


@dataclass
class Run:
    label: str
    start: int   # 시작 위치 (labels 의 정수 위치)
    days: int


def classify_stages(close: pd.Series) -> pd.Series:
    """종가 시계열 → 날짜별 세부 장세 라벨. 각 날짜는 그날 종가까지의 정보만 쓴다."""
    c = close.astype(float)
    r20 = c / c.shift(20) - 1
    ma60 = c.rolling(60).mean()
    drawdown = c / c.rolling(252, min_periods=60).max() - 1

    labels = pd.Series(STAGE_SIDEWAYS, index=c.index)
    labels[(c > ma60) & (ma60 > ma60.shift(20))] = STAGE_UP
    labels[((c < ma60) & (ma60 < ma60.shift(20))) | (drawdown <= DRAWDOWN_BEAR_PCT)] = STAGE_DOWN
    labels[r20 >= FAST_MOVE_PCT] = STAGE_UP_FAST
    labels[r20 <= -FAST_MOVE_PCT] = STAGE_DOWN_FAST
    return labels


def merge_runs(labels: pd.Series, min_days: int) -> list[Run]:
    """연속 구간으로 묶되 min_days 미만 구간과 같은 라벨 구간은 직전 구간에 합친다."""
    runs: list[Run] = []
    values = labels.tolist()
    i = 0
    while i < len(values):
        j = i
        while j < len(values) and values[j] == values[i]:
            j += 1
        size = j - i
        if runs and (size < min_days or runs[-1].label == values[i]):
            runs[-1].days += size
        else:
            runs.append(Run(label=values[i], start=i, days=size))
        i = j
    return runs


def _raw_last_run(labels: pd.Series) -> tuple[str, int]:
    """흡수 전 마지막 연속 구간의 라벨과 길이."""
    last = labels.iloc[-1]
    size = 0
    for v in reversed(labels.tolist()):
        if v != last:
            break
        size += 1
    return last, size


def _progress(runs: list[Run], index: pd.Index) -> dict:
    """현재(마지막) 구간의 진행도. 과거 같은 라벨의 완료된 구간 길이와 비교한다."""
    cur = runs[-1]
    history = [r.days for r in runs[:-1] if r.label == cur.label]
    out: dict = {
        "label": cur.label,
        "start": index[cur.start].strftime("%Y-%m-%d"),
        "days": cur.days,
        "history_count": len(history),
        "history_median_days": int(np.median(history)) if history else None,
        "percentile": None,
        "progress": None,
    }
    if len(history) >= MIN_HISTORY_RUNS:
        pct = float(np.mean([d < cur.days for d in history])) * 100
        out["percentile"] = round(pct, 1)
        out["progress"] = "초입" if pct < 100 / 3 else "중간" if pct < 200 / 3 else "후반"
    return out


def build_market_phase(close: pd.Series) -> dict | None:
    """KOSPI 일봉 종가 → 화면 표시용 장세 페이로드. 이력이 짧으면 None."""
    c = close.dropna().astype(float).sort_index()
    if len(c) < _MIN_BARS:
        return None

    stages = classify_stages(c).iloc[60:]  # 60일선이 생기기 전 구간은 판정하지 않는다
    cycles = stages.map(_CYCLE_OF_STAGE).ffill().dropna()
    if cycles.empty:
        return None

    stage_runs = merge_runs(stages, STAGE_MIN_DAYS)
    cycle_runs = merge_runs(cycles, CYCLE_MIN_DAYS)
    stage = _progress(stage_runs, stages.index)
    cycle = _progress(cycle_runs, cycles.index)

    ma20 = c.rolling(20).mean()
    ma60 = c.rolling(60).mean()
    r20 = c.iloc[-1] / c.iloc[-21] - 1
    drawdown = c.iloc[-1] / c.iloc[-252:].max() - 1

    signals: list[dict] = []
    raw_label, raw_days = _raw_last_run(cycles)
    if raw_label != cycle["label"]:
        signals.append({
            "code": "cycle_turning",
            "label": f"{raw_label} 국면 전환 조건 진행 중",
            "detail": f"{raw_days}일째, {CYCLE_MIN_DAYS}일 이어지면 {raw_label} 국면으로 바뀜",
        })
    if cycle["label"] == CYCLE_UP and c.iloc[-1] < ma20.iloc[-1] and ma20.iloc[-1] < ma20.iloc[-6]:
        signals.append({
            "code": "uptrend_slowing",
            "label": "상승 둔화 신호",
            "detail": "종가가 20일선 아래이고 20일선이 5일 전보다 낮음",
        })
    if cycle["label"] == CYCLE_DOWN and c.iloc[-1] > ma20.iloc[-1] and r20 > 0:
        signals.append({
            "code": "rebound_attempt",
            "label": "반등 시도 신호",
            "detail": f"종가가 20일선 위이고 20일 수익률 {r20 * 100:+.1f}%",
        })

    return {
        "asof": c.index[-1].strftime("%Y-%m-%d"),
        "cycle": cycle,
        "stage": stage,
        "signals": signals,
        "metrics": {
            "close": round(float(c.iloc[-1]), 2),
            "return_20d_pct": round(float(r20) * 100, 2),
            "drawdown_1y_pct": round(float(drawdown) * 100, 2),
            "ma20": round(float(ma20.iloc[-1]), 2),
            "ma60": round(float(ma60.iloc[-1]), 2),
        },
        "history_from": c.index[0].strftime("%Y-%m-%d"),
        "status": "informational",
    }
