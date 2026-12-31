"""engine 계층: 계산 결과 불변(golden)과 기존 import 호환.

규칙 판정 77종의 상세 대조는 tests/test_judge_engine.py 의 parity fixture 가
맡는다. 여기서는 engine 진입점으로 옮긴 뒤에도 같은 계산·해시가 나오는지와
기존 경로가 같은 모듈을 가리키는지를 고정한다.
"""
from datetime import date

from core import engine


def test_engine_진입점():
    for name in ("compute", "judge_compute", "build_judges", "validate_judgment",
                 "change_reasons", "input_hash", "build_candidate",
                 "judgment_deadline", "plan_stocks"):
        assert callable(getattr(engine, name)), name
    assert engine.judge_compute is engine.compute


def test_기존_import_호환은_같은_모듈():
    import core.judge
    import core.judge.plan
    import core.llm_delta
    import core.llm_judgment
    import core.plan_judgments
    from core.engine import judge as engine_judge
    from core.engine.judge import plan as engine_plan

    # 패키지 자체는 재수출 shim 이고, submodule 은 같은 모듈이다
    assert core.judge.Bar is engine_judge.Bar
    assert core.judge.plan is engine_plan
    assert core.llm_delta is engine.llm_delta
    assert core.llm_judgment is engine.llm_judgment
    assert core.plan_judgments is engine.plan_judgments
    assert core.judge.Bar is engine.Bar


def test_plan_후보_해시_golden():
    stock = {
        "code": "005930", "name": "삼성전자", "market": "KOSPI",
        "base_date": "2026-12-28", "price": 10000, "pct_change": 1.0,
        "score": 80, "verdict": "매수", "stage": 3, "stage_name": "x",
        "stage_sub": "y", "matched": ["C01"], "unknown": [],
        "plan": {"entry": 10000, "stop": 9500, "target": 11000},
        "checklist": [], "supports": [], "resistances": [],
        "breakout_line": None, "exclusions": [], "missing_inputs": [],
    }
    assert engine.build_candidate(stock)["input_hash"] == (
        "d97403d425916b1d2174c5b35c2e9db475d69e5b2b8ef01bd4dc656fb4acc108"
    )
    assert engine.judgment_deadline(date(2026, 12, 28)).isoformat() == (
        "2026-12-29T09:00:00+09:00"
    )


def test_llm_입력_해시_golden():
    state = {"stock": {
        "code": "005930",
        "candles": {"bars": [{"date": "20261228", "close": 10000, "confirmed": True}]},
        "flow": {"foreign": 1}, "levels": {}, "range_52w": {},
    }}
    assert engine.input_hash(state) == (
        "7e6b9e184e8b1c110ab1d6376fcf44806ce41d47919d1f246e2c648ade429a1b"
    )
    assert engine.llm_input_hash is engine.input_hash
