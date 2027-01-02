"""종목별 판정 입력 수집: 원본 응답 캐시, 일봉 출처 선택, 장중 미확정 봉 처리."""
from __future__ import annotations

import logging
import math
from dataclasses import asdict, dataclass
from datetime import datetime, time, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Any

import pandas as pd

from core.collector import RAW_ITEM_KINDS, JudgeDataClient
from core.store.files import file_mtime, read_json_file, read_parquet_file
from core.store.files import write_json_atomic as _store_write_json_atomic
from core.engine.judge import Bar, ExtraData

from .convert import KST, build_extra, num, parse_bars, parse_index_bars

logger = logging.getLogger(__name__)

# 장중에 바뀌는 항목은 짧게, 실적은 매일 도는 cron 이 다음 날 새로 받도록 24시간보다 짧게 둔다.
# 항목별 데이터 종류(공급처 선택)는 collector 의 RAW_ITEM_KINDS 가 정한다.
_MARKET_TTL = timedelta(minutes=30)
_FINANCE_TTL = timedelta(hours=20)
CACHED_ITEMS: dict[str, timedelta] = {
    "integration": _MARKET_TTL,
    "trend": _MARKET_TTL,
    "disclosure": _MARKET_TTL,
    "news": _MARKET_TTL,
    "finance_annual": _FINANCE_TTL,
    "finance_quarter": _FINANCE_TTL,
}
assert set(CACHED_ITEMS) == set(RAW_ITEM_KINDS)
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
    # current_price 의 실제 관측 시각과 출처. 배치 생성 시각으로 대신하지 않는다.
    quote_as_of: str | None = None
    quote_source: str | None = None  # screen_quote | confirmed_close


class RawCache:
    """종목별 원본 응답 캐시 `<root>/<code>.json`. 성공한 응답만 담고, 만료된 값은 쓰지 않는다."""

    def __init__(self, root: Path) -> None:
        self.root = root

    def load(self, code: str) -> dict[str, Any]:
        try:
            stored = read_json_file(self.root / f"{code}.json")
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            logger.warning("판정 캐시 손상, 다시 수집 (%s): %s", code, exc)
            return {}
        return stored if isinstance(stored, dict) else {}

    def save(self, code: str, items: dict[str, Any]) -> None:
        write_json_atomic(self.root / f"{code}.json", items)


def write_json_atomic(path: Path, payload: Any) -> None:
    """임시 파일에 쓴 뒤 교체한다. NaN 은 표준 JSON 이 아니므로 거부한다.

    실제 쓰기는 core.store.files 가 맡는다(compact 표기·pid 임시 파일 유지).
    """
    _store_write_json_atomic(path, payload, indent=None, allow_nan=False)


def _is_fresh(entry: Any, ttl: timedelta, now: datetime) -> bool:
    try:
        return timedelta(0) <= now - datetime.fromisoformat(entry["fetched_at"]) < ttl and "data" in entry
    except (KeyError, TypeError, ValueError):
        return False


def fetch_raw_items(client: JudgeDataClient, cache: RawCache, code: str, now: datetime) -> dict[str, Any]:
    """항목별 원본 응답. 조회에 실패한 항목은 오래된 캐시로 대신하지 않고 None 으로 둔다."""
    stored, raw, changed = cache.load(code), {}, False
    for item, ttl in CACHED_ITEMS.items():
        entry = stored.get(item)
        if _is_fresh(entry, ttl, now):
            raw[item] = entry["data"]
            continue
        data = client.fetch_item(item, code)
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


def _fetch_chart(client: JudgeDataClient, kind: str, code: str, days: int, now: datetime) -> Any | None:
    start = now - timedelta(days=days)
    return client.fetch_chart(kind, code, f"{start:%Y%m%d}", f"{now:%Y%m%d}")


def fetch_index_bars(client: JudgeDataClient, market: str, now: datetime) -> list[Bar] | None:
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
        saved_at = file_mtime(path)
        frame = read_parquet_file(path)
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



def _quote_basis(
    basic: dict[str, Any], quoted: float | None, price: float | None, last_bar: Bar,
    intraday: bool, price_after: bool, status: Any, now: datetime,
) -> tuple[str | None, str | None]:
    """(가격 관측 시각, 출처). 확정 종가는 거래일 장 마감, 장중 현재가는 공급 응답의 거래 시각이 기준이다.

    거래 시각이 없는 장중 현재가는 배치 관측 시각(now)으로 둔다. 장중 미확정 봉의 종가는
    관측 시각을 알 수 없어 시각 없이 둔다(최신 시세 후보에서 제외된다).
    """
    close_at = datetime.combine(datetime.strptime(last_bar.date, "%Y%m%d"), MARKET_CLOSE, KST).isoformat()
    if quoted is not None:
        if status == "OPEN" or price_after:
            traded = basic.get("localTradedAt")
            try:
                at = datetime.fromisoformat(str(traded))
            except ValueError:
                at = now
            else:
                at = at.replace(tzinfo=KST) if at.tzinfo is None else at.astimezone(KST)
                if at > now:
                    at = now
            return at.isoformat(timespec="seconds"), "screen_quote"
        return close_at, "confirmed_close"
    if price is None:
        return None, None
    return (None, "screen_quote") if intraday else (close_at, "confirmed_close")


def collect_stock(
    client: JudgeDataClient,
    cache: RawCache,
    cache_root: Path,
    index_bars: dict[str, list[Bar] | None],
    code: str,
    now: datetime,
) -> StockInput:
    """기본 정보나 일봉이 없으면 CollectError. 나머지 항목은 실패해도 확인 불가로 진행한다."""
    basic = client.fetch_basic(code)
    if not isinstance(basic, dict) or not basic:
        raise CollectError("기본 정보 조회 실패")
    status, quoted = basic.get("marketStatus"), num(basic.get("closePrice"))
    price = quoted
    name = str(basic.get("stockName") or "")
    market = "KOSDAQ" if basic.get("stockExchangeName") == "KOSDAQ" else "KOSPI"
    index = index_bars.get(market)

    confirmed_index, intraday = drop_unconfirmed(index or [], status, now)
    bars = None
    if client.daily_cache_usable:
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
    price_after = intraday or _is_price_after(bars[-1], quoted, status, now)
    quote_as_of, quote_source = _quote_basis(basic, quoted, price, bars[-1], intraday, price_after, status, now)
    return StockInput(
        name=name,
        market=market,
        current_price=price,
        bars=bars,
        bars_source=source,
        intraday_excluded=intraday,
        price_after_last_bar=price_after,
        quote_as_of=quote_as_of,
        quote_source=quote_source,
        extra=build_extra(code, name, raw, index, now),
        missing=missing,
    )
