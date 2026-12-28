"""특정 알고리즘·분기를 충족시키려고 모양을 직접 설계한 대조 입력.

난수 시계열로는 거의 나오지 않는 패턴(급락 반전, 컵앤핸들, 수렴 돌파 등)을 만든다.
make_inputs.py 가 불러 쓰며, 무엇을 노린 입력인지는 각 케이스 위 주석에 적었다.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

Row = list[Any]
ExtraFactory = Callable[..., dict[str, Any]]

GOOD = {
    "per": 8.04, "pbr": 0.9, "eps": 2500, "roe": 22.0, "debtRatio": 40.0, "quickRatio": 250.0,
    "revenueGrowth": 20.0, "opGrowth": 30.0, "epsGrowth": 30.0, "dividendYears": 5, "latestYear": "202512",
    "marketCapEok": 25000, "dividendYield": 3.5, "opMargin": 15.0, "reserveRatio": 900.0,
    "quarterProfit": 500, "treasuryDisclosure": True, "riskFree": True, "consistentRoe": True,
    "consecutiveProfit": True, "epsSteadyGrowth": True, "quarterEpsGrowth": 42.5,
}
POOR = {
    "per": 45.0, "pbr": 3.5, "eps": 120.5, "roe": 3.0, "debtRatio": 180.0, "quickRatio": 60.0,
    "revenueGrowth": -5.0, "opGrowth": -12.0, "epsGrowth": -20.0, "dividendYears": 1, "latestYear": "202512",
    "marketCapEok": 1500, "dividendYield": 0.5, "opMargin": 2.0, "reserveRatio": 100.0,
    "quarterProfit": -10, "treasuryDisclosure": False, "riskFree": True, "consistentRoe": False,
    "consecutiveProfit": False, "epsSteadyGrowth": False, "quarterEpsGrowth": -8.0,
}


def path(days: list[str], closes: list[float], volumes: list[float]) -> list[Row]:
    """종가 경로를 봉으로 바꾼다. 시가는 전일 종가, 꼬리는 0.2%."""
    rows, prev = [], closes[0]
    for i, close in enumerate(closes):
        o, c = round(prev), round(close)
        rows.append([days[i], o, round(max(o, c) * 1.002), round(min(o, c) * 0.998), c, round(volumes[i])])
        prev = close
    return rows


def line(start: float, end: float, steps: int) -> list[float]:
    """start 다음 값부터 end 까지 steps 개."""
    return [start + (end - start) * (i + 1) / steps for i in range(steps)]


def wave(level: float, amplitude: float, count: int) -> list[float]:
    """4봉 주기 횡보. RSI 를 50 근처에 묶어 둔다."""
    return [level * (1 + amplitude * (0, 1, 0, -1)[i % 4]) for i in range(count)]


def triangle(days: list[str], over_line: float, base_volume: int, last_volume: int) -> list[Row]:
    """직전 20봉 고점 평평·저점 상승 뒤 돌파. over_line 은 돌파선 대비 마감 배수."""
    shape = [0, 1, 0, -1.6, 0, 1, 0, -1.4, 0.2, 1, 0, -0.9, 0.2, 1, 0, -0.6, 0.3, 1, 0.2, 0.3]
    closes = [*wave(30000, 0.015, 49), *(30000 * (1 + 0.015 * s) for s in shape)]
    rows = path(days, closes, [base_volume] * 69)
    top = max(r[2] for r in rows[-20:])
    o, c = rows[-1][4], round(top * over_line)
    rows.append([days[69], o, round(c * 1.001), round(o * 0.998), c, last_volume])
    return rows


def build_shaped_cases(
    days: list[str],
    index: list[Row],
    extra: ExtraFactory,
    trend: Callable[[list[tuple[Any, Any, Any, Any]]], list[dict[str, Any]]],
) -> dict[str, dict[str, Any]]:
    bear_index = path(days, line(3000, 2000, len(days)), [100_000_000] * len(days))
    buying = trend([(90_000, 80_000, -170_000, 21.0 - 0.1 * i) for i in range(5)])
    selling = trend([(-90_000, -80_000, 170_000, 20.0 + 0.1 * i) for i in range(5)])

    # 거래량 비율이 정확히 1.5 / 2.0 이거나 그 바로 아래 (C28·C29 경계)
    volumes = [2000] * 170
    volumes[40], volumes[80], volumes[120], volumes[160] = 3000, 4000, 2999, 3999
    volume_boundary = path(days, wave(50000, 0.01, 170), volumes)

    # R1·R5·R4·P02: 횡보 뒤 거래량을 동반한 급락, 이어서 거래량 실린 첫 양봉
    crash = path(
        days,
        [*wave(20000, 0.005, 100), 17700, 17600, 17000, 16300, 16700],
        [500_000] * 100 + [1_500_000] * 4 + [3_000_000],
    )

    # P04: 거래량을 싣고 -16% 빠진 뒤 거래량이 마른 채 조금씩 오름
    dry = path(
        days,
        [*wave(20000, 0.005, 60), *line(20000, 16500, 5), *line(16500, 16900, 11)],
        [400_000] * 60 + [1_500_000] * 5 + [100_000] * 11,
    )

    # P07·K01: 14봉 전 +11% 장대양봉 뒤 거래량이 줄며 5·20일선이 붙음
    big_pullback = path(
        days,
        [*wave(20000, 0.004, 80), 22200, *line(22200, 21500, 14)],
        [600_000] * 80 + [2_500_000] + [550_000] * 14,
    )

    # P10: 오름세 뒤 60일선까지 급락, 바닥을 다지고 반등
    stoch = path(
        days,
        [*line(9000, 20000, 90), *line(20000, 17000, 5), 16960, 16940, 16930, 17250],
        [700_000] * 99,
    )

    # P12·P15·P18·P20: 긴 정배열 상승 뒤 갭상승 +5% 마감. 이어서 P17: 거래량이 마른 눌림 양봉
    leader = path(
        days,
        [20000 * 1.0015**i * (1 + 0.006 * (0, 1, 0, -1)[i % 4]) for i in range(275)],
        [1_000_000] * 275,
    )
    base = leader[-1][4]
    for k, (o, h, low, c, v) in enumerate([
        (1.025, 1.052, 1.022, 1.05, 4_000_000),
        (1.05, 1.052, 1.032, 1.035, 400_000),
        (1.035, 1.037, 1.017, 1.02, 400_000),
        (1.02, 1.032, 1.017, 1.03, 400_000),
    ]):
        leader.append([days[275 + k], *(round(base * r) for r in (o, h, low, c)), v])

    # P19: 저항 20000 → 바닥 17000 → 손잡이 → 저항 돌파
    cup_closes = [
        *wave(18500, 0.005, 40), *line(18500, 20000, 5), *line(20000, 17000, 20),
        *line(17000, 19600, 20), *wave(19300, 0.01, 14), 20700,
    ]
    cup = path(days, cup_closes, [500_000] * (len(cup_closes) - 1) + [900_000])

    breakout_extra = extra(
        trend=buying, finance=GOOD, badDisclosure=[], goodNews=True, indexBars=index,
        seed=10_000_000, holdingQty=80,
    )
    return {
        "volume_boundary": {
            "bars": volume_boundary, "extra": extra(isSpac=True), "cuts": [41, 81, 121, 161],
        },
        "crash_reversal": {
            "bars": crash,
            # eps -0.3 은 원본에서 "EPS -0원" 으로 찍힌다
            "extra": extra(
                trend=buying, finance={**GOOD, "eps": -0.3}, badDisclosure=[], goodNews=False,
                indexBars=bear_index, seed=10_000_000, holdingQty=300,
            ),
            "cuts": [101, 102, 103, 104, 105],
        },
        "dry_pullback": {
            "bars": dry,
            "extra": extra(trend=selling, finance=POOR, badDisclosure=[], indexBars=bear_index),
            "cuts": [64, 66, 70, 73, 76],
        },
        "big_candle_pullback": {
            "bars": big_pullback,
            "extra": extra(trend=buying, finance=GOOD, badDisclosure=[], indexBars=index),
            "cuts": [81, 82, 84, 88, 92, 95],
        },
        "stoch_support60": {
            # 이익은 늘었지만 PER 이 높아 PEG 1 초과
            "bars": stoch,
            "extra": extra(finance={**POOR, "epsGrowth": 10.0}, indexBars=index),
            "cuts": [90, 95, 97, 98, 99],
        },
        # 연 변동성 40% 초과. 이익 증가율을 비현실적으로 키워 근거 문장이 115자를 넘어 잘리게 한다
        "volatile_long_reason": {
            "bars": path(days, wave(20000, 0.05, 260), [300_000] * 260),
            "extra": extra(
                finance={**GOOD, "quarterEpsGrowth": 1234567890123456.0, "epsGrowth": 987654321098765.0}
            ),
            "cuts": [120, 252, 260],
        },
        "leader_breakout": {
            "bars": leader, "extra": breakout_extra,
            "cuts": [100, 180, 252, 260, 274, 275, 276, 277, 278, 279],
        },
        "cup_and_handle": {
            "bars": cup,
            "extra": extra(trend=buying, finance=POOR, indexBars=index, seed=10_000_000, holdingQty=120),
            "cuts": [60, 70, 85, 95, 99, 100],
        },
        # R3·P21 과 돌파형 계획. 돌파선 대비 마감 위치에 따라 비고와 진입가가 갈린다
        "triangle_breakout": {
            "bars": triangle(days, 1.01, 400_000, 1_000_000), "extra": breakout_extra, "cuts": [69, 70],
        },
        "triangle_extended": {
            "bars": triangle(days, 1.035, 400_000, 1_000_000), "extra": breakout_extra, "cuts": [70],
        },
        "triangle_overshoot": {
            "bars": triangle(days, 1.055, 400_000, 1_000_000), "extra": extra(), "cuts": [70],
        },
        # 직전 20일 거래량이 전부 0: C29 는 확인 불가지만 돌파 단계 판정은 성립
        "zero_volume_breakout": {
            "bars": triangle(days, 1.01, 0, 500_000), "extra": extra(), "cuts": [70],
        },
    }
