"""종목 상세의 독립 조회. 원문은 허용한 발행처의 숫자 식별자로만 요청한다."""
from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import requests
from bs4 import BeautifulSoup

from core.collector import create_judge_collector
from core.judge_data.convert import num, parse_bars, parse_trend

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
        return raw.decode("utf-8", errors="replace")


def _original(url: str, news: bool) -> str:
    html = _html(url)
    if not news:
        match = re.search(r"""viewDoc\(\s*['"](\d+)['"]\s*,\s*['"](\d+)['"]\s*,\s*['"](\d+)['"]\s*,\s*['"](\d+)['"]\s*,\s*['"](\d+)['"]\s*,\s*['"]([\w.-]+)['"]""", html)
        if match:
            keys = ("rcpNo", "dcmNo", "eleId", "offset", "length", "dtd")
            html = _html(_DART + "?" + "&".join(f"{k}={v}" for k, v in zip(keys, match.groups())))
    soup = BeautifulSoup(html, "html.parser")
    if news:
        article = soup.select_one("#dic_area, #newsct_article, article")
        return article.get_text(" ", strip=True) if article else ""
    return "\n".join(tag.get_text(" ", strip=True) for tag in soup.select("tr, p:not(td p)"))


def _document(row: dict, news: bool) -> dict:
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
    text = ""
    if url:
        try:
            text = _original(url, news)
        except (OSError, requests.RequestException):
            pass
    original = bool(text)
    if not text:
        text = BeautifulSoup(str(row.get("body") or ""), "html.parser").get_text(" ", strip=True)
    lines = [s.strip() for s in re.split(r"\n+|(?<=다\.)\s+", text) if s.strip() and not forbidden(s)]
    clauses = [s for s in lines if _CLAUSE.search(s)]
    return {"title": str(row["title"])[:200], "date": str(row.get("datetime") or ""),
            "source": str(row.get("officeName") or row.get("author") or ""),
            "url": url, "original": original, "clauses": [s[:240] for s in (clauses or lines)[:4]]}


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
        bars = parse_bars(client.fetch_chart("item", code, f"{now - timedelta(days=120):%Y%m%d}", f"{now:%Y%m%d}"))
        if not bars:
            return None
        data = [{"date": b.date, "close": b.c, "volume": b.v} for b in bars[-60:]]
    elif section == "flow":
        rows = sorted(parse_trend(client.fetch_item("trend", code)), key=lambda r: r.date, reverse=True)
        data = [{"date": r.date, "foreign": r.foreign, "institution": r.organ, "individual": r.individual}
                for r in rows[:5]]
        if not data:
            return None
    else:
        raw = client.fetch_item(section, code)
        if not isinstance(raw, list):
            return None
        rows = [r for group in raw if isinstance(group, dict)
                for r in (group.get("items") or [group]) if isinstance(r, dict) and r.get("title")
                and not forbidden(r["title"])]
        data = list(_documents.map(_document, rows[:5], [section == "news"] * 5))
    return {"fetched_at": now.isoformat(timespec="seconds"), "data": data}
