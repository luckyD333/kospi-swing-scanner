"""판정단 대조 테스트용 합성 입력 생성.

실행: .venv/bin/python tests/judge_parity/make_inputs.py
결과: tests/fixtures/judge/inputs.json (고정 시드라 다시 실행해도 같은 내용)
입력을 바꿨다면 gen_expected.ts 로 기대값도 다시 만들어야 한다.
"""
from __future__ import annotations

import json
import random
from collections.abc import Callable
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from shaped_cases import build_shaped_cases

OUT = Path(__file__).resolve().parents[1] / "fixtures" / "judge" / "inputs.json"

# 이력 부족 경계(이평·RSI·MACD·신고가 등이 처음 계산되는 봉 수) 전후
SHORT_CUTS = [0, 1, 2, 5, 14, 15, 18, 19, 20, 21, 34, 35, 38, 60, 61, 120, 200, 220, 250, 251]


def business_days(count: int) -> list[str]:
    day, out = date(2025, 1, 2), []
    while len(out) < count:
        if day.weekday() < 5:
            out.append(day.strftime("%Y%m%d"))
        day += timedelta(days=1)
    return out


def make_bars(
    seed: int,
    count: int,
    start: float,
    drift: Callable[[int], float],
    noise: Callable[[int], float],
    volume: Callable[[int], float],
) -> list[list[Any]]:
    """[date, o, h, l, c, v] 목록. 가격과 거래량은 정수."""
    rng = random.Random(seed)
    prev, out = start, []
    for i, day in enumerate(business_days(count)):
        scale = noise(i)
        close = max(100, round(prev * (1 + drift(i) + rng.uniform(-scale, scale))))
        open_ = max(100, round(prev * (1 + rng.uniform(-scale, scale) / 2)))
        high = round(max(open_, close) * (1 + rng.uniform(0, scale)))
        low = max(1, round(min(open_, close) * (1 - rng.uniform(0, scale))))
        out.append([day, open_, high, low, close, round(volume(i) * rng.uniform(0.5, 1.6))])
        prev = close
    return out


def trend(rows: list[tuple[Any, Any, Any, Any]]) -> list[dict[str, Any]]:
    """(외국인, 기관, 개인, 외인 보유율) 최신일 우선."""
    return [
        {"date": f"202604{20 - i:02d}", "foreign": f, "organ": o, "individual": p, "foreignRatio": r}
        for i, (f, o, p, r) in enumerate(rows)
    ]


NULL_FINANCE: dict[str, Any] = dict.fromkeys(
    [
        "per", "pbr", "eps", "roe", "debtRatio", "quickRatio", "revenueGrowth", "opGrowth",
        "epsGrowth", "dividendYears", "latestYear", "marketCapEok", "dividendYield", "opMargin",
        "reserveRatio", "quarterProfit", "treasuryDisclosure", "riskFree", "consistentRoe",
        "consecutiveProfit", "epsSteadyGrowth", "quarterEpsGrowth",
    ]
)


def extra(**overrides: Any) -> dict[str, Any]:
    finance = {**NULL_FINANCE, **overrides.pop("finance", {})}
    return {
        "trend": [], "finance": finance, "badDisclosure": None, "goodNews": None,
        "indexBars": None, "seed": None, "holdingQty": None, "isSpac": False, "isPreferred": False,
        **overrides,
    }


