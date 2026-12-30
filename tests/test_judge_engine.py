"""core/judge 의 알고리즘 77종·시그널·계획·점수·판정단 투표와 원본 engine.ts 의 대조 테스트.

문자열과 반올림된 값은 완전히 같아야 하고, 반올림 전 실수에만 1e-6 오차를 허용한다.
기대값 재생성 방법은 tests/judge_parity/ 의 두 스크립트 상단 참고.
"""
from __future__ import annotations

from dataclasses import asdict, replace
from datetime import date, timedelta

import pytest

from core.judge import (
    ALL_SCREEN_DEFS,
    CONDITIONS50,
    CORE_COMBOS,
    STRATEGIES,
    Bar,
    Level,
    Levels,
    aggregate_votes,
    build_judges,
    compute,
    screen_stock,
)
from core.judge.jsfmt import fmt_pct, number_str, round_locale, to_fixed
from core.judge.judges import judge_specs
from core.judge.plan import (
    BLOCK_ACCUMULATION,
    BLOCK_LOW_RR,
    RR_LABEL_ESTIMATED,
    build_plan_with_reason,
    floor_tick,
)
from core.judge.screen import tri_all
from tests.fixtures_judge import (
    DEFINITIONS,
    EXPECTED,
    SNAPSHOTS,
    differences,
    run,
    run_with_original_plan,
    snapshots,
)

# plan 은 원본과 일부러 다르게 바꿔 test_plan_differs_from_original_only_where_intended 에서 따로 확인한다
COMPUTE_FIELDS = (
    "signal", "score", "indicators", "pattern", "exclusions", "unknownExclusions", "classification",
)
PLAN_FIELDS_KEPT = ("type", "entryLow", "entryHigh", "entry", "stop", "note", "maxQty")
# 계획·분할표와 어긋나 바꾼 원본 문구 → 새 문구
ACTION_CHANGES = {
    "계획 물량의 1/3까지 선진입 가능. 20일 고가 돌파 알림 설정":
        "1차 매수 물량(계획의 40%)까지 선진입 가능. 20일 고가 돌파 알림 설정",
    "관심종목 등록. 수렴 또는 돌파 전까지 대기":
        "관심종목 등록. 매매 계획은 참고용이며 수렴 또는 돌파 단계로 바뀐 뒤 진입",
}
MARK = {True: "T", False: "F", None: "-"}


def test_definitions_match_original() -> None:
    assert [asdict(d) for d in CORE_COMBOS] == DEFINITIONS["coreCombos"]
    assert [asdict(d) for d in STRATEGIES] == DEFINITIONS["strategies"]
    assert [asdict(d) for d in CONDITIONS50] == DEFINITIONS["conditions50"]
    assert [d.id for d in ALL_SCREEN_DEFS] == DEFINITIONS["allIds"]


@pytest.mark.parametrize(("name", "cut"), SNAPSHOTS)
def test_algorithms_match_original(name: str, cut: int) -> None:
    result = run(name, cut)
    assert list(result.screen) == DEFINITIONS["allIds"]
    assert not differences(result.screen, EXPECTED[name][str(cut)]["screen"])


@pytest.mark.parametrize(("name", "cut"), SNAPSHOTS)
def test_compute_fields_match_original(name: str, cut: int) -> None:
    want, result = EXPECTED[name][str(cut)], asdict(run_with_original_plan(name, cut))
    action = want["signal"]["action"]
    want = {**want, "signal": {**want["signal"], "action": ACTION_CHANGES.get(action, action)}}
    assert not [d for key in COMPUTE_FIELDS for d in differences(result[key], want[key], path=key)]
    assert not differences(result["trendSlopePct"], want["trendSlopePct"], 1e-6)


@pytest.mark.parametrize(("name", "cut"), SNAPSHOTS)
def test_plan_differs_from_original_only_where_intended(name: str, cut: int) -> None:
    """진입·손절·수량은 원본과 같고, 목표는 진입가 위에서 원본보다 가깝거나 같다."""
    want, result = EXPECTED[name][str(cut)]["plan"], run(name, cut)
    plan = result.plan
    assert (plan is None) is (want is None)
    if plan is None:
        return
    assert {k: getattr(plan, k) for k in PLAN_FIELDS_KEPT} == {k: want[k] for k in PLAN_FIELDS_KEPT}
    assert [s.label for s in plan.splits] == [s["label"] for s in want["splits"]]
    assert plan.entry < plan.target1 < plan.target2
    if plan.estimatedTarget:
        assert want["estimatedTarget"] and plan.target1 == want["target1"]
    elif not want["estimatedTarget"]:
        assert plan.target1 <= want["target1"]
    prices = [*map(result.ctx.hh, (20, 60, 120, 250)), *(r.price for r in result.levels.resistances)]
    nearest = min((p for p in prices if p is not None and floor_tick(p) > plan.entry), default=None)
    assert plan.estimatedTarget is (nearest is None)
    if nearest is not None:
        assert plan.target1 == floor_tick(nearest)
    assert plan.tradeAllowed is (not plan.blockReasons)
    assert plan.tradeAllowed is (plan.rrLabel != "진입 금지" and not result.exclusions and result.signal.stage != 2)
    assert (plan.rrLabel == RR_LABEL_ESTIMATED) is (plan.estimatedTarget and plan.rrLabel != "진입 금지")


