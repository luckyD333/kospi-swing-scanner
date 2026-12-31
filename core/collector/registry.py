"""공급처 등록 및 종류별 선택.

새 공급처는 ``register_source(name, factory)`` 로 등록한다. 특정 종류만
지원하면 ``kinds=[...]`` 로 한정한다. 등록되지 않은 공급처를 설정하면
조용히 기본값으로 넘어가지 않고 명시적으로 실패한다. toss 는 아직 구현이
없어 등록 여부와 무관하게 명시 오류다.
"""
from __future__ import annotations

import inspect
from collections.abc import Callable, Iterable
from typing import Any

from .config import resolve_source_name
from .types import DATA_KINDS

# (공급처 이름, 데이터 종류 또는 None=전 종류) → 팩토리
_FACTORIES: dict[tuple[str, str | None], Callable[..., Any]] = {}


def _create_naver(**kwargs: Any) -> Any:
    # 구현 import 를 늦춰 registry 만 쓰는 코드가 pandas/requests 를 끌어오지 않게 한다.
    from .naver import NaverCollector

    return NaverCollector(**kwargs)


def register_source(
    name: str,
    factory: Callable[..., Any],
    kinds: Iterable[str] | None = None,
) -> None:
    """수집 공급처 팩토리를 등록한다. kinds 가 없으면 모든 종류에 등록한다."""
    key = name.strip().lower()
    if kinds is None:
        _FACTORIES[(key, None)] = factory
        return
    for kind in kinds:
        if kind not in DATA_KINDS:
            raise ValueError(f"알 수 없는 데이터 종류: {kind!r} (가능: {', '.join(DATA_KINDS)})")
        _FACTORIES[(key, kind)] = factory


def available_sources(kind: str | None = None) -> list[str]:
    """등록된 공급처 이름. kind 를 주면 그 종류에 쓸 수 있는 것만."""
    names = {
        name
        for (name, registered_kind) in _FACTORIES
        if kind is None or registered_kind in (None, kind)
    }
    return sorted(names)


def _resolve_factory(name: str, kind: str | None) -> Callable[..., Any]:
    if name == "toss":
        raise NotImplementedError(
            "toss open api 수집 공급처는 아직 구현되지 않았다. "
            f"(요청 종류: {kind or '전역'}) DATA_SOURCE 설정을 naver 등 등록된 공급처로 바꿀 것."
        )
    factory = _FACTORIES.get((name, kind)) if kind is not None else None
    if factory is None:
        factory = _FACTORIES.get((name, None))
    if factory is None:
        where = f"종류 {kind!r}에 " if kind is not None else ""
        raise ValueError(
            f"알 수 없는 수집 공급처: {name!r} ({where}가능: {available_sources(kind)})"
        )
    return factory


def _instantiate(factory: Callable[..., Any], kwargs: dict[str, Any]) -> Any:
    """팩토리가 받는 인자만 넘긴다. max_seconds 같은 선택 인자를 모르는 팩토리도 등록할 수 있다."""
    if not kwargs:
        return factory()
    try:
        params = inspect.signature(factory).parameters
    except (TypeError, ValueError):
        return factory(**kwargs)
    if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        return factory(**kwargs)
    return factory(**{k: v for k, v in kwargs.items() if k in params})


def create_source(
    name: str | None = None,
    *,
    kind: str | None = None,
    **factory_kwargs: Any,
) -> Any:
    """종류(kind)에 쓸 공급처를 만든다.

    이름 결정: 명시적 name → DATA_SOURCE_<KIND> → DATA_SOURCE → naver.
    kind 가 없으면 전역 설정으로 만든다(기존 호출 호환).
    """
    resolved = resolve_source_name(kind, explicit=name)
    return _instantiate(_resolve_factory(resolved, kind), factory_kwargs)


def create_sources_for_kinds(
    kinds: Iterable[str],
    *,
    names: dict[str, str] | None = None,
    **factory_kwargs: Any,
) -> dict[str, Any]:
    """여러 종류의 공급처를 한 번에 만든다.

    같은 팩토리로 해석되는 종류끼리는 인스턴스를 공유한다. 네이버처럼
    인스턴스 안에 크롤링 캐시와 전체 제한 시간이 있는 공급처의 기존
    공유 동작을 종류 분리 뒤에도 유지하기 위함이다.
    """
    by_factory: dict[int, Any] = {}
    sources: dict[str, Any] = {}
    for kind in kinds:
        resolved = resolve_source_name(kind, explicit=(names or {}).get(kind))
        factory = _resolve_factory(resolved, kind)
        if id(factory) not in by_factory:
            by_factory[id(factory)] = _instantiate(factory, factory_kwargs)
        sources[kind] = by_factory[id(factory)]
    return sources


register_source("naver", _create_naver)
