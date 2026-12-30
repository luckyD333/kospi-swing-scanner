"""판정단 대조 테스트 공용 입력·기대값 로더와 비교 함수."""
from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any
from unittest.mock import patch

from core.judge import Bar, Computed, ExtraData, Plan, compute
from core.judge.plan import PlanSplit

FIXTURES = Path(__file__).parent / "fixtures" / "judge"


def _load(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


INPUTS = _load("inputs.json")
EXPECTED = _load("expected.json")
DEFINITIONS = _load("definitions.json")
SNAPSHOTS = [(name, cut) for name, case in INPUTS.items() for cut in case["cuts"]]


def to_bars(rows: list[list[Any]]) -> list[Bar]:
    return [Bar(*row) for row in rows]


@cache
def run(name: str, cut: int) -> Computed:
    case = INPUTS[name]
    raw = dict(case["extra"])
    index_rows = raw.pop("indexBars")
    extra = ExtraData.from_dict(raw)
    extra.indexBars = None if index_rows is None else to_bars(index_rows)
    return compute(to_bars(case["bars"][:cut]), extra)


@cache
def run_with_original_plan(name: str, cut: int) -> Computed:
    """계획만 원본 값으로 바꿔 계산한다.

    매매 계획은 원본과 일부러 다르다(core/judge/plan.py 상단). 계획을 입력으로 쓰는 점수·판정단 투표가
    여전히 원본과 같은 식인지는 원본 계획을 넣어 대조한다.
    """
    want = EXPECTED[name][str(cut)]["plan"]
    plan = None if want is None else Plan(
        **{**want, "splits": [PlanSplit(**s) for s in want["splits"]]}, tradeAllowed=True, blockReasons=[],
    )
    with patch("core.judge.engine.build_plan_with_reason", return_value=(plan, None)):
        return run.__wrapped__(name, cut)


def snapshots() -> list[dict[str, Any]]:
    return [snap for cuts in EXPECTED.values() for snap in cuts.values()]


def differences(actual: Any, want: Any, tolerance: float = 0.0, path: str = "") -> list[str]:
    """값이 다른 위치 목록. tolerance 는 실수에만 적용하고 참/거짓은 숫자와 섞지 않는다."""
    if isinstance(want, dict):
        if not isinstance(actual, dict) or actual.keys() != want.keys():
            return [f"{path}: 키 불일치 {actual!r} != {want!r}"]
        return [d for k in want for d in differences(actual[k], want[k], tolerance, f"{path}.{k}")]
    if isinstance(want, list):
        if not isinstance(actual, list) or len(actual) != len(want):
            return [f"{path}: 목록 불일치 {actual!r} != {want!r}"]
        return [d for i, w in enumerate(want) for d in differences(actual[i], w, tolerance, f"{path}[{i}]")]
    if want is None or isinstance(want, bool) or isinstance(actual, bool) or actual is None:
        same = actual is want
    elif isinstance(want, str) or isinstance(actual, str):
        same = actual == want
    else:
        same = abs(actual - want) <= tolerance
    return [] if same else [f"{path}: {actual!r} != {want!r}"]
