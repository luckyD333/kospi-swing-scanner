"""수집(collector) 계층 공개 진입점.

데이터 종류별로 공급처를 교체할 수 있다. 설정 우선순위는 명시적 주입 →
``DATA_SOURCE_<KIND>`` → ``DATA_SOURCE`` → 기본 naver 다. ``DATA_SOURCE`` 는
봉과 현재가(daily, minute, quote)에만 적용하고, 판정 입력 수집
(``create_judge_collector``)은 이 값을 보지 않는다. 미등록 공급처는
명시적으로 실패한다.

종류: universe, ranking, etf, quote, daily, minute, index_quote,
index_daily, macro, flow, financials, news, disclosure.

V-KOSPI(증권플러스), VIX(yfinance), 다른 사이트 공포탐욕지수는 고정
공급처라 이 설정들의 대상이 아니며 각각
``core.collector.stockplus`` / ``yfinance`` / ``peers`` 가 맡는다.
"""
from .config import env_var_for, resolve_source_name
from .facade import JUDGE_KINDS, JudgeCollector, create_judge_collector
from .registry import (
    available_sources,
    create_source,
    create_sources_for_kinds,
    register_source,
)
from .types import (
    DATA_KINDS,
    RAW_ITEM_KINDS,
    DailyDataSource,
    EtfListUnavailable,
    JudgeDataClient,
)

__all__ = [
    "DATA_KINDS",
    "JUDGE_KINDS",
    "RAW_ITEM_KINDS",
    "DailyDataSource",
    "EtfListUnavailable",
    "JudgeCollector",
    "JudgeDataClient",
    "available_sources",
    "create_judge_collector",
    "create_source",
    "create_sources_for_kinds",
    "env_var_for",
    "register_source",
    "resolve_source_name",
]
