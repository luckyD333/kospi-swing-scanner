"""판정 수집·배치 테스트용 네이버 응답 mock. 실제 네이버는 호출하지 않는다."""
from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any

from core.judge_data.convert import KST

AFTER_CLOSE = datetime(2026, 12, 28, 16, 45, tzinfo=KST)  # 월요일
INTRADAY = datetime(2026, 12, 28, 11, 0, tzinfo=KST)
TODAY = "20261228"


def ranking_row(code: str, name: str, price: str = "10,000", volume: int = 1000, cap: int = 1000,
                end_type: str = "stock") -> dict[str, Any]:
    return {
        "itemCode": code, "stockName": name, "closePrice": price, "stockEndType": end_type,
        "accumulatedTradingVolume": f"{volume:,}", "marketValue": f"{cap:,}",
    }


def chart_rows(count: int, last: str = TODAY) -> list[dict[str, Any]]:
    """last 에 끝나는 평일 일봉. 하루씩 오르내리며 완만하게 오르고 마지막 종가는 항상 10,000원."""
    days, day = [], datetime.strptime(last, "%Y%m%d")
    while len(days) < count:
        if day.weekday() < 5:
            days.append(f"{day:%Y%m%d}")
        day -= timedelta(days=1)
    rows = []
    for i, date in enumerate(reversed(days)):
        back = count - 1 - i
        close = 10_000 - back * 5 + (40 if back % 2 else 0)
        rows.append({
            "localDate": date, "openPrice": close - 20, "highPrice": close + 60, "lowPrice": close - 70,
            "closePrice": close,
            # 60봉 전 하루에 거래를 몰아 매물대(지지선)를 만든다
            "accumulatedTradingVolume": 30_000_000 if back == 60 else 1_000_000 + (i % 7) * 10_000,
        })
    return rows


def finance_table(rows: dict[str, list[str | None]], consensus: int = 0) -> dict[str, Any]:
    """rows 의 값은 오래된 순. 마지막 consensus 개 열은 추정치로 표시한다."""
    count = len(next(iter(rows.values())))
    keys = [f"{2020 + i}12" for i in range(count)]
    return {"financeInfo": {
        # 응답의 열 순서에 기대지 않는지 보려고 뒤집어 둔다
        "trTitleList": [
            {"key": k, "isConsensus": "Y" if i >= count - consensus else "N"} for i, k in enumerate(keys)
        ][::-1],
        "rowList": [
            {"title": title, "columns": {k: {"value": v} for k, v in zip(keys, values, strict=True)}}
            for title, values in rows.items()
        ],
    }}


INTEGRATION = {"totalInfos": [
    {"code": "per", "value": "12.34배"},
    {"code": "pbr", "value": "1.10배"},
    {"code": "eps", "value": "-1,234원"},
    {"code": "marketValue", "value": "1조 2,345억"},
    {"code": "dividendYieldRatio", "value": "2.50%"},
]}
TREND = [
    {
        "bizdate": f"202612{day}", "foreignerPureBuyQuant": "+1,000", "organPureBuyQuant": "-500",
        "individualPureBuyQuant": "-500", "foreignerHoldRatio": "51.20%",
    }
    for day in (28, 24, 23, 22, 21)
]
DISCLOSURE = [{"title": "주요사항보고서(자기주식취득결정)", "datetime": "2026-12-01 16:00:00"}]
NEWS = [{"items": [{"title": "대규모 공급계약 체결"}]}]


class FakeNaver:
    """collector JudgeDataClient 대역. 값이 None 이면 조회 실패.

    종류별 메서드를 네이버 URL 로 바꿔 기존 응답표(fetch_json)를 재사용한다.
    calls 에는 실제로 요청했을 URL 이 남는다.
    """

    daily_cache_usable = True

    def __init__(self, stocks: list[dict[str, Any]], **overrides: Any) -> None:
        """overrides: "코드/항목" 또는 "항목" → 응답. stocks 는 모두 KOSPI 1페이지에 둔다."""
        self.stocks = stocks
        self.overrides = overrides
        self.calls: list[str] = []

    def _default(self, code: str, item: str) -> Any:
        name = next((s["stockName"] for s in self.stocks if s["itemCode"] == code), "")
        annual = {
            "매출액": ["100", "120", "150"], "영업이익": ["10", "12", "15"], "당기순이익": ["5", "6", "7"],
            "ROE": ["11", "12", "13"], "EPS": ["100", "110", "120"], "부채비율": ["50", "45", "40"],
        }
        return {
            "basic": {
                "stockName": name, "closePrice": "10,000", "marketStatus": "CLOSE", "stockExchangeName": "KOSPI",
            },
            "chart": chart_rows(300),
            "integration": INTEGRATION,
            "trend": TREND,
            "disclosure": DISCLOSURE,
            "news": NEWS,
            "finance/annual": finance_table(annual),
            "finance/quarter": finance_table({"당기순이익": ["1", "2"], "EPS": ["10", "20"]}),
        }[item]

    def fetch_json(self, url: str) -> Any:
        self.calls.append(url)
        if ranking := re.search(r"/stocks/(\w+)/(\w+)\?page=(\d)", url):
            kind, market, page = ranking.groups()
            if kind in self.overrides:
                return self.overrides[kind]
            return {"stocks": self.stocks if market == "KOSPI" and page == "1" else []}
        if "/domestic/index/" in url:
            return self.overrides.get("index", chart_rows(250))
        if chart := re.search(r"/domestic/item/(\w+)/day", url):
            code, item = chart[1], "chart"
        elif news := re.search(r"/news/stock/(\w+)\?", url):
            code, item = news[1], "news"
        else:
            code, item = re.search(r"/api/stock/(\w+)/(.+)$", url).groups()
        for key in (f"{code}/{item}", item):
            if key in self.overrides:
                return self.overrides[key]
        return self._default(code, item)


    def fetch_ranking(self, ranking: str, market: str, page: int) -> Any:
        return self.fetch_json(
            f"https://m.stock.naver.com/api/stocks/{ranking}/{market}?page={page}&pageSize=100"
        )

    def fetch_basic(self, code: str) -> Any:
        return self.fetch_json(f"https://m.stock.naver.com/api/stock/{code}/basic")

    def fetch_chart(self, chart_kind: str, code: str, start: str, end: str) -> Any:
        return self.fetch_json(
            f"https://api.stock.naver.com/chart/domestic/{chart_kind}/{code}/day"
            f"?startDateTime={start}0000&endDateTime={end}2359"
        )

    def fetch_item(self, item: str, code: str) -> Any:
        urls = {
            "integration": f"https://m.stock.naver.com/api/stock/{code}/integration",
            "trend": f"https://m.stock.naver.com/api/stock/{code}/trend",
            "disclosure": f"https://m.stock.naver.com/api/stock/{code}/disclosure",
            "news": f"https://m.stock.naver.com/api/news/stock/{code}?pageSize=5&page=1",
            "finance_annual": f"https://m.stock.naver.com/api/stock/{code}/finance/annual",
            "finance_quarter": f"https://m.stock.naver.com/api/stock/{code}/finance/quarter",
        }
        return self.fetch_json(urls[item])
