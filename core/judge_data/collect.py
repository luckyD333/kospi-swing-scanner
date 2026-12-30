"""종목별 판정 입력 수집: 원본 응답 캐시, 일봉 출처 선택, 장중 미확정 봉 처리."""
from __future__ import annotations

import json
import logging
import math
import os
from dataclasses import asdict, dataclass
from datetime import datetime, time, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any

import pandas as pd

from core.judge import Bar, ExtraData

from .client import NaverJudgeClient
from .convert import KST, build_extra, num, parse_bars, parse_index_bars

logger = logging.getLogger(__name__)

_STOCK_URL = "https://m.stock.naver.com/api/stock/{code}"
_CHART_URL = "https://api.stock.naver.com/chart/domestic/{kind}/{code}/day?startDateTime={start}0000&endDateTime={end}2359"
BASIC_URL = _STOCK_URL + "/basic"

# 장중에 바뀌는 항목은 짧게, 실적은 매일 도는 cron 이 다음 날 새로 받도록 24시간보다 짧게 둔다.
_MARKET_TTL = timedelta(minutes=30)
_FINANCE_TTL = timedelta(hours=20)
CACHED_ITEMS: dict[str, tuple[str, timedelta]] = {
    "integration": (_STOCK_URL + "/integration", _MARKET_TTL),
    "trend": (_STOCK_URL + "/trend", _MARKET_TTL),
    "disclosure": (_STOCK_URL + "/disclosure", _MARKET_TTL),
    "news": ("https://m.stock.naver.com/api/news/stock/{code}?pageSize=5&page=1", _MARKET_TTL),
    "finance_annual": (_STOCK_URL + "/finance/annual", _FINANCE_TTL),
    "finance_quarter": (_STOCK_URL + "/finance/quarter", _FINANCE_TTL),
}
_LIST_ITEMS = {"trend", "disclosure", "news"}

STOCK_CHART_DAYS = 365 * 3
INDEX_CHART_DAYS = 400
INDEX_CACHE = "index_bars"  # judge_cache/index_bars.json: {시장: {fetched_at, bars}}
SAVED_INDEX_BARS = 10  # LLM 상태는 5봉을 쓴다. 지난 시각의 상태를 만들 때 뒤의 봉을 빼도 남도록 더 둔다
MARKET_CLOSE = time(15, 30)
# 엔진이 직접 보는 최대 구간은 270봉(P17)이다. RSI·MACD 처럼 시작점의 영향을 받는 지표가
# 3년치를 받았을 때와 같은 값으로 수렴하도록 여유를 둔다.
MIN_CACHED_BARS = 400
_OHLCV = ("open", "high", "low", "close", "volume")


class CollectError(Exception):
    """이 종목은 판정할 수 없다. 메시지는 출력의 실패 사유로 쓴다."""


@dataclass(frozen=True, slots=True)
class StockInput:
    """missing 은 조회에 실패해 확인 불가로 남긴 항목.

    price_after_last_bar 는 current_price 가 bars 의 마지막 봉보다 뒤 거래일의 가격이라는 뜻이다.
    """

    name: str
    market: str
    current_price: float | None
    bars: list[Bar]
    bars_source: str
    intraday_excluded: bool
    price_after_last_bar: bool
    extra: ExtraData
    missing: list[str]


