"""다른 사이트가 공개한 공포탐욕지수 수집. 화면 비교용이며 우리 F&G 계산에는 쓰지 않는다.

각 사이트의 공개 페이지 본문에서 점수, 구간, 기준일만 읽는다. 문구가 바뀌어 읽지 못하면
그 지수만 직전 값을 유지한다(기준일이 함께 표시되므로 오래된 값인지 알 수 있다).
"""
from __future__ import annotations

import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path

from core.collector.peers import fetch_text, page_text
from core.store import Store, StoreMalformedError, StoreNotFoundError

__all__ = ["PEERS_FILENAME", "SOURCES", "PeerSource", "page_text", "parse_peer", "refresh_peers"]

logger = logging.getLogger(__name__)

PEERS_FILENAME = "fear_greed_peers.json"
# fgscore 가 원본을 1시간마다 확인하므로 그보다 자주 받아도 값이 달라지지 않는다.
_REFRESH_INTERVAL = timedelta(minutes=55)

_LABEL = r"(?P<label>극단적 공포|극단적 탐욕|공포|중립|탐욕)"
_SCORE = r"(?P<score>\d{1,3}(?:\.\d+)?)"
_DATE = r"(?P<y>\d{4})\D{1,3}(?P<m>\d{1,2})\D{1,3}(?P<d>\d{1,2})"


@dataclass(frozen=True)
class PeerSource:
    key: str
    name: str
    url: str
    pattern: str
    link: str | None = None  # 값을 읽는 페이지와 화면에서 연결할 원본이 다를 때


_FGSCORE_URL = "https://fgscore.com/ko"
SOURCES = (
    PeerSource(
        "radar", "퀀트 마켓 레이더", "https://kstockradar.co.kr/m/fear-greed/",
        rf"코스피 공포탐욕지수 \(사이트 자체 산출\) {_SCORE}점 · {_LABEL} \({_DATE} 기준",
    ),
    PeerSource(
        "fgscore", "fgscore", _FGSCORE_URL,
        rf"코스피 자체 산출 기준 {_DATE}\. · KST.{{0,120}}? 현재 {_SCORE} — {_LABEL}",
    ),
    PeerSource(
        "kospulse", "코스펄스",
        "https://kospulse.com/%EC%8B%9C%EC%9E%A5/%EA%B3%B5%ED%8F%AC-%ED%83%90%EC%9A%95-%EC%A7%80%EC%88%98/",
        rf"데이터 기준일 {_DATE}일.{{0,120}}? 코스피 공포 탐욕 지수 {_SCORE} · {_LABEL}",
    ),
    PeerSource(
        "10bagger", "10Bagger", "https://10bagger.net/kospi-fear-and-greed",
        rf"코스피 공포탐욕지수는 {_DATE} 장마감 기준 {_SCORE}점으로 '{_LABEL}'",
    ),
    PeerSource(
        "fincheck", "버티까 (국내 통합)", "https://www.fincheck.co.kr/sentiment",
        rf"{_DATE} 종가 기준.{{0,60}}? 국내 통합 {_SCORE} {_LABEL}",
    ),
    PeerSource(
        "cnn", "CNN (미국)", _FGSCORE_URL,
        rf"미국 증시 · CNN 제공사 지수 기준 {_DATE}\. · KST.{{0,120}}? 현재 {_SCORE} — {_LABEL}",
        link="https://www.cnn.com/markets/fear-and-greed",
    ),
)


def parse_peer(source: PeerSource, text: str) -> dict | None:
    """본문에서 점수, 구간, 기준일을 읽는다. 찾지 못하거나 범위를 벗어나면 None."""
    match = re.search(source.pattern, text)
    if match is None:
        return None
    score = float(match["score"])
    try:
        asof = date(int(match["y"]), int(match["m"]), int(match["d"]))
    except ValueError:
        return None
    if score > 100:
        return None
    return {
        "key": source.key, "name": source.name, "url": source.link or source.url,
        "score": score, "label": match["label"], "asof": asof.isoformat(),
    }


def _fetch_text(url: str) -> str | None:
    """페이지 본문 수집은 collector.peers 가 맡는다."""
    return fetch_text(url)


def refresh_peers(data_dir: Path, now: datetime) -> bool:
    """직전 확인 후 55분이 지났으면 다시 받아 저장한다. 저장했으면 True."""
    store = Store(data_dir)
    try:
        previous = store.read("fear_greed_peers")
        old = {item["key"]: item for item in previous["items"]}
        if timedelta(0) <= now - datetime.fromisoformat(previous["checked_at"]) < _REFRESH_INTERVAL:
            return False
    except (StoreNotFoundError, StoreMalformedError, OSError, ValueError, KeyError, TypeError):
        old = {}

    urls = list(dict.fromkeys(source.url for source in SOURCES))
    with ThreadPoolExecutor(max_workers=len(urls)) as executor:
        texts = dict(zip(urls, executor.map(_fetch_text, urls)))

    items = []
    for source in SOURCES:
        text = texts[source.url]
        item = parse_peer(source, text) if text is not None else None
        if text is not None and item is None:
            logger.warning(f"다른 F&G 지수 값을 찾지 못함: {source.name} (페이지 문구 변경 확인 필요)")
        item = item or old.get(source.key)
        if item:
            items.append(item)

    # 모두 실패해도 확인 시각을 남겨 2분마다 재요청하지 않는다.
    store.write("fear_greed_peers", {"checked_at": now.isoformat(), "items": items}, indent=2)
    return True