@pytest.mark.parametrize(("name", "cut"), SNAPSHOTS)
def test_judges_match_original(name: str, cut: int) -> None:
    want, result = EXPECTED[name][str(cut)], run_with_original_plan(name, cut)
    specs = judge_specs(result)
    table = [
        {
            "no": s.no, "name": s.name, "group": s.group, "strategy": s.strategy,
            "conds": [[c.label, c.weight] for c in s.conds],
        }
        for s in specs
    ]
    assert table == DEFINITIONS["judges"]
    assert ["".join(MARK[c.value] for c in s.conds) for s in specs] == want["judgeValues"]
    assert [[c.detail for c in s.conds] for s in specs] == want["judgeDetails"]

    judges = build_judges(result)
    meta = [{k: row[k] for k in ("no", "name", "group", "strategy")} for row in DEFINITIONS["judges"]]
    expected = [{**m, **row} for m, row in zip(meta, want["judges"], strict=True)]
    assert not differences([asdict(j) for j in judges], expected)
    assert asdict(aggregate_votes(judges)) == want["votes"]


@pytest.mark.parametrize(("name", "cut"), SNAPSHOTS)
def test_screen_stock_matches_original(name: str, cut: int) -> None:
    result = run(name, cut)
    actual = [asdict(screen_stock(result, s, c)) for s, c in DEFINITIONS["selections"]]
    assert actual == EXPECTED[name][str(cut)]["screenStock"]


# ── fixture 가 실제로 각 분기를 지나는지 확인 ──


@pytest.mark.parametrize("definition", ALL_SCREEN_DEFS, ids=lambda d: d.id)
def test_fixtures_reach_every_algorithm_state(definition) -> None:
    seen = {snap["screen"][definition.id] for snap in snapshots()}
    assert seen == ({True, False, None} if definition.computable else {None})


@pytest.mark.parametrize("no", range(1, 25))
def test_fixtures_reach_every_judge_condition_state(no: int) -> None:
    """데이터가 아예 없는 조건은 항상 확인 불가, 나머지는 충족·미충족을 모두 거친다."""
    labels = [label for label, _ in DEFINITIONS["judges"][no - 1]["conds"]]
    for i, label in enumerate(labels):
        seen = {snap["judgeValues"][no - 1][i] for snap in snapshots()}
        assert seen == {"-"} or {"T", "F"} <= seen, label


def test_fixtures_reach_every_text_branch() -> None:
    snaps = snapshots()
    plans = [s["plan"] for s in snaps if s["plan"]]
    assert {(s["signal"]["stage"], s["signal"]["sub"]) for s in snaps} == {
        (1, "1-A 하락"), (1, "1-B 추세 진행"), (1, "1-C 방향 없음"), (2, ""), (3, ""), (4, ""), (5, ""),
    }
    assert {p["type"] for p in plans} == {"돌파형", "수렴형", "눌림형"}
    assert {p["rrLabel"] for p in plans} == {"우수", "가능", "부족, 물량 축소 또는 대기", "진입 금지"}
    assert {p["note"] for p in plans} == {"", "진입 구간 상단 초과, 물량 축소", "돌파선 +5% 초과, 되돌림 대기"}
    assert {p["estimatedTarget"] for p in plans} == {True, False}
    assert {s["score"]["verdict"] for s in snaps} == {
        "매수", "분할매수", "관망", "비중축소", "매도", "판정 보류",
    }
    assert {r for s in snaps for r in s["score"]["capReasons"]} == {
        "시그널 5단계(과열)", "당일 +8% 이상 급등", "1-A 하락 상태", "진입 자리 없음", "손익비 1.0 미만",
    }
    assert {s["score"]["capped"] for s in snaps} == {True, False}
    assert {e.split(":")[0] for s in snaps for e in s["exclusions"]} == {
        "당일 +8%↑ 급등주", "20일선 이격 +10%↑", "RSI 70↑ 과열주", "동전주(1,000원 미만)",
        "거래대금 부족(20일 평균 50억 미만)", "악재 공시", "스팩(SPAC)", "우선주",
    }
    assert {s["pattern"] for s in snaps} == {
        "박스권 수렴", "거래량 동반 돌파", "정배열 눌림", "볼린저 스퀴즈", "하락 추세", "상승 추세", "방향 탐색",
    }
    assert {s["classification"] for s in snaps} == {"스윙·눌림목", "관망·현금 보유"}
    assert {(v["name"], v["label"]) for s in snaps for v in s["indicators"]} == {
        (name, label)
        for name, labels in {
            "RSI14": ("과매도 탈출", "과열", "강세", "중립", "약세", "과매도, 반등 확인 전"),
            "MACD": ("상승 추세", "전환 초기", "반등 중", "하락 추세", "상승 둔화"),
            "볼린저 %B": ("상단 이탈, 추격 주의", "상단 구간", "하단 구간", "하단 이탈"),
            "스토캐스틱": ("과매도 반등", "과열 둔화", "과열 구간", "과매도 구간", "상승 중", "하락 중"),
            "ADX/DMI": ("추세 없음", "상승 추세", "강한 상승 추세", "하락 추세", "강한 하락 추세"),
            "MFI14": ("자금 유입 전환", "자금 과열", "자금 유입", "중립"),
        }.items()
        for label in (*labels, "이력 부족")
    }