class RawCache:
    """종목별 원본 응답 캐시 `<root>/<code>.json`. 성공한 응답만 담고, 만료된 값은 쓰지 않는다."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def load(self, code: str) -> dict[str, Any]:
        try:
            stored = json.loads((self.root / f"{code}.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            logger.warning("판정 캐시 손상, 다시 수집 (%s): %s", code, exc)
            return {}
        return stored if isinstance(stored, dict) else {}

    def save(self, code: str, items: dict[str, Any]) -> None:
        write_json_atomic(self.root / f"{code}.json", items)


def write_json_atomic(path: Path, payload: Any) -> None:
    """임시 파일에 쓴 뒤 교체한다. NaN 은 표준 JSON 이 아니므로 거부한다."""
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    # mkstemp 는 0600 이라 다른 계정으로 도는 signal-api 가 읽지 못한다
    temporary = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    try:
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _is_fresh(entry: Any, ttl: timedelta, now: datetime) -> bool:
    try:
        return timedelta(0) <= now - datetime.fromisoformat(entry["fetched_at"]) < ttl and "data" in entry
    except (KeyError, TypeError, ValueError):
        return False


def fetch_raw_items(client: NaverJudgeClient, cache: RawCache, code: str, now: datetime) -> dict[str, Any]:
    """항목별 원본 응답. 조회에 실패한 항목은 오래된 캐시로 대신하지 않고 None 으로 둔다."""
    stored, raw, changed = cache.load(code), {}, False
    for item, (url, ttl) in CACHED_ITEMS.items():
        entry = stored.get(item)
        if _is_fresh(entry, ttl, now):
            raw[item] = entry["data"]
            continue
        data = client.fetch_json(url.format(code=code))
        if not isinstance(data, list if item in _LIST_ITEMS else dict):
            data = None
        raw[item] = data
        if data is not None:
            stored[item] = {"fetched_at": now.isoformat(), "data": data}
            changed = True
    if changed:
        try:
            cache.save(code, stored)
        except (OSError, ValueError) as exc:
            logger.warning("판정 캐시 저장 실패 (%s): %s", code, exc)
    return raw


def _fetch_chart(client: NaverJudgeClient, kind: str, code: str, days: int, now: datetime) -> Any | None:
    start = now - timedelta(days=days)
    return client.fetch_json(
        _CHART_URL.format(kind=kind, code=code, start=f"{start:%Y%m%d}", end=f"{now:%Y%m%d}")
    )


def fetch_index_bars(client: NaverJudgeClient, market: str, now: datetime) -> list[Bar] | None:
    return parse_index_bars(_fetch_chart(client, "index", market, INDEX_CHART_DAYS, now))


def save_index_bars(cache: RawCache, index_bars: dict[str, list[Bar] | None], now: datetime) -> None:
    """시장별 최근 지수 일봉을 진행 중인 당일 봉까지 남긴다. 받지 못한 시장은 이전 값과 시각을 유지한다."""
    stored = cache.load(INDEX_CACHE)
    for market, bars in index_bars.items():
        valid = [
            bar for bar in bars or []
            if min(bar.o, bar.h, bar.l, bar.c) > 0 and all(map(math.isfinite, (bar.o, bar.h, bar.l, bar.c, bar.v)))
        ]
        if valid:
            recent = sorted(valid, key=lambda bar: bar.date)[-SAVED_INDEX_BARS:]
            stored[market] = {"fetched_at": now.isoformat(), "bars": [asdict(bar) for bar in recent]}
    if stored:
        cache.save(INDEX_CACHE, stored)


def drop_unconfirmed(bars: list[Bar], market_status: Any, now: datetime) -> tuple[list[Bar], bool]:
    """장중이면 당일 봉을 뺀다. (확정 봉, 뺐는지)"""
    today_bar = bool(bars) and bars[-1].date == f"{now:%Y%m%d}"
    if today_bar and (market_status == "OPEN" or now.time() < MARKET_CLOSE):
        return bars[:-1], True
    return bars, False


def _is_price_after(bar: Bar, quoted: float | None, market_status: Any, now: datetime) -> bool:
    """현재가가 bar 보다 뒤 거래일의 가격인지. 차트에 오늘 봉이 아직 없는 경우를 가린다.

    휴장일과 장 시작 전에도 마지막 봉은 오늘보다 앞서지만, 이때 현재가는 그 봉의 종가 그대로다.
    """
    if quoted is None or bar.date >= f"{now:%Y%m%d}":
        return False
    return market_status == "OPEN" or quoted != bar.c


def load_cached_bars(
    cache_root: Path, code: str, confirmed_index: list[Bar], confirmed_close: float | None,
) -> list[Bar] | None:
    """Job A 의 일봉 캐시. 아래 중 하나라도 어긋나면 None 을 돌려주어 차트 API 로 받게 한다.

    OhlcvDiskCache 는 읽지 못한 파일을 옮기고 폴더도 만들므로 쓰지 않는다. 여기서는 읽기만 한다.

    - 파일을 읽을 수 있고 날짜 index 와 OHLCV 컬럼이 모두 있다
    - 지수의 마지막 확정 거래일까지 있고 봉이 충분하다
    - 마지막 봉이 장 마감 뒤에 저장됐고, 종가를 알 때는 그 값과 같다 (14:00 잡이 남긴 장중 봉 방지)
    - 가격제한폭(±30%)을 넘는 전일 대비 변화가 없다 (증분 캐시에는 분할·증자 전 가격이 남는다)
    """
    if not confirmed_index:
        return None
    last_date = confirmed_index[-1].date
    path = cache_root / "1D" / f"{code}.parquet"
    try:
        saved_at = path.stat().st_mtime
        frame = pd.read_parquet(path)
    except FileNotFoundError:
        return None
    except Exception:  # 손상 형태에 따라 pyarrow 예외 종류가 다르다
        logger.warning("일봉 캐시 읽기 실패, 차트 API 로 대신함 (%s)", code, exc_info=True)
        return None
    if not isinstance(frame.index, pd.DatetimeIndex) or not set(_OHLCV) <= set(frame.columns):
        logger.warning("일봉 캐시 형식 오류, 차트 API 로 대신함 (%s): %s", code, list(frame.columns))
        return None
    columns = zip(*(frame[c].tolist() for c in _OHLCV), strict=True)
    bars = [
        Bar(f"{day:%Y%m%d}", o, h, l, c, v)
        for day, (o, h, l, c, v) in zip(frame.index, columns, strict=True)  # noqa: E741
        if min(o, h, l, c) > 0 and f"{day:%Y%m%d}" <= last_date
    ]
    if len(bars) < MIN_CACHED_BARS or bars[-1].date != last_date:
        return None
    closed_at = datetime.combine(datetime.strptime(last_date, "%Y%m%d"), MARKET_CLOSE, KST)
    if saved_at < closed_at.timestamp():
        return None
    if confirmed_close is not None and bars[-1].c != confirmed_close:
        return None
    if any(not 0.69 <= b.c / a.c <= 1.31 for a, b in pairwise(bars)):
        return None
    return bars


def collect_stock(
    client: NaverJudgeClient,
    cache: RawCache,
    cache_root: Path,
    index_bars: dict[str, list[Bar] | None],
    code: str,
    now: datetime,
) -> StockInput:
    """기본 정보나 일봉이 없으면 CollectError. 나머지 항목은 실패해도 확인 불가로 진행한다."""
    basic = client.fetch_json(BASIC_URL.format(code=code))
    if not isinstance(basic, dict) or not basic:
        raise CollectError("기본 정보 조회 실패")
    status, quoted = basic.get("marketStatus"), num(basic.get("closePrice"))
    price = quoted
    name = str(basic.get("stockName") or "")
    market = "KOSDAQ" if basic.get("stockExchangeName") == "KOSDAQ" else "KOSPI"
    index = index_bars.get(market)

    confirmed_index, intraday = drop_unconfirmed(index or [], status, now)
    bars = load_cached_bars(cache_root, code, confirmed_index, None if intraday else quoted)
    source = "cache"
    if bars is None:
        chart = parse_bars(_fetch_chart(client, "item", code, STOCK_CHART_DAYS, now))
        if chart is None:
            raise CollectError("일봉 조회 실패")
        bars, intraday = drop_unconfirmed(chart, status, now)
        source = "chart"
        price = chart[-1].c if price is None else price
    if not bars:
        raise CollectError("확정된 일봉 없음")

    raw = fetch_raw_items(client, cache, code, now)
    missing = [item for item, data in raw.items() if data is None]
    if index is None:
        missing.append("index_bars")
    return StockInput(
        name=name,
        market=market,
        current_price=price,
        bars=bars,
        bars_source=source,
        intraday_excluded=intraday,
        price_after_last_bar=intraday or _is_price_after(bars[-1], quoted, status, now),
        extra=build_extra(code, name, raw, index, now),
        missing=missing,
    )
