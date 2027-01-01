"""종류별 공급처 설정 해석.

우선순위: 명시적 주입 → ``DATA_SOURCE_<KIND>`` → ``DATA_SOURCE`` → 기본 naver.
``DATA_SOURCE`` 는 봉과 현재가(``GLOBAL_SOURCE_KINDS``)에만 적용한다.
"""
from __future__ import annotations

import os
from collections.abc import Mapping

from .types import DATA_KINDS, DEFAULT_SOURCE

# DATA_SOURCE 하나로 함께 바뀌는 종류. 나머지는 DATA_SOURCE 를 무시한다.
GLOBAL_SOURCE_KINDS = ("daily", "minute", "quote")


def env_var_for(kind: str) -> str:
    """데이터 종류의 환경변수 이름. 모르는 종류는 명시적으로 실패한다."""
    if kind not in DATA_KINDS:
        raise ValueError(f"알 수 없는 데이터 종류: {kind!r} (가능: {', '.join(DATA_KINDS)})")
    return f"DATA_SOURCE_{kind.upper()}"


def resolve_source_name(
    kind: str | None = None,
    explicit: str | None = None,
    environ: Mapping[str, str] | None = None,
) -> str:
    """종류에 쓸 공급처 이름을 정한다. kind 가 없으면 전역 설정만 본다."""
    env = os.environ if environ is None else environ
    if explicit:
        return explicit.strip().lower()
    if kind is not None:
        per_kind = env.get(env_var_for(kind))
        if per_kind:
            return per_kind.strip().lower()
        if kind not in GLOBAL_SOURCE_KINDS:
            return DEFAULT_SOURCE
    return (env.get("DATA_SOURCE") or DEFAULT_SOURCE).strip().lower()
