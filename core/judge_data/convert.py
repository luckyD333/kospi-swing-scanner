"""수집 원본 응답 → core.engine.judge 입력 변환.

원본: 주식 판정단 앱 `actions.ts` 의 parseFinance / detectSpacPreferred / 공시·뉴스 판정.
네트워크를 쓰지 않는 순수 함수만 둔다. 응답이 없으면 값을 지어내지 않고 None 을 남긴다.
"""
from __future__ import annotations

import math
import re
import unicodedata
from datetime import datetime, timedelta
from itertools import pairwise
from typing import Any
from zoneinfo import ZoneInfo

from core.engine.judge import Bar, ExtraData, FinanceData, TrendRow, Tri

KST = ZoneInfo("Asia/Seoul")
DISCLOSURE_WINDOW = timedelta(days=180)

BAD_KEYWORDS = (
    "유상증자", "전환사채", "신주인수권", "횡령", "배임", "소송", "관리종목",
    "투자주의환기", "상장폐지", "거래정지", "중대재해", "감자결정",
)
# 악재 키워드가 있어도 악재로 보지 않는 제목 (자회사 공시, 악재 해소)
NOT_BAD_KEYWORDS = ("종속회사", "철회", "해지", "취소", "만기전취득", "만기 전 취득")
GOOD_KEYWORDS = (
    "수주", "계약 체결", "흑자전환", "사상 최대", "최대 실적", "승인", "신제품", "공급계약", "목표주가 상향",
)

# 고중요 공시 유형. 기존 악재 판정(BAD_KEYWORDS)과 독립이며, 정정·취소·철회도 내용 변경이라 제외하지 않는다.
# 제목을 정규화한 뒤 부분 문자열로 본다. 분류 이름은 화면·관측 응답에 그대로 쓴다.
HIGH_IMPORTANCE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "차입": ("단기차입금증가", "장기차입금증가", "차입결정"),
    "자본조달": ("유상증자", "무상증자", "증자결정", "전환사채", "신주인수권부사채", "교환사채"),
    "채무": ("채무보증", "담보제공", "채무인수"),
    "실적": ("잠정실적", "영업실적", "매출액또는손익구조변동", "매출액또는손익구조30%이상변경"),
    "관리·거래": ("관리종목", "투자주의환기", "거래정지", "상장폐지"),
    "중대위험": ("횡령", "배임", "감자결정", "중대재해", "소송"),
    "자기주식": ("자기주식취득결정", "자기주식처분결정", "주식소각결정"),
}


def _normalized_title(title: str) -> str:
    """공백·괄호·구분자를 지운 제목. 정정 공시끼리 합치는 식별자가 아니라 분류에만 쓴다."""
    return re.sub(r"[\s\[\](){}<>·ㆍ,./\\|_-]+", "", unicodedata.normalize("NFKC", title))


def disclosure_importance(title: Any) -> str | None:
    """고중요 공시면 분류 이름, 아니면 None. 본문 금액은 보지 않는다(P2 제외)."""
    if not isinstance(title, str):
        return None
    normalized = _normalized_title(title)
    for category, keywords in HIGH_IMPORTANCE_KEYWORDS.items():
        if any(_normalized_title(keyword) in normalized for keyword in keywords):
            return category
    return None


def num(value: Any) -> float | None:
    """쉼표·단위가 붙은 숫자 문자열을 float 로. 빈 값, "-", 숫자가 아닌 값은 None."""
    if value is None:
        return None
    text = re.sub(r"[,%배원]", "", str(value)).strip()
    try:
        parsed = float(text)
    except ValueError:
        return None
    return parsed if math.isfinite(parsed) else None


def parse_market_cap_eok(value: Any) -> float | None:
    """'1,234조 5,678억' → 억 단위."""
    text = str(value or "")
    jo = re.search(r"([\d,]+(?:\.\d+)?)\s*조", text)
    eok = re.search(r"([\d,]+(?:\.\d+)?)\s*억", text)
    if not jo and not eok:
        return None
    return (num(jo[1]) or 0.0 if jo else 0.0) * 10000 + (num(eok[1]) or 0.0 if eok else 0.0)


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _dicts(value: Any) -> list[dict[str, Any]]:
    return [x for x in value if isinstance(x, dict)] if isinstance(value, list) else []