def test_fixtures_reach_every_vote_outcome() -> None:
    snaps = snapshots()
    assert {s["votes"]["representative"] for s in snaps} == {"매수", "중립", "매도", "의견 갈림", "판단 유보"}
    assert {s["judges"][5]["verdict"] for s in snaps} == {"매도", "중립", "매도 근거 약함", "판단 유보"}
    assert {s["judges"][23]["verdict"] for s in snaps} == {"적정", "주의", "과다", "판단 유보"}
    reasons = [j["reason"] for s in snaps for j in s["judges"]]
    assert any(r.endswith("…") for r in reasons), "115자 초과 근거가 잘리는 경우가 없다"
    assert any("근거 충족률" in r for r in reasons)
    assert any(j["verdict"] == "중립" and j["score"] >= 65 for s in snaps for j in s["judges"] if j["score"])
    assert {r["status"] for s in snaps for r in s["screenStock"]} == {"통과", "확인 필요", "미통과", "제외"}


def test_stage4_uses_direct_volume_comparison_when_average_is_zero() -> None:
    """직전 20일 거래량이 전부 0 이면 C29 는 확인 불가지만 돌파 단계 판정은 성립한다."""
    want = EXPECTED["zero_volume_breakout"]["70"]
    result = run("zero_volume_breakout", 70)
    for conditions, stage in (
        (want["conditions"], want["signal"]["stage"]), (result.conditions, result.signal.stage),
    ):
        assert conditions["C19"] is True and conditions["C29"] is None
        assert stage == 4


def test_empty_bars() -> None:
    result = compute([], {})
    assert set(result.screen.values()) == {None}
    assert result.plan is None
    assert aggregate_votes(build_judges(result)).representative == "판단 유보"


# ── 핵심 조합 부분 조건 ──

CORE_LABELS = {
    "R1": ["저점권(60일 최저 +10% 이내)", "급락(당일 또는 3일 -5%↓)", "RSI 35↓", "긴 아래꼬리 또는 거래량 1.5배↑"],
    "R5": ["신저가권(5일 최저가 60일 최저 2% 이내)", "반등 양봉", "거래량 2배↑", "최근 3일 RSI 30↓ 이력"],
    "R3": ["삼각수렴 돌파", "거래량 1.5배↑", "RSI 55↑", "외인·기관 순매수"],
    "R4": ["낙폭과대(20일선 -5%↓ 또는 RSI 40↓)", "3음봉 후 첫 양봉", "외인·기관 순매수"],
}
FLOW_SKIPPED = "외인·기관 순매수 (데이터 없으면 미적용)"


def _labels(result) -> dict[str, list[str]]:
    return {combo: [p.label for p in parts] for combo, parts in result.core_parts.items()}


def _oks(result) -> dict[str, list[bool | None]]:
    return {combo: [p.ok for p in parts] for combo, parts in result.core_parts.items()}


def _crash_bars() -> list[Bar]:
    """64봉 횡보 뒤 평소 거래량으로 -10% 급락한 장대음봉 (아래꼬리는 몸통보다 짧다)."""
    days = [(date(2025, 1, 1) + timedelta(days=i)).strftime("%Y%m%d") for i in range(65)]
    return [*(Bar(d, 100, 101, 99, 100, 100) for d in days[:-1]), Bar(days[-1], 100, 100, 88, 90, 100)]


