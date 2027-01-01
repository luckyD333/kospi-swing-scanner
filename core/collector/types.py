"""collector 데이터 종류와 공급처 계약.

데이터 종류(kind)마다 공급처를 따로 고를 수 있다. 종류별 환경변수는
``DATA_SOURCE_<KIND>`` (예: ``DATA_SOURCE_QUOTE``)이고, 없으면 기본 공급처
naver 를 쓴다. daily, minute, quote 는 그 사이에 ``DATA_SOURCE`` 를 본다.
해석은 ``core.collector.config`` 가 맡는다.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Protocol

import pandas as pd

# 공급처를 종류별로 교체할 수 있는 데이터 종류 전체.
DATA_KINDS: tuple[str, ...] = (
    "universe",      # 종목 목록·시총
    "ranking",       # 판정 유니버스 순위 (거래량·시총 상위)
    "etf",           # ETF/ETN 목록
    "quote",         # 종목 현재가·기본 정보
    "daily",         # 종목 일봉
    "minute",        # 종목 분봉
    "index_quote",   # 지수 현재값
    "index_daily",   # 지수 일봉
    "macro",         # 환율·유가·금리
    "flow",          # 수급
    "financials",    # 재무·펀더멘털
    "news",          # 뉴스
    "disclosure",    # 공시
)

# 판정 입력 원본 항목 → 데이터 종류. 항목 이름은 judge_cache 에 저장되는 키와 같다.
RAW_ITEM_KINDS: dict[str, str] = {
    "integration": "financials",
    "finance_annual": "financials",
    "finance_quarter": "financials",
    "trend": "flow",
    "news": "news",
    "disclosure": "disclosure",
}

DEFAULT_SOURCE = "naver"


class EtfListUnavailable(RuntimeError):
    """ETF 목록 조회 실패. 소스가 이미 경고를 남겼으므로 호출부는 다시 경고하지 않는다."""


class DailyDataSource(ABC):
    """수집 공급처 인터페이스.

    종류별 메서드는 선택적이다. 구현하지 않은 종류를 그 공급처로 지정하면
    기본 구현이 명시적으로 실패하거나 빈 결과를 돌려주어, 조용히 다른
    공급처로 넘어가지 않는다.
    """

    name: str = "base"

    @abstractmethod
    def get_tickers(self, market: str, target_date: str) -> list[str]:
        """universe: 시장 전종목 코드 목록."""
        ...

    @abstractmethod
    def get_ticker_name(self, ticker: str) -> str:
        """universe: 종목명."""
        ...

    @abstractmethod
    def get_ohlcv(
        self, ticker: str, start: str, end: str, timeframe: str = "1D"
    ) -> pd.DataFrame:
        """
        daily/minute/index_daily: OHLCV 시계열 반환. `timeframe`:
          - "1D": 일봉 (종목코드 자리에 KOSPI/KOSDAQ 을 넣으면 지수 일봉)
          - "1m": 1분봉
        """
        ...

    def get_market_cap(self, market: str, target_date: str) -> pd.DataFrame:
        """universe: 시총 등. 선택적. 구현 안 하면 빈 DataFrame 반환"""
        return pd.DataFrame()

    def get_fundamentals(self, market: str, target_date: str) -> pd.DataFrame:
        """
        financials: 펀더멘털 데이터 (PER/ROE/외인비율/naver_url) 반환.

        선택적 인터페이스. 구현 안 하면 빈 DataFrame 반환 — 호출 측은 비어 있어도
        동작해야 한다.

        반환 컬럼: per, roe, foreign_pct, naver_url (모두 None 가능, JSON 호환).
        인덱스는 ticker.
        """
        return pd.DataFrame(columns=["per", "roe", "foreign_pct", "naver_url"])

    def get_etf_list(self, target_date: str) -> set[str]:
        """etf: ETF/ETN itemcode 통합 명단. ProductType 분류용 (PR-B).

        선택적 인터페이스. 구현 안 하면 빈 set 반환 — 분류기가 이름 키워드/코드
        prefix 만으로 동작 (UNKNOWN 폴백 빈도 ↑).
        """
        return set()

    def skip_etf_list(self, reason: str) -> None:
        """이번 실행에서 ETF 목록을 조회하지 않게 한다. ETF 목록이 없는 소스는 할 일이 없다."""
        return

    def get_current_quote(self, ticker: str) -> dict | None:
        """quote: 종목 현재가·등락률."""
        raise NotImplementedError(f"{self.name}: 현재가(quote) 수집 미지원")

    def get_market_index(self, market: str, target_date: str) -> dict | None:
        """index_quote: 지수 현재값·등락률."""
        raise NotImplementedError(f"{self.name}: 지수 현재값(index_quote) 수집 미지원")

    def get_macro_indices(self) -> dict[str, dict]:
        """macro: USD/KRW·WTI·국고채3Y 현재값·변화."""
        raise NotImplementedError(f"{self.name}: 매크로(macro) 수집 미지원")

    def fetch_ranking(self, ranking: str, market: str, page: int) -> Any | None:
        """ranking: 판정 유니버스 순위 한 페이지 원본 응답. 실패는 None."""
        raise NotImplementedError(f"{self.name}: 순위(ranking) 수집 미지원")

    def fetch_basic(self, code: str) -> Any | None:
        """quote: 판정 입력용 종목 기본 정보 원본 응답. 실패는 None."""
        raise NotImplementedError(f"{self.name}: 기본 정보(quote) 수집 미지원")

    def fetch_chart(self, chart_kind: str, code: str, start: str, end: str) -> Any | None:
        """daily/index_daily: 판정 입력용 일봉 차트 원본 응답.

        chart_kind 는 "item"(종목) 또는 "index"(지수), start/end 는 YYYYMMDD.
        실패는 None.
        """
        raise NotImplementedError(f"{self.name}: 차트({chart_kind}) 수집 미지원")

    def fetch_item(self, item: str, code: str) -> Any | None:
        """flow/financials/news/disclosure: 판정 입력 원본 항목 응답. 실패는 None."""
        raise NotImplementedError(f"{self.name}: 판정 입력 항목({item}) 수집 미지원")


class JudgeDataClient(Protocol):
    """판정 입력 수집(core.judge_data)이 요구하는 collector 진입점.

    종류별 공급처 선택은 구현체(JudgeCollector)가 내부에서 한다. 조회 실패는
    예외 대신 None 으로 돌려주어 호출부가 확인 불가로 처리한다. 단, 공급처
    설정 오류(미등록)는 생성 시점에 명시적으로 실패한다.

    daily_cache_usable 은 전략 수집이 저장한 일봉 캐시를 판정에 써도 되는지다.
    전략용 일봉과 판정 일봉의 공급처가 다르면 False 다.
    """

    daily_cache_usable: bool

    def fetch_ranking(self, ranking: str, market: str, page: int) -> Any | None: ...

    def fetch_basic(self, code: str) -> Any | None: ...

    def fetch_chart(self, chart_kind: str, code: str, start: str, end: str) -> Any | None: ...

    def fetch_item(self, item: str, code: str) -> Any | None: ...
