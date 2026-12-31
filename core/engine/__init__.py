"""판정(engine) 계층 진입점.

규칙 판정(`core.engine.judge`), LLM 판정 검증(`core.engine.llm_judgment`),
재판정 필요 여부(`core.engine.llm_delta`), 계획 판정 계산
(`core.engine.plan_judgments`)의 공개 진입점을 한곳에 모은다.
엔진은 네트워크와 파일 저장을 모른다. 입력은 수집·저장 계층이 준비하고,
결과 저장은 호출부가 store 계층으로 한다.

기존 `core.judge`, `core.llm_judgment`, `core.llm_delta`,
`core.plan_judgments` import 경로는 호환 shim 으로 유지한다. 운영
호출처는 이 진입점 또는 core.engine 하위 모듈을 쓴다.
"""
from .judge import (
    ALL_SCREEN_DEFS,
    CONDITION_IDS,
    CONDITIONS50,
    CORE_COMBOS,
    STRATEGIES,
    Bar,
    Computed,
    CoreComboDef,
    ExtraData,
    FinanceData,
    Judge,
    Level,
    Levels,
    Metrics,
    Plan,
    Score,
    ScreenDef,
    ScreenResult,
    Signal,
    TrendRow,
    Tri,
    VoteSummary,
    aggregate_votes,
    build_judges,
    compute,
    screen_stock,
)
from .judge import compute as judge_compute
from .llm_delta import (
    HASH_BARS,
    change_reasons,
    comparable_state,
    early_expiry_reasons,
    price_moved,
)
from .llm_delta import input_hash as llm_input_hash
from .llm_judgment import (
    JudgmentError,
    parse_filter_judgment,
    parse_price_judgment,
    validate_judgment,
)
from .plan_judgments import (
    DECISIONS,
    UNJUDGED,
    build_candidate,
    judgment_deadline,
    plan_stocks,
)
from .plan_judgments import input_hash as plan_input_hash

# 기존 진입점 이름 유지: input_hash 는 LLM 재판정 해시다.
input_hash = llm_input_hash

__all__ = [
    "ALL_SCREEN_DEFS",
    "CONDITIONS50",
    "CONDITION_IDS",
    "CORE_COMBOS",
    "DECISIONS",
    "HASH_BARS",
    "STRATEGIES",
    "UNJUDGED",
    "Bar",
    "Computed",
    "CoreComboDef",
    "ExtraData",
    "FinanceData",
    "Judge",
    "JudgmentError",
    "Level",
    "Levels",
    "Metrics",
    "Plan",
    "Score",
    "ScreenDef",
    "ScreenResult",
    "Signal",
    "TrendRow",
    "Tri",
    "VoteSummary",
    "aggregate_votes",
    "build_candidate",
    "build_judges",
    "change_reasons",
    "comparable_state",
    "compute",
    "early_expiry_reasons",
    "input_hash",
    "judge_compute",
    "judgment_deadline",
    "llm_input_hash",
    "parse_filter_judgment",
    "parse_price_judgment",
    "plan_input_hash",
    "plan_stocks",
    "price_moved",
    "screen_stock",
    "validate_judgment",
]