@pytest.mark.parametrize(("name", "cut"), SNAPSHOTS)
def test_core_parts_combine_to_original_result(name: str, cut: int) -> None:
    """부분 조건을 묶으면 원본 판정과 같다. 같은 식을 쓰는 P21·K22·K28 로 부분 값도 따로 확인한다."""
    result, want = run(name, cut), EXPECTED[name][str(cut)]["screen"]
    oks = _oks(result)
    assert {combo: tri_all(*values) for combo, values in oks.items()} == {c: want[c] for c in CORE_LABELS}
    assert all(ok is None or isinstance(ok, bool) for values in oks.values() for ok in values)
    assert tri_all(*oks["R3"][:3]) is want["P21"]
    assert tri_all(*oks["R4"][:2]) is want["K22"]
    assert oks["R5"][2] is want["K28"]


def test_fixtures_reach_every_core_part_state() -> None:
    """수급은 미적용이면 통과라 확인 불가가 없고, 반등 양봉은 봉이 2개 이상이면 항상 판정된다."""
    results = [run(name, cut) for name, cut in SNAPSHOTS]
    for combo, labels in CORE_LABELS.items():
        for i, label in enumerate(labels):
            seen = {r.core_parts[combo][i].ok for r in results if r.ctx.n >= 2}
            assert {True, False} <= seen, (combo, label)
    states = {tri_all(*_oks(r)[combo]) for r in results for combo in CORE_LABELS}
    assert states == {True, False, None}


@pytest.mark.parametrize(("foreign", "flow_ok", "flow_label"), [
    (10, True, "외인·기관 순매수"), (-10, False, "외인·기관 순매수"), (None, True, FLOW_SKIPPED),
], ids=["순매수", "순매도", "데이터 없음"])
def test_core_part_labels_and_values(foreign: float | None, flow_ok: bool, flow_label: str) -> None:
    trend = [] if foreign is None else [{"date": f"2025030{d}", "foreign": foreign, "organ": 1} for d in range(6, 1, -1)]
    result = compute(_crash_bars(), {"trend": trend})
    assert _labels(result) == {
        "R1": CORE_LABELS["R1"], "R5": CORE_LABELS["R5"],
        "R3": [*CORE_LABELS["R3"][:-1], flow_label], "R4": [*CORE_LABELS["R4"][:-1], flow_label],
    }
    assert _oks(result) == {
        "R1": [True, True, True, False],
        "R5": [True, False, False, True],
        "R3": [False, False, False, flow_ok],
        "R4": [True, False, flow_ok],
    }


@pytest.mark.parametrize("count", [0, 1])
def test_core_parts_are_unknown_without_two_bars(count: int) -> None:
    result = compute(_crash_bars()[:count], {})
    assert _labels(result) == CORE_LABELS
    assert _oks(result) == {combo: [None] * len(labels) for combo, labels in CORE_LABELS.items()}


def test_invalid_date_is_rejected() -> None:
    """원본은 형식이 틀린 날짜를 한 주로 합쳐 버리지만, 여기서는 조용한 오판 대신 오류를 낸다."""
    bars = [Bar(f"2025-01-0{d}", 100, 110, 90, 105, 10) for d in (2, 3)]
    with pytest.raises(ValueError):
        compute(bars, {})


def test_number_formatting_follows_javascript() -> None:
    assert [to_fixed(x, 0) for x in (0.5, 2.5, -0.4, -0.0)] == ["1", "3", "-0", "0"]
    assert [to_fixed(x, 2) for x in (1.005, 1.125, 12)] == ["1.00", "1.13", "12.00"]
    assert [number_str(x) for x in (2.0, 1.25, 0.0)] == ["2", "1.25", "0"]
    assert [round_locale(x) for x in (5200.5, -410, -0.3, 0)] == ["5,201", "-410", "-0", "0"]
    assert [fmt_pct(x) for x in (0.05, -0.00001, None)] == ["+5.00%", "-0.00%", "확인 불가"]


def test_plan_reason_for_overheated_signal() -> None:
    bars = _crash_bars()
    bars[-1] = Bar(bars[-1].date, 100, 130, 100, 130, 100)
    result = compute(bars, {})
    assert result.signal.stage == 5
    assert result.plan is None
    assert result.plan_reason == "과열 단계로 신규 진입 금지"


