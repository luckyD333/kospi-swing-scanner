"""다른 사이트 공포탐욕지수 페이지 수집.

DATA_SOURCE 일괄 설정의 대상이 아닌 고정 공급처다. 점수·구간·기준일
해석과 저장은 core.fear_greed_peers 가 맡고, 여기서는 페이지 본문만 받는다.
"""
from __future__ import annotations

import logging

import requests
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 10


def page_text(html: str) -> str:
    """태그를 뺀 본문을 공백 하나로 이어 붙인다."""
    soup = BeautifulSoup(html, "lxml")
    for tag in soup(["script", "style", "svg"]):
        tag.decompose()
    return " ".join(soup.get_text(" ").split())


def fetch_text(url: str) -> str | None:
    """페이지 본문 텍스트. 실패 시 None."""
    try:
        response = requests.get(url, timeout=TIMEOUT_SECONDS)
        response.raise_for_status()
        # 일부 사이트는 charset 헤더가 없어 requests 가 ISO-8859-1 로 읽는다.
        return page_text(response.content.decode("utf-8", errors="replace"))
    except Exception as e:
        logger.warning(f"다른 F&G 지수 페이지 수집 실패: {url} ({e})")
        return None
