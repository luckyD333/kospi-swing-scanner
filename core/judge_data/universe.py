"""판정 유니버스: 거래량 상위 500 ∩ 시가총액 상위 500 (KOSPI·KOSDAQ 합산 순위).

기존 자산은 쓰지 않는다. market_snapshot.json 은 시총 5,000억~3조 범위의 거래량 상위 100 + ETF 30 으로
이미 잘린 목록이고, .cache/universe 는 KOSPI 만 담으며 거래량과 종목 유형이 없어 전 시장 순위를 만들 수 없다.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from concurrent.futures import Executor
from dataclasses import dataclass, replace
from typing import Any

from .client import NaverJudgeClient
from .convert import is_preferred, is_spac, num

RANKING_URL = "https://m.stock.naver.com/api/stocks/{kind}/{market}?page={page}&pageSize=100"
MARKETS = ("KOSPI", "KOSDAQ")
PAGES = range(1, 6)
TOP_N = 500
MIN_PRICE = 1000
# 유형(stockEndType)이 빈 응답에만 쓰는 보조 판정. ETF 이름은 "브랜드 + 공백"으로 시작한다.
# 공백까지 봐야 BNK금융지주 같은 보통주를 지우지 않는다. 새 브랜드가 나오면 추가한다.
_ETF_NAME = re.compile(
    r"(?:KODEX|TIGER|RISE|KBSTAR|ACE|KINDEX|SOL|SMART|PLUS|ARIRANG|HANARO|KIWOOM|KOSEF|히어로즈|TIMEFOLIO|TIME"
    r"|KoAct|WON|WOORI|1Q|KTOP|FOCUS|TREX|마이티|파워|UNICORN|BNK|HK|ITF|VITA|에셋플러스|마이다스|DAISHIN343"
    r"|TRUSTON|MASTER|아이엠에셋|IBK|KCGI|더제이|HEUNGKUK)\s|.*(?:ETF|ETN)",
    re.IGNORECASE,
)
DEFINITION = "거래량 상위 500 ∩ 시가총액 상위 500 (KOSPI·KOSDAQ 합산), 우선주·ETF·스팩·1,000원 미만 제외"


@dataclass(frozen=True, slots=True)
class UniverseEntry:
    code: str
    name: str
    market: str
    price: float
    volume: float
    market_cap_eok: float
    end_type: str
    volume_rank: int | None = None
    market_cap_rank: int | None = None


@dataclass(frozen=True, slots=True)
class Universe:
    """partial 은 순위 페이지 일부가 실패해 순위가 어긋났을 수 있다는 뜻."""

    entries: list[UniverseEntry]
    intersection_count: int
    excluded: dict[str, int]
    partial: bool


def parse_ranking_page(response: Any, market: str) -> list[UniverseEntry] | None:
    """순위 한 페이지. 응답 형식이 다르면 None."""
    stocks = response.get("stocks") if isinstance(response, dict) else None
    if not isinstance(stocks, list):
        return None
    entries = []
    for s in (x for x in stocks if isinstance(x, dict)):
        code, price = str(s.get("itemCode") or "").strip().upper(), num(s.get("closePrice"))
        if not re.fullmatch(r"[0-9A-Z]{6}", code) or price is None or price <= 0:
            continue
        entries.append(UniverseEntry(
            code=code,
            name=str(s.get("stockName") or "").strip(),
            market=market,
            price=price,
            volume=num(s.get("accumulatedTradingVolume")) or 0.0,
            market_cap_eok=num(s.get("marketValue")) or 0.0,
            end_type=str(s.get("stockEndType") or ""),
        ))
    return entries


def exclusion_reason(entry: UniverseEntry) -> str | None:
    end_type = entry.end_type.strip().lower()
    # 빈 유형을 모두 빼면 응답에서 필드가 사라질 때 유니버스가 통째로 비므로 이름으로 ETF 만 거른다
    if end_type != "stock" and (end_type or _ETF_NAME.match(entry.name)):
        return "etf"
    # 종목코드가 0 으로 끝나는 '1우'·'우B'·전환우선주까지 이름으로 거른다
    if re.search(r"([0-9]우|우[BC])(\(전환\))?\Z", entry.name) or is_preferred(entry.code, entry.name):
        return "preferred"
    if is_spac(entry.name):
        return "spac"
    return "low_price" if entry.price < MIN_PRICE else None


def _merge(
    by_code: dict[str, UniverseEntry], rows: list[UniverseEntry], rank_field: str,
    key: Callable[[UniverseEntry], float],
) -> None:
    """순위를 코드별로 합친다. 중복 코드는 종목 정보는 처음 것, 순위는 마지막(가장 낮은) 것이 남는다."""
    for rank, row in enumerate(sorted(rows, key=key, reverse=True), start=1):
        first = by_code.get(row.code, row)
        by_code[row.code] = replace(first, end_type=first.end_type or row.end_type, **{rank_field: rank})


def select_universe(
    by_volume: list[UniverseEntry], by_market_cap: list[UniverseEntry], partial: bool = False,
) -> Universe:
    """두 순위의 교집합에서 제외 규칙을 적용한다. 결과는 거래량 순.

    원본 buildUniverse 처럼 전체 행을 병합한 뒤 최종 순위로 자른다. 먼저 자르면 중복 종목의 순위가 달라진다.
    """
    by_code: dict[str, UniverseEntry] = {}
    _merge(by_code, by_volume, "volume_rank", lambda e: e.volume)
    _merge(by_code, by_market_cap, "market_cap_rank", lambda e: e.market_cap_eok)
    entries: list[UniverseEntry] = []
    excluded = {"etf": 0, "preferred": 0, "spac": 0, "low_price": 0}
    common = [
        e for e in by_code.values()
        if e.volume_rank is not None and e.volume_rank <= TOP_N
        and e.market_cap_rank is not None and e.market_cap_rank <= TOP_N
    ]
    for entry in common:
        reason = exclusion_reason(entry)
        if reason is None:
            entries.append(entry)
        else:
            excluded[reason] += 1
    return Universe(entries, len(common), excluded, partial)


def fetch_universe(client: NaverJudgeClient, executor: Executor) -> Universe | None:
    """두 순위 중 하나라도 비면 None. 장 시작 전(PREOPEN)에는 네이버가 거래량 순위를 빈 목록으로 준다."""
    targets = [(kind, m, p) for kind in ("quantTop", "marketValue") for m in MARKETS for p in PAGES]
    responses = executor.map(
        lambda t: client.fetch_json(RANKING_URL.format(kind=t[0], market=t[1], page=t[2])), targets,
    )
    rows: dict[str, list[UniverseEntry]] = {"quantTop": [], "marketValue": []}
    partial = False
    for (kind, market, _), response in zip(targets, responses, strict=True):
        page = parse_ranking_page(response, market)
        if page is None:
            partial = True
        else:
            rows[kind].extend(page)
    if not rows["quantTop"] or not rows["marketValue"]:
        return None
    return select_universe(rows["quantTop"], rows["marketValue"], partial)
