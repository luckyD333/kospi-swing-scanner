"""판정 입력 수집용 collector 진입점.

순위·기본 정보·일봉·지수 일봉·수급·재무·뉴스·공시를 종류별 공급처로
나눠 보낸다. 같은 공급처로 해석되는 종류는 인스턴스를 공유하므로 전체
수집 제한 시간(max_seconds)도 하나로 유지된다.
"""
from __future__ import annotations

import os
from typing import Any

from .config import resolve_source_name
from .registry import create_sources_for_kinds
from .types import RAW_ITEM_KINDS

# 판정 입력 수집이 쓰는 종류. 차트는 종목 daily / 지수 index_daily 로 갈린다.
JUDGE_KINDS = ("ranking", "quote", "daily", "index_daily", "flow", "financials", "news", "disclosure")


class JudgeCollector:
    """종류별 공급처를 묶은 판정 입력 수집기. core.judge_data 가 이 인터페이스만 본다."""

    def __init__(self, sources: dict[str, Any], *, daily_cache_usable: bool = True) -> None:
        missing = [kind for kind in JUDGE_KINDS if kind not in sources]
        if missing:
            raise ValueError(f"판정 수집 공급처 누락: {', '.join(missing)}")
        self.sources = sources
        self.daily_cache_usable = daily_cache_usable

    def _provider(self, kind: str, method: str) -> Any:
        provider = self.sources[kind]
        fn = getattr(provider, method, None)
        if fn is None:
            name = getattr(provider, "name", type(provider).__name__)
            raise NotImplementedError(f"{name}: {kind} 수집 메서드 {method} 미지원")
        return fn

    def fetch_ranking(self, ranking: str, market: str, page: int) -> Any | None:
        return self._provider("ranking", "fetch_ranking")(ranking, market, page)

    def fetch_basic(self, code: str) -> Any | None:
        return self._provider("quote", "fetch_basic")(code)

    def fetch_chart(self, chart_kind: str, code: str, start: str, end: str) -> Any | None:
        kind = "index_daily" if chart_kind == "index" else "daily"
        return self._provider(kind, "fetch_chart")(chart_kind, code, start, end)

    def fetch_item(self, item: str, code: str) -> Any | None:
        kind = RAW_ITEM_KINDS.get(item)
        if kind is None:
            raise ValueError(f"알 수 없는 판정 입력 항목: {item!r} (가능: {', '.join(RAW_ITEM_KINDS)})")
        return self._provider(kind, "fetch_item")(item, code)


def create_judge_collector(
    max_seconds: float = 600.0,
    *,
    names: dict[str, str] | None = None,
) -> JudgeCollector:
    """설정(names → DATA_SOURCE_<KIND> → naver)으로 판정 수집기를 만든다.

    DATA_SOURCE 는 quote 와 daily 에도 적용하지 않는다. 판정 입력은 네이버
    원본 응답 형식을 쓰기 때문이다. 미등록 공급처 설정은 여기서 명시적으로
    실패한다. 수집 도중 항목 실패(None)와 설정 오류를 섞지 않기 위함이다.
    전략용 일봉의 공급처가 판정 일봉과 다르면 전략용 일봉 캐시도 쓰지 않게 한다.
    """
    env = {key: value for key, value in os.environ.items() if key != "DATA_SOURCE"}
    names = {
        kind: resolve_source_name(kind, explicit=(names or {}).get(kind), environ=env)
        for kind in JUDGE_KINDS
    }
    return JudgeCollector(
        create_sources_for_kinds(JUDGE_KINDS, names=names, max_seconds=max_seconds),
        daily_cache_usable=names["daily"] == resolve_source_name("daily"),
    )
