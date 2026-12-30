"""판정(engine) 계층 진입점.

조건식 판정(`core.judge`), LLM 판정 검증(`core.llm_judgment`),
재판정 필요 여부(`core.llm_delta`)의 공개 진입점을 한곳에 모은다.
엔진은 네트워크와 파일 저장을 모른다. 입력은 수집·저장 계층이 준비하고,
결과 저장은 호출부가 store 계층으로 한다.
"""
from ..judge.engine import compute as judge_compute
from ..llm_delta import change_reasons, input_hash
from ..llm_judgment import validate_judgment

__all__ = ["change_reasons", "input_hash", "judge_compute", "validate_judgment"]
