"""core/judge 의 지표·조건 50 과 원본 engine.ts 의 대조 테스트.

저장된 기대값만 읽으므로 bun 이나 원본 파일이 없어도 실행된다.
기대값 재생성 방법은 tests/judge_parity/ 의 두 스크립트 상단 참고.
"""
from __future__ import annotations

from dataclasses import asdict
from typing import Any

import pytest

from core.judge import CONDITION_IDS, compute
from core.judge.indicators import js_round
from tests.fixtures_judge import (
    EXPECTED,
    INPUTS,
    SNAPSHOTS,
    differences,
    run,
    snapshots,
    to_bars,
)

# 원본 봉 값이나 정수 변환을 거친 항목은 오차 없이 같아야 한다
EXACT_METRICS = {"close", "tradingValue", "foreign5", "organ5", "hh20", "ll20", "bigCandleDate", "breakoutLine"}


def _assert_close(actual: dict[str, Any], expected: dict[str, Any], exact: set[str]) -> None:
    assert actual.keys() == expected.keys()
    for key, want in expected.items():
        assert not differences(actual[key], want, 0.0 if key in exact else 1e-6, key)


@pytest.mark.parametrize(("name", "cut"), SNAPSHOTS)
def test_matches_original_engine(name: str, cut: int) -> None:
    want = EXPECTED[name][str(cut)]
    result = run(name, cut)

    assert tuple(result.conditions) == CONDITION_IDS
    assert not differences(result.conditions, want["conditions"])
    _assert_close(asdict(result.metrics), want["metrics"], EXACT_METRICS)
    assert asdict(result.levels) == want["levels"]
    series = {key: result.ctx.at(getattr(result.ctx.series, key)) for key in want["series"]}
    _assert_close(series, want["series"], {"obv"})
    moving_averages = {str(period): result.ctx.ma_at(period) for period in result.ctx.series.ma}
    _assert_close(moving_averages, want["ma"], set())


def test_expected_covers_every_snapshot() -> None:
    """입력만 바꾸고 기대값을 다시 만들지 않은 상태를 잡는다."""
    assert {name: list(cuts) for name, cuts in EXPECTED.items()} == {
        name: [str(c) for c in sorted(case["cuts"])] for name, case in INPUTS.items()
    }


@pytest.mark.parametrize("condition", CONDITION_IDS)
def test_fixtures_exercise_all_three_states(condition: str) -> None:
    """모든 조건이 충족·미충족·확인 불가를 한 번 이상 거쳐야 대조가 의미 있다."""
    assert {snap["conditions"][condition] for snap in snapshots()} == {True, False, None}


def test_expected_has_long_averages_and_bands() -> None:
    """MA50/120/150/200 과 볼린저 상·하단이 실제 값으로 대조되는지 확인한다."""
    for period in ("50", "120", "150", "200"):
        assert any(snap["ma"][period] is not None for snap in snapshots()), period
    for key in ("bbUpper", "bbLower"):
        assert any(snap["series"][key] is not None for snap in snapshots()), key


@pytest.mark.parametrize(
    ("cut", "ratio", "c28", "c29"),
    [(41, 1.5, False, True), (81, 2.0, True, True), (121, 1.4995, False, False), (161, 1.9995, False, True)],
)
def test_volume_ratio_boundaries(cut: int, ratio: float, c28: bool, c29: bool) -> None:
    """C28·C29 는 정확히 2.0배·1.5배에서 충족(>=)하고 바로 아래에서는 미충족이다."""
    want = EXPECTED["volume_boundary"][str(cut)]
    result = run("volume_boundary", cut)
    assert want["metrics"]["volRatio"] == result.metrics.volRatio == ratio
    for conditions in (want["conditions"], result.conditions):
        assert (conditions["C28"], conditions["C29"]) == (c28, c29)


def test_missing_extra_fields_become_unknown() -> None:
    result = compute(to_bars(INPUTS["uptrend_full"]["bars"]), {})
    assert all(result.conditions[f"C{i}"] is None for i in range(44, 51))


def test_shared_indicators_differ_from_original() -> None:
    """core/indicators.py 를 재사용하지 않는 근거. 원본 기대값과의 차이가 허용 오차를 넘는다."""
    pd = pytest.importorskip("pandas")
    shared = pytest.importorskip("core.indicators")
    cut = 61
    bars = pd.DataFrame(INPUTS["uptrend_full"]["bars"][:cut], columns=["date", "o", "h", "l", "c", "v"])
    want = EXPECTED["uptrend_full"][str(cut)]["series"]

    middle, upper, lower = shared.calc_bollinger(bars["c"])
    diffs = {
        "rsi": shared.calc_rsi(bars["c"]).iloc[-1] - want["rsi"],
        "bandWidth": ((upper - lower) / middle).iloc[-1] - want["bandWidth"],
        "atr": shared.calc_atr(bars["h"], bars["l"], bars["c"]).iloc[-1] - want["atr"],
    }
    assert all(abs(d) > 1e-6 for d in diffs.values()), diffs


def test_js_round_rounds_half_up() -> None:
    assert [js_round(x) for x in (0.5, 1.5, 2.5, -0.5, -1.5, 0.49999999999999994)] == [1, 2, 3, 0, -1, 0]
