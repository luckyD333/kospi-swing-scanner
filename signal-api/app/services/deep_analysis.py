"""종목 상세의 독립 조회. 원문은 허용한 발행처의 숫자 식별자로만 요청한다."""
from __future__ import annotations

import os
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from functools import partial
from pathlib import Path

import requests
from bs4 import BeautifulSoup

from core.collector import create_judge_collector
from core.judge_data.collect import RawCache
from core.judge_data.convert import (
    BAD_KEYWORDS,
    GOOD_KEYWORDS,
    NOT_BAD_KEYWORDS,
    disclosure_importance,
    num,
    parse_trend,
)
from core.llm_state import daily_snapshot
from core.llm_state import published_at as _published_at

from ..models.muse import KST
from ..public_text import forbidden

_documents = ThreadPoolExecutor(max_workers=6)
_DART = "https://dart.fss.or.kr/report/viewer.do"
_CLAUSE = re.compile(r"금액|기간|계약|비율|해지|조건|기한|발행|희석|변경|정정|위험|손실|소송|제\s*\d+\s*조")


def _html(url: str) -> str:
    with requests.get(url, timeout=(2, 4), allow_redirects=False, stream=True) as response:
        if response.status_code != 200:
            return ""
        raw = response.raw.read(2_000_000, decode_content=True)
        return raw.decode("cp949" if "finance.naver.com/item/" in url else "utf-8", errors="replace")


def _original(url: str, news: bool) -> str:
    html = _html(url)
    if "finance.naver.com/item/" in url:
        article = BeautifulSoup(html, "html.parser").select_one("#news_read, #newsct_article, .scr01, .view_cnt")
        return article.get_text(" ", strip=True) if article else ""
    if not news:
        match = re.search(r"""viewDoc\(\s*['"](\d+)['"]\s*,\s*['"](\d+)['"]\s*,\s*['"](\d+)['"]\s*,\s*['"](\d+)['"]\s*,\s*['"](\d+)['"]\s*,\s*['"]([\w.-]+)['"]""", html)
        if not match:
            return ""
        keys = ("rcpNo", "dcmNo", "eleId", "offset", "length", "dtd")
        html = _html(_DART + "?" + "&".join(f"{k}={v}" for k, v in zip(keys, match.groups())))
    soup = BeautifulSoup(html, "html.parser")
    if news:
        article = soup.select_one("#dic_area, #newsct_article, article")
        return article.get_text(" ", strip=True) if article else ""
    return "\n".join(tag.get_text(" ", strip=True) for tag in soup.select("tr, p:not(td p)"))


def _document(row: dict, news: bool, code: str, live: bool) -> dict:
    url = None
    if news:
        office, article = str(row.get("officeId")), str(row.get("articleId"))
        if re.fullmatch(r"\d{3}", office) and re.fullmatch(r"\d{1,15}", article):
            url = f"https://n.news.naver.com/mnews/article/{office}/{article}"
    else:
        receipt = next((str(row[k]) for k in ("rcpNo", "rceptNo", "disclosureId", "id", "itemId")
                        if re.fullmatch(r"\d{14}", str(row.get(k)))), None)
        if receipt:
            url = f"https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt}"
        elif re.fullmatch(r"\d{1,12}", str(row.get("disclosureId"))):
            url = f"https://finance.naver.com/item/news_notice_read.naver?no={row['disclosureId']}&code={code}"
    text = ""
    if live and url:
        try:
            text = _original(url, news)
        except (OSError, requests.RequestException):
            pass
    original = bool(text)
    if not text:
        text = BeautifulSoup(str(row.get("body") or ""), "html.parser").get_text(" ", strip=True)
    lines = [s.strip() for s in re.split(r"\n+|(?<=다\.)\s+", text) if s.strip() and not forbidden(s)]
    clauses = [s for s in lines if _CLAUSE.search(s)]
    document = {"title": str(row["title"])[:200], "date": str(row.get("datetime") or ""),
                "source": str(row.get("officeName") or row.get("author") or ""),
                "url": url, "original": original, "clauses": [s[:240] for s in (clauses or lines)[:4]]}
    if not news:
        document["importance"] = disclosure_importance(row.get("title"))
        # 금액 파싱은 P2 제외. 슬롯만 두고 미제공으로 표시한다.
        document["amount"] = None
    else:
        document["sentiment"] = news_sentiment(row.get("title"))
    return document


def news_sentiment(title: object) -> str | None:
    """기존 긍정·부정 키워드 기준. 둘 다 걸리거나 없으면 단정하지 않는다."""
    if not isinstance(title, str):
        return None
    good = any(keyword in title for keyword in GOOD_KEYWORDS)
    bad = any(keyword in title for keyword in BAD_KEYWORDS) \
        and not any(keyword in title for keyword in NOT_BAD_KEYWORDS)
    if good == bad:
        return None
    return "긍정" if good else "부정"


def _rows(raw: list) -> list[dict]:
    return [r for group in raw if isinstance(group, dict)
            for r in (group.get("items") or [group]) if isinstance(r, dict) and r.get("title")
            and not forbidden(r["title"])]