class _FinanceTable:
    """재무 표. 컨센서스(추정치) 열을 뺀 실적 열만 오래된 순으로 다룬다."""

    def __init__(self, response: Any) -> None:
        info = _dict(_dict(response).get("financeInfo"))
        self.periods = sorted(
            str(t["key"]) for t in _dicts(info.get("trTitleList"))
            if t.get("key") and t.get("isConsensus") != "Y"
        )
        self._rows: dict[str, dict[str, Any]] = {}
        for row in _dicts(info.get("rowList")):
            self._rows.setdefault(str(row.get("title")), _dict(row.get("columns")))

    def has(self, title: str) -> bool:
        return title in self._rows

    def series(self, title: str) -> list[float | None]:
        columns = self._rows.get(title, {})
        return [num(_dict(columns.get(p)).get("value")) for p in self.periods]

    def back(self, title: str, offset: int = 0) -> float | None:
        """끝에서 offset 번째 기간의 값."""
        values = self.series(title)
        return values[-1 - offset] if len(values) > offset else None

    def growth(self, title: str, offset: int = 1) -> float | None:
        """offset 기간 전 대비 증가율(%). 기준값이 0 이하이면 의미가 없어 None."""
        now, base = self.back(title), self.back(title, offset)
        return (now / base - 1) * 100 if now is not None and base is not None and base > 0 else None

    def complete(self, title: str) -> list[float] | None:
        """3개 기간 이상이 빠짐없이 있을 때만 전체 값."""
        values = self.series(title)
        known = [v for v in values if v is not None]
        return known if len(known) >= 3 and len(known) == len(values) else None


def parse_finance(integration: Any, annual: Any, quarter: Any) -> FinanceData:
    infos = {str(i.get("code")): i.get("value") for i in _dicts(_dict(integration).get("totalInfos"))}
    year, quarters = _FinanceTable(annual), _FinanceTable(quarter)
    roe, net, eps = (year.complete(t) for t in ("ROE", "당기순이익", "EPS"))
    return FinanceData(
        per=num(infos.get("per")),
        pbr=num(infos.get("pbr")),
        eps=num(infos.get("eps")),
        roe=year.back("ROE"),
        debtRatio=year.back("부채비율"),
        quickRatio=year.back("당좌비율"),
        revenueGrowth=year.growth("매출액"),
        opGrowth=year.growth("영업이익"),
        epsGrowth=year.growth("EPS"),
        dividendYears=(
            sum(1 for v in year.series("주당배당금") if v is not None and v > 0)
            if year.has("주당배당금") else None
        ),
        latestYear=year.periods[-1] if year.periods else None,
        marketCapEok=parse_market_cap_eok(infos.get("marketValue")),
        dividendYield=num(infos.get("dividendYieldRatio")),
        opMargin=year.back("영업이익률"),
        reserveRatio=year.back("유보율"),
        quarterProfit=quarters.back("당기순이익"),
        consistentRoe=None if roe is None else all(v >= 10 for v in roe),
        consecutiveProfit=None if net is None else all(v > 0 for v in net),
        epsSteadyGrowth=None if eps is None else all(b > a for a, b in pairwise(eps)),
        quarterEpsGrowth=quarters.growth("EPS", 4),
    )


def is_spac(name: str) -> bool:
    return "스팩" in name or "기업인수목적" in name


def is_preferred(code: str, name: str) -> bool:
    if re.fullmatch(r"[0-9]{5}[57]", code):
        return True
    return bool(re.search(r"우[BC]?\Z", name)) and not code.endswith("0")


def _is_recent(value: Any, now: datetime) -> bool:
    """공시 시각이 최근 180일 안인지. 네이버 시각은 KST 이고, 해석할 수 없으면 제외한다."""
    try:
        at = datetime.fromisoformat(str(value))
    except ValueError:
        return False
    return now - (at if at.tzinfo else at.replace(tzinfo=KST)) <= DISCLOSURE_WINDOW


def _is_bad_title(title: str) -> bool:
    return any(k in title for k in BAD_KEYWORDS) and not any(k in title for k in NOT_BAD_KEYWORDS)


def _is_treasury_buy_title(title: str) -> bool:
    if "처분" in title or "철회" in title:
        return False
    return ("자기주식" in title or "자사주" in title) and any(k in title for k in ("취득", "소각", "매입"))