def test_pullback_plan_lower_bound() -> None:
    result = compute(_crash_bars(), {})
    signal = replace(result.signal, stage=2, name="매집", sub="")
    ctx = replace(result.ctx, ma20=100, close=98)
    plan, reason = build_plan_with_reason(ctx, signal, result.levels)
    assert plan is None
    assert reason == "종가가 눌림 진입 하단(20일선의 99%) 미만"
    plan, reason = build_plan_with_reason(replace(ctx, close=99), signal, result.levels)
    assert plan is not None and reason is None


# ── 매매 계획 규칙 (원본과 다르게 바꾼 부분) ──


def _flat_plan(*resistances: int, stage: int = 3, exclusions: tuple[str, ...] = ()):
    """종가·고가가 모두 10,000원인 횡보. 진입 10,000 / 손절 9,700(-3% 하한)이라 1R 은 300원이다."""
    days = [(date(2025, 1, 1) + timedelta(days=i)).strftime("%Y%m%d") for i in range(65)]
    result = compute([Bar(d, 10_000, 10_000, 9_990, 10_000, 100) for d in days], {})
    signal = replace(result.signal, stage=stage, sub="")
    plan, reason = build_plan_with_reason(
        result.ctx, signal, Levels([], [Level(p, 10) for p in resistances]), exclusions,
    )
    assert reason is None and (plan.entry, plan.stop) == (10_000, 9_700)
    return plan


@pytest.mark.parametrize(("resistances", "target", "rr", "label", "allowed"), [
    ((10_200, 10_900), 10_200, 0.67, "진입 금지", False),  # 예전에는 10,200 을 건너뛰고 10,900(손익비 3)을 썼다
    ((10_300,), 10_300, 1.0, "부족, 물량 축소 또는 대기", True),
    ((10_450,), 10_450, 1.5, "가능", True),
    ((10_600,), 10_600, 2.0, "우수", True),
    ((10_005, 10_600), 10_600, 2.0, "우수", True),  # 호가로 내리면 진입가와 같은 저항
], ids=["가까운 저항", "손익비 1 경계", "1.5", "2", "한 호가 안의 저항"])
def test_target_is_nearest_resistance(resistances, target, rr, label, allowed) -> None:
    plan = _flat_plan(*resistances)
    assert (plan.target1, plan.rr, plan.rrLabel, plan.tradeAllowed) == (target, rr, label, allowed)
    assert plan.estimatedTarget is False
    assert plan.blockReasons == ([] if allowed else [BLOCK_LOW_RR])


def test_estimated_target_is_not_labelled_excellent() -> None:
    plan = _flat_plan()
    assert (plan.target1, plan.rr, plan.estimatedTarget) == (10_600, 2.0, True)
    assert plan.rrLabel == RR_LABEL_ESTIMATED and "추정" in plan.rrLabel
    assert plan.tradeAllowed is True


def test_exclusions_block_trade_but_keep_plan() -> None:
    plan = _flat_plan(10_200, exclusions=("우선주", "스팩(SPAC)"))
    assert plan.tradeAllowed is False
    assert plan.blockReasons == ["제외 조건: 우선주", "제외 조건: 스팩(SPAC)", BLOCK_LOW_RR]


def test_accumulation_plan_is_reference_only() -> None:
    plan = _flat_plan(10_600, stage=2)
    assert (plan.rrLabel, plan.tradeAllowed, plan.blockReasons) == ("우수", False, [BLOCK_ACCUMULATION])


def test_compute_passes_exclusions_to_plan() -> None:
    blocked = [r for r in (run(n, c) for n, c in SNAPSHOTS) if r.plan and r.exclusions]
    assert blocked
    for result in blocked:
        assert [f"제외 조건: {e}" for e in result.exclusions] == result.plan.blockReasons[:len(result.exclusions)]


def test_fixtures_reach_every_plan_branch() -> None:
    plans = [r.plan for r in (run(n, c) for n, c in SNAPSHOTS) if r.plan]
    assert {p.tradeAllowed for p in plans} == {True, False}
    # 가까운 저항을 쓰면서 이 입력에는 손익비 2 이상인 실제 저항이 없다. "우수"는 test_target_is_nearest_resistance 에서 본다
    assert {p.rrLabel for p in plans} == {"가능", "부족, 물량 축소 또는 대기", "진입 금지", RR_LABEL_ESTIMATED}
    assert {BLOCK_LOW_RR, BLOCK_ACCUMULATION} <= {reason for p in plans for reason in p.blockReasons}


def test_convergence_action_matches_first_split() -> None:
    results = [r for r in (run(n, c) for n, c in SNAPSHOTS) if r.signal.stage == 3 and r.plan]
    assert results
    for result in results:
        assert "계획의 40%" in result.signal.action and result.plan.splits[0].label == "1차 매수 40%"