def _items(raw: list, section: str, code: str, live: bool) -> list:
    rows = _rows(raw)
    # 관측은 전체 문서로 하고, 표시는 우선순위·발행 시각 순으로 정렬한 뒤 5건만 준다.
    # 정렬 전에 자르면 뒤쪽 중요 문서가 사라진다.
    if section == "disclosure":
        rows.sort(key=lambda r: (
            disclosure_importance(r.get("title")) is not None,
            _published_at(r.get("datetime")) or datetime.min.replace(tzinfo=KST),
        ), reverse=True)
    elif section == "news":
        rows.sort(key=lambda r: (
            news_sentiment(r.get("title")) is not None,
            _published_at(r.get("datetime")) or datetime.min.replace(tzinfo=KST),
        ), reverse=True)
    rows = rows[:5]
    read = partial(_document, news=section == "news", code=code, live=live)
    return list(_documents.map(read, rows)) if live else [read(r) for r in rows]


def disclosure_documents(raw: list, now: datetime) -> tuple[list[dict], str]:
    """실시간 공시 원본의 (날짜 확인된 문서, 관측 상태). 표시 제한 전에 전체를 본다."""
    documents, undated = [], 0
    for row in raw:
        if not isinstance(row, dict) or not row.get("title"):
            undated += 1
            continue
        at = _published_at(row.get("datetime"))
        if at is None:
            undated += 1
        elif at <= now:
            documents.append({"title": str(row["title"]), "published_at": at.isoformat(timespec="seconds")})
    if undated:
        return documents, "partial"
    return documents, "ok" if documents else "empty"


def _flow(raw: list) -> list:
    rows = sorted(parse_trend(raw), key=lambda r: r.date, reverse=True)
    return [{"date": r.date, "foreign": r.foreign, "institution": r.organ, "individual": r.individual}
            for r in rows[:5] if re.fullmatch(r"\d{8}", r.date)]


def snapshot(code: str, root: Path) -> dict:
    stored = RawCache(root / "judge_cache").load(code)
    result = {}
    for key in ("trend", "disclosure", "news"):
        item = stored.get(key)
        if not isinstance(item, dict) or not isinstance(item.get("data"), list) or not item.get("fetched_at"):
            continue
        raw = item["data"]
        data = _flow(raw) if key == "trend" else _items(raw, key, code, False)
        result["flow" if key == "trend" else key] = {"fetched_at": item["fetched_at"], "data": data}
    cache = Path(os.getenv("SIGNAL_API_CACHE_ROOT") or root.parent / ".cache")
    candles = daily_snapshot(cache, code, datetime.now(KST))
    if candles:
        # 거래량 결측(None) 봉도 종가선에 쓴다. 실제 0과 구분해 그대로 준다.
        bars = [{"date": b["date"].replace("-", ""), "close": b["close"], "volume": b["volume"]}
                for b in candles["bars"] if b["close"]]
        if bars:
            result["chart"] = {"fetched_at": candles["collected_at"], "data": bars}
    return result


def chart_bars(raw: object) -> list[dict]:
    """차트 전용 실측 변환. 규칙 엔진용 parse_bars(결측 거래량을 0으로)와 의미가 다르다.

    종가가 유효한 봉만 남기고(OHLC 결측 허용), 거래량 결측은 None, 실제 0은 0으로 준다.
    """
    by_date: dict[str, dict] = {}
    for row in raw if isinstance(raw, list) else []:
        if not isinstance(row, dict):
            continue
        date = str(row.get("localDate") or "")
        close = num(row.get("closePrice"))
        if not re.fullmatch(r"\d{8}", date) or close is None or close <= 0:
            continue
        volume = num(row.get("accumulatedTradingVolume"))
        by_date[date] = {
            "date": date,
            "close": int(close) if float(close).is_integer() else close,
            "volume": (int(volume) if float(volume).is_integer() else volume)
            if volume is not None and volume >= 0 else None,
        }
    return [by_date[date] for date in sorted(by_date)]


def collect(code: str, section: str) -> dict | None:
    client = create_judge_collector(max_seconds=6)
    now = datetime.now(KST)
    if section == "quote":
        raw = client.fetch_basic(code) or {}
        price = num(raw.get("closePrice"))
        if not price or price < 0:
            return None
        data = {"price": price, "change": num(raw.get("fluctuationsRatio")),
                "volume": num(raw.get("accumulatedTradingVolume")), "time": raw.get("localTradedAt")}
    elif section == "chart":
        # 60일 화면 + MA60 선행 59봉. 확보 가능한 실측 봉만 최대 119개 준다.
        bars = chart_bars(client.fetch_chart(
            "item", code, f"{now - timedelta(days=210):%Y%m%d}", f"{now:%Y%m%d}"))
        if not bars:
            return None
        data = bars[-119:]
    elif section == "flow":
        data = _flow(client.fetch_item("trend", code) or [])
        if not data:
            return None
    else:
        raw = client.fetch_item(section, code)
        if not isinstance(raw, list):
            return None
        data = _items(raw, section, code, True)
    return {"fetched_at": now.isoformat(timespec="seconds"), "data": data}


def collect_disclosure(code: str) -> dict | None:
    """실시간 공시. 표시 문서와 함께 보류 관측에 쓸 전체 문서·관측 상태를 돌려준다."""
    client = create_judge_collector(max_seconds=6)
    now = datetime.now(KST)
    raw = client.fetch_item("disclosure", code)
    if not isinstance(raw, list):
        return None
    documents, status = disclosure_documents(raw, now)
    return {
        "fetched_at": now.isoformat(timespec="seconds"),
        "data": _items(raw, "disclosure", code, True),
        "_documents": documents,
        "_status": status,
    }