def build_cases() -> dict[str, dict[str, Any]]:
    count = 320
    index = make_bars(99, count, 2500, lambda i: 0.0004, lambda i: 0.008, lambda i: 4e8)
    good_finance = {
        "per": 15, "pbr": 1.0, "eps": 5200, "roe": 14.2, "debtRatio": 62.5, "quickRatio": 140.1,
        "revenueGrowth": 18.3, "opGrowth": 25.0, "epsGrowth": 21.7, "dividendYears": 3,
        "latestYear": "202512", "marketCapEok": 52340, "dividendYield": 3.1, "opMargin": 12.4,
        "reserveRatio": 812.0, "quarterProfit": 830, "treasuryDisclosure": True,
        "consistentRoe": True, "consecutiveProfit": True, "epsSteadyGrowth": True,
        "quarterEpsGrowth": 11.2,
    }
    loss_finance = {
        "per": None, "pbr": 2.31, "eps": -410, "roe": -6.0, "debtRatio": 240.0, "marketCapEok": 890,
        "quarterProfit": -35, "treasuryDisclosure": False, "riskFree": False,
    }

    def cycle_drift(i: int) -> float:
        # 급락 → 급반등을 반복해 과매도 탈출·골든크로스를 만든다
        return -0.018 if i % 60 < 30 else 0.02

    breakout = make_bars(
        4, count, 20000, lambda i: 0.0, lambda i: 0.02 if i < 180 else 0.004, lambda i: 400_000
    )
    # 수축 뒤 거래량을 동반한 +12% 장대양봉, 이후 완만한 눌림
    base = breakout[299][4]
    breakout[300][1:] = [base, round(base * 1.13), round(base * 0.995), round(base * 1.12), 2_600_000]
    for k in range(301, count):
        step = k - 300
        close = round(base * (1.12 - 0.003 * step))
        breakout[k][1:] = [close + 40, close + 90, close - 60, close, 500_000 - 15_000 * step]

    flat = [[d, 5000, 5000, 5000, 5000, 1000] for d in business_days(140)]
    flat[-3][5], flat[-2][5], flat[-1][5] = 600, 1420, 2000

    dirty = make_bars(6, 300, 9000, lambda i: 0.001, lambda i: 0.02, lambda i: 90_000)
    for k in (0, 57, 130, 299):  # 거래정지일처럼 시·고·저가가 0 인 봉
        dirty[k][1:4] = [0, 0, 0]
        dirty[k][5] = 0

    return {
        "uptrend_full": {
            "bars": make_bars(1, count, 30000, lambda i: 0.003, lambda i: 0.015, lambda i: 300_000 + 1500 * i),
            "extra": extra(
                trend=trend([(1200, 300, -1500, 54.35), (800, -50, -700, 54.3), (950, 410, -1300, 54.28),
                             (-100, 200, -90, 54.26), (400, 620, -1000, 54.25), (-9999, -9999, 9999, 53.0)]),
                finance=good_finance, badDisclosure=[], goodNews=True, indexBars=index,
                seed=10_000_000, holdingQty=12,
            ),
            "cuts": [*SHORT_CUTS, 270, 285, 300, 305, 310, 315, 320],
        },
        "downtrend_loss": {
            "bars": make_bars(2, count, 48000, lambda i: -0.003, lambda i: 0.016, lambda i: 60_000),
            "extra": extra(
                trend=trend([(-1200, -300, 1500, 12.1), (-800, 50, 700, 12.2), (-950, -410, 1300, 12.25),
                             (100, -200, 90, 12.3), (-400, -620, 1000, 12.4)]),
                finance=loss_finance, badDisclosure=["유상증자 결정"], goodNews=False, indexBars=index,
                isPreferred=True,
            ),
            "cuts": [61, 130, 200, 230, 260, 280, 300, 310, 320],
        },
        "sideways_null": {
            "bars": make_bars(3, count, 12000, lambda i: 0.0, lambda i: 0.01, lambda i: 150_000),
            "extra": extra(),
            "cuts": [0, 10, 61, 125, 160, 200, 240, 260, 280, 300, 310, 320],
        },
        "squeeze_breakout_partial": {
            "bars": breakout,
            # 5일치 수급 중 일부 값만 비어 있는 상황
            "extra": extra(
                trend=trend([(500, None, -400, 20.0), (300, 10, -310, None), (200, 20, -220, 19.9),
                             (100, 30, -130, 19.9), (50, 40, -90, None)]),
                finance={"per": 15.01, "pbr": 1.01, "eps": 900},
                indexBars=index[:200],  # 최신 지수봉이 없으면 상대강도 확인 불가
            ),
            "cuts": [180, 200, 250, 290, 299, 300, 301, 302, 303, 304, 306, 310, 314, 318, 319, 320],
        },
        "cycle_reversal": {
            "bars": make_bars(5, count, 25000, cycle_drift, lambda i: 0.012, lambda i: 500_000),
            "extra": extra(
                trend=trend([(10, 10, -20, 8.0), (10, 10, -20, 8.0), (10, 10, -20, 8.0), (10, 10, -20, 8.0)]),
                finance={"per": 0, "pbr": 0, "eps": 0},
                indexBars=index,
            ),
            "cuts": [*range(90, 124, 2), 150, 211, 214, 217, 240, 271, 274, 277, 300, 320],
        },
        "flat_boundary": {
            # 무변동: 표준편차 0, RSI·MFI·스토캐스틱 분모 0. 거래량 비율이 정확히 0.6 / 2.0 근처
            "bars": flat,
            "extra": extra(
                trend=trend([(0, 0, 0, 30.095), (0, 0, 0, 30.0), (0, 0, 0, 30.0), (0, 0, 0, 30.0),
                             (0, 0, 0, 30.0)]),
                finance={"per": 15, "pbr": 1.0, "eps": 100},
            ),
            "cuts": [15, 21, 61, 137, 138, 139, 140],
        },
        "invalid_bars": {
            "bars": dirty,
            "extra": extra(
                trend=trend([(5, 5, -10, 30.094), (5, 5, -10, 30.0), (5, 5, -10, 30.0), (5, -5, 0, 30.0),
                             (5, -5, 0, 30.0)]),
                finance={"per": -3.0, "pbr": -0.5},
                indexBars=index,
            ),
            "cuts": [1, 2, 58, 62, 150, 251, 254, 280, 299, 300],
        },
        **build_shaped_cases(business_days(count), index, extra, trend),
    }


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    cases = build_cases()
    OUT.write_text(json.dumps(cases, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"{OUT}: {len(cases)}개 케이스, 시점 {sum(len(c['cuts']) for c in cases.values())}개")


if __name__ == "__main__":
    main()
