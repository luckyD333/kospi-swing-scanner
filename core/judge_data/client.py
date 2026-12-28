"""네이버 JSON API 호출. 실패는 예외 대신 None 으로 돌려주어 호출부가 확인 불가로 처리한다."""
from __future__ import annotations

import logging
import time
from typing import Any

import requests

logger = logging.getLogger(__name__)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36",
    "Referer": "https://m.stock.naver.com/",
}
MAX_CONCURRENCY = 12  # 원본 acquireSlot 과 같은 동시 요청 상한
REQUEST_TIMEOUT_SEC = 8.0
RETRY_DELAY_SEC = 0.5


class NaverJudgeClient:
    """max_seconds 가 지나면 더 요청하지 않는다. 네이버 장애가 cron lock 을 오래 잡는 것을 막는다."""

    def __init__(self, max_seconds: float = 600.0) -> None:
        self._deadline = time.monotonic() + max_seconds

    def fetch_json(self, url: str) -> Any | None:
        """연결 오류·429·5xx 만 한 번 재시도한다."""
        for attempt in range(2):
            if attempt:
                time.sleep(RETRY_DELAY_SEC)
            if time.monotonic() >= self._deadline:
                logger.warning("전체 수집 제한 시간 초과로 요청 생략: %s", url)
                return None
            try:
                # Session 금지: 첫 응답의 쿠키와 연결을 다시 쓰면 종목별 API 가 응답 없이 멈춘다 (2026-12-29 실측)
                response = requests.get(url, headers=HEADERS, timeout=REQUEST_TIMEOUT_SEC)
                if response.status_code == 429 or response.status_code >= 500:
                    continue
                return response.json() if response.ok else None
            except ValueError:  # JSON 파싱 실패 (requests.JSONDecodeError 포함)
                return None
            except requests.RequestException as exc:
                logger.debug("요청 실패 (%s): %s", url, exc)
        return None
