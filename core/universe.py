"""
core/universe.py — 종목 유니버스 필터 (Naver 단일 소스).

Strategy D v2 §3.4 (시총·유동성·상장경과·관리종목 등) 구현.
시가총액은 네이버 시총 페이지 크롤링 raw 값을 사용.

거래정지는 시총 목록의 당일 거래량으로 제외. 관리종목 제외는 소스가
메타데이터를 제공하지 않으면 스킵.

PR-B: ProductType 분류 (STOCK/ETN/ETF/REIT/SPAC/UNKNOWN) 부여 — 풀 분리 동력.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

from .data_fetch import DataClient
from .decision.product_type import (
    ProductType,
    classify,
    is_swing_ineligible_product_name,
)

logger = logging.getLogger(__name__)


@dataclass
class UniverseFilter:
    """시총 + 유동성 필터 파라미터 (모두 inclusive 범위)."""
    min_market_cap_bil: float = 5000.0      # 최소 시총 (억) — 2026-05-19 상향: 베타 추정 안정성 + 슬리피지 감소
    max_market_cap_bil: float = 30000.0     # 최대 시총 (억)
    min_daily_volume: int = 100_000          # 일 최소 거래량
    market: str = "KOSPI"
    max_universe_size: int | None = 100  # 일반 주식 거래량 상위 N (None = 무제한)
    max_etf_size: int = 100              # ETF 거래대금 상위 N (0 = 제외)
    allowed_codes: frozenset[str] | None = None  # 지정 시 이 주식만 대상 (상위 N 컷보다 먼저 적용, ETF 는 무관)
    etf_names: dict[str, str] | None = None
    """수집 때 고른 ETF (ticker → 종목명, 이름을 모르면 빈 문자열). 지정 시 다시 고르지 않고 이 목록을 쓴다."""


@dataclass
class UniverseResult:
    """필터 통과 ticker + 시총 lookup + ProductType 분류 (PR-B)."""
    tickers: list[str]
    cap_lookup: dict[str, float]   # ticker → 원 단위 시총 (네이버 raw)
    name_lookup: dict[str, str]    # ticker → 종목명
    pre_cap_limit_size: int = 0    # top-N 컷 전 주식 + ETF 수
    product_type_lookup: dict[str, ProductType] = field(default_factory=dict)
    """ticker → ProductType. ETF API 명단 + 종목명 키워드 + 코드 prefix 분류 (PR-B)."""


def from_judge_screen(screen: dict) -> UniverseResult:
    """합산 순위를 통과한 종목에는 단일 시장 시총·거래량 제한을 다시 적용하지 않는다."""
    rows = screen["stocks"] + screen["failed"]
    names = {row["code"]: row.get("name") or row["code"] for row in rows}
    return UniverseResult(
        tickers=list(names), name_lookup=names, cap_lookup={}, pre_cap_limit_size=len(names),
        product_type_lookup=dict.fromkeys(names, ProductType.STOCK),
    )


def build_universe(
    client: DataClient,
    target_date: str,
    filt: UniverseFilter,
) -> UniverseResult:
    """
    Phase 1 유니버스 필터링 (Naver 단일 소스).

    절차:
      1) 네이버 전종목 + 추정 시총 (주식 목록 JSON API 1회)
      2) 일반 주식: 시총 범위 [min, max]억 + 당일 거래량 필터
      3) ETF: 수집 때 고른 목록(etf_names) 그대로. 없으면 거래대금 순으로 직접 선정
         (주식용 시총 범위·거래량·allowed_codes 미적용)
      4) 부적합 상품 제외 후 주식은 거래량 상위 N개, ETF 는 거래대금 상위 N개 선택

    실패 모드:
      - 시총 조회 실패 → 필터 없이 전종목 통과 (warning)
    """
    all_tickers = client.get_tickers(filt.market, target_date)

    def stock_allowed(ticker: str) -> bool:
        return filt.allowed_codes is None or ticker in filt.allowed_codes

    cap_lookup: dict[str, float] = {}
    name_lookup: dict[str, str] = {}
    volume_lookup: dict[str, float] | None = None
    value_lookup: dict[str, float] = {}  # 거래대금 (ETF 순위용)

    # 1) 네이버에서 추정 시총 + 종목명 확보
    cap_df = client.get_market_cap(filt.market, target_date)
    if not cap_df.empty and "시가총액" in cap_df.columns:
        cap_lookup = cap_df["시가총액"].to_dict()
        if "종목명" in cap_df.columns:
            name_lookup = cap_df["종목명"].to_dict()
        if "거래량" in cap_df.columns:
            volume_lookup = cap_df["거래량"].astype(float).fillna(0).to_dict()
        if "거래대금" in cap_df.columns:
            value_lookup = cap_df["거래대금"].astype(float).dropna().to_dict()

    # 2) 시총 lookup 자체가 없으면 필터 우회 (주식만. ETF 여부를 가릴 이름이 없어 ETF 는 더하지 않는다)
    if not cap_lookup:
        logger.warning("  시가총액 조회 실패. 필터 없이 전종목 진행.")
        return UniverseResult(
            tickers=[t for t in all_tickers if stock_allowed(t)],
            cap_lookup={},
            name_lookup=name_lookup,
            pre_cap_limit_size=0,
        )

    # 3) ProductType 분류 (PR-B) — ETF 명단 1회 fetch 후 ticker 별 매핑.
    try:
        etf_list = client.get_etf_list(target_date)
    except Exception as e:
        logger.warning(f"ETF 명단 fetch 실패, 키워드/prefix 만으로 분류: {e}", exc_info=True)
        etf_list = set()
    product_type_lookup: dict[str, ProductType] = {
        t: classify(t, name_lookup.get(t, ""), etf_list)
        for t in all_tickers
    }
    if filt.etf_names is not None:
        # 스캔 시점에 ETF 목록 조회가 실패해도 수집 때 기록한 이름과 유형으로 스캔한다
        for ticker, name in filt.etf_names.items():
            if name and not name_lookup.get(ticker):
                name_lookup[ticker] = name
            # 이름이 '리츠'로 끝나는 ETF 를 classify 가 REIT 로 보내지 않게 ETN 만 걸러낸다
            is_etn = classify(ticker, name_lookup.get(ticker, ""), {ticker}) == ProductType.ETN
            product_type_lookup[ticker] = ProductType.ETN if is_etn else ProductType.ETF
    unknown_count = sum(
        1 for pt in product_type_lookup.values() if pt == ProductType.UNKNOWN
    )
    if unknown_count:
        logger.info(f"  ProductType UNKNOWN 분류: {unknown_count}건 (D2 안전 분리)")

    def volume_ok(ticker: str) -> bool:
        return (
            volume_lookup is None
            or volume_lookup.get(ticker, 0) >= filt.min_daily_volume
        )

    stocks = [
        ticker for ticker in all_tickers
        if product_type_lookup[ticker] not in (ProductType.ETF, ProductType.ETN)
        and filt.min_market_cap_bil
        <= cap_lookup.get(ticker, 0) / 100_000_000
        <= filt.max_market_cap_bil
        and volume_ok(ticker)
        and stock_allowed(ticker)
    ]
    etf_source = all_tickers if filt.etf_names is None else filt.etf_names
    etfs = [
        ticker for ticker in etf_source
        if product_type_lookup[ticker] == ProductType.ETF
    ]

    before_name_filter = stocks + etfs
    stocks = [
        ticker for ticker in stocks
        if not is_swing_ineligible_product_name(name_lookup.get(ticker, ""))
    ]
    etfs = [
        ticker for ticker in etfs
        if not is_swing_ineligible_product_name(name_lookup.get(ticker, ""))
    ]
    eligible = stocks + etfs
    if len(eligible) < len(before_name_filter):
        eligible_set = set(eligible)
        excluded = [t for t in before_name_filter if t not in eligible_set]
        sample = ", ".join(
            f"{t}({name_lookup.get(t, t)})"
            for t in excluded[:5]
        )
        suffix = "..." if len(excluded) > 5 else ""
        logger.info(
            f"  스윙 부적합 상품명 제외: {len(excluded)}건 (예: {sample}{suffix})"
        )

    rank_lookup = volume_lookup or cap_lookup
    stocks.sort(key=lambda ticker: rank_lookup.get(ticker, 0), reverse=True)
    if filt.etf_names is None:  # 수집 때 고른 목록은 이미 거래대금 순이다
        etf_rank = value_lookup or rank_lookup
        etfs.sort(key=lambda ticker: etf_rank.get(ticker, 0), reverse=True)
    pre_limit = len(stocks) + len(etfs)
    if filt.max_universe_size is not None:
        stocks = stocks[:filt.max_universe_size]
    etfs = etfs[:filt.max_etf_size] if filt.max_etf_size > 0 else []
    logger.info(
        f"  유니버스: 주식(거래량 상위) {len(stocks)}개 + ETF(거래대금 상위) {len(etfs)}개"
    )

    return UniverseResult(
        tickers=stocks + etfs,
        cap_lookup=cap_lookup,
        name_lookup=name_lookup,
        pre_cap_limit_size=pre_limit,
        product_type_lookup=product_type_lookup,
    )