def parse_disclosures(response: Any, now: datetime) -> tuple[list[str] | None, Tri]:
    """(악재 공시 제목, 자사주 매입·소각 공시 여부). 조회 실패면 둘 다 None."""
    if not isinstance(response, list):
        return None, None
    titles = [str(d.get("title")) for d in _dicts(response[:20]) if _is_recent(d.get("datetime"), now)]
    return [t for t in titles if _is_bad_title(t)], any(_is_treasury_buy_title(t) for t in titles)


def parse_good_news(response: Any) -> Tri:
    """최근 뉴스 5건에 호재 키워드가 있는지. 뉴스가 없으면 확인 불가."""
    first = _dict(response[0]) if isinstance(response, list) and response else {}
    titles = [str(n.get("title")) for n in _dicts(first.get("items"))[:5]]
    return any(k in t for t in titles for k in GOOD_KEYWORDS) if titles else None


def parse_trend(response: Any) -> list[TrendRow]:
    return [
        TrendRow(
            date=str(t.get("bizdate")),
            foreign=num(t.get("foreignerPureBuyQuant")),
            organ=num(t.get("organPureBuyQuant")),
            individual=num(t.get("individualPureBuyQuant")),
            foreignRatio=num(t.get("foreignerHoldRatio")),
        )
        for t in _dicts(response)
    ]


def parse_bars(response: Any) -> list[Bar] | None:
    """차트 API 응답 → 과거순 일봉. 가격이 비었거나 0 이하인 봉은 뺀다. 남는 봉이 없으면 None."""
    bars = [
        Bar(
            date=str(r.get("localDate")),
            o=num(r.get("openPrice")) or 0.0,
            h=num(r.get("highPrice")) or 0.0,
            l=num(r.get("lowPrice")) or 0.0,
            c=num(r.get("closePrice")) or 0.0,
            v=num(r.get("accumulatedTradingVolume")) or 0.0,
        )
        for r in _dicts(response)
    ]
    valid = [b for b in bars if min(b.o, b.h, b.l, b.c) > 0]
    return sorted(valid, key=lambda b: b.date) or None


def _js_number(row: dict[str, Any], key: str) -> float:
    """JS `Number(row.key)`. 없는 값과 숫자가 아닌 값은 NaN, null 과 빈 문자열은 0."""
    value = row.get(key, math.nan)
    if value is None or (isinstance(value, str) and not value.strip()):
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError, OverflowError):
        return math.nan


def parse_index_bars(response: Any) -> list[Bar] | None:
    """지수 차트 응답 → 일봉. 원본 fetchIndexBarsRaw 처럼 종목 일봉과 달리 봉을 거르거나 정렬하지 않는다."""
    bars = []
    for r in _dicts(response):
        volume = _js_number(r, "accumulatedTradingVolume")
        bars.append(Bar(
            date=str(r.get("localDate")),
            o=_js_number(r, "openPrice"),
            h=_js_number(r, "highPrice"),
            l=_js_number(r, "lowPrice"),
            c=_js_number(r, "closePrice"),
            v=0.0 if math.isnan(volume) else volume,
        ))
    return bars or None


def build_extra(
    code: str, name: str, raw: dict[str, Any], index_bars: list[Bar] | None, now: datetime,
) -> ExtraData:
    """수집 항목별 원본 응답(실패는 None)을 엔진 입력으로 묶는다. 시드·보유 수량은 배치에 없다."""
    bad, treasury = parse_disclosures(raw.get("disclosure"), now)
    spac, preferred = is_spac(name), is_preferred(code, name)
    finance = parse_finance(raw.get("integration"), raw.get("finance_annual"), raw.get("finance_quarter"))
    finance.treasuryDisclosure = treasury
    # 관리·환기 지정 여부는 공개 API 로 확인할 수 없어, 위험이 보이면 False 이고 안 보여도 True 는 아니다
    finance.riskFree = False if bad or spac or preferred else None
    return ExtraData(
        trend=parse_trend(raw.get("trend")),
        finance=finance,
        badDisclosure=bad,
        goodNews=parse_good_news(raw.get("news")),
        indexBars=index_bars,
        isSpac=spac,
        isPreferred=preferred,
    )
