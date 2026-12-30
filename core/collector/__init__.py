"""수집(collector) 계층.

종목 데이터 수집 소스의 추상화와 선택을 담당한다. 현재 구현은 네이버
(`core.data_sources.naver.NaverSource`)이고, 추후 toss open api로 교체할 때는
`DailyDataSource`를 구현한 클래스를 registry에 등록하면 된다.

소스 선택: 환경변수 `DATA_SOURCE` (기본 `naver`).
"""
from __future__ import annotations

import os
from collections.abc import Callable

from ..data_sources.base import DailyDataSource

_FACTORIES: dict[str, Callable[[], DailyDataSource]] = {}


def register_source(name: str, factory: Callable[[], DailyDataSource]) -> None:
    """수집 소스 팩토리를 등록한다. 확장 지점: 새 소스는 여기서 등록."""
    _FACTORIES[name] = factory


def available_sources() -> list[str]:
    return sorted(_FACTORIES)


def create_source(name: str | None = None) -> DailyDataSource:
    """이름으로 수집 소스를 만든다. 이름이 없으면 DATA_SOURCE 환경변수, 기본 naver."""
    key = (name or os.getenv("DATA_SOURCE") or "naver").strip().lower()
    if key == "toss":
        raise NotImplementedError(
            "toss open api 수집 소스는 아직 구현되지 않았다. "
            "DailyDataSource를 구현해 core.collector.register_source('toss', ...)로 등록할 것."
        )
    factory = _FACTORIES.get(key)
    if factory is None:
        # 기본 소스는 지연 등록해 순환 import를 피한다.
        if key == "naver":
            from ..data_sources.naver import NaverSource

            register_source("naver", NaverSource)
            factory = _FACTORIES["naver"]
        else:
            raise ValueError(f"알 수 없는 수집 소스: {key} (가능: {available_sources()})")
    return factory()


__all__ = ["DailyDataSource", "available_sources", "create_source", "register_source"]
