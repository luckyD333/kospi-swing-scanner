"""LLM 판정에 넣을 원시 상태 스냅샷. 이미 저장된 파일만 읽고 네트워크를 쓰지 않는다.

읽을 수 없거나 오래된 항목은 값을 만들지 않고 missing 에 사유를 남긴다. 결과에 쓸 수 있는 키는
ALLOWED_KEYS 뿐이라 ATR·손익비·점수 같은 파생 판단이 어느 깊이에도 섞이지 않는다.
출처와 필드 설명: docs/llm-judgments.md
"""
from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from contextlib import suppress
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd

from core.dates import trading_days_since, trading_sessions
from core.judge_data.collect import INDEX_CACHE, MARKET_CLOSE, RawCache
from core.judge_data.convert import KST, num, parse_finance, parse_trend
from core.judge_screen_file import load_judge_screen
from core.store import Store, StoreMalformedError, StoreNotFoundError
from core.store.files import file_mtime, read_parquet_file

SCHEMA_VERSION = "1.2"
INDEX_BARS = 5
CANDLES = 60
# 판정 시간봉 → 읽을 캐시. 10분봉은 저장된 1분봉을 묶어 만든다
TIMEFRAMES = {"1D": "1D", "10m": "1m"}
FLOW_DAYS = 5
MARKET_OPEN = time(9)

# 새 원시 필드를 추가할 때만 늘린다. 파생 판단이나 개인 정보에 해당하는 이름은 넣지 않는다
ALLOWED_KEYS = frozenset({
    "schema_version", "generated_at", "calendar", "market", "stock", "missing", "field", "reason",
    "date", "weekday", "is_trading_day", "session", "previous_trading_day", "next_trading_day",
    "indices", "live_indices", "KOSPI", "KOSDAQ", "breadth", "up_ratio", "above_ma20_ratio",
    "macro", "usd_krw", "vix", "vkospi", "value", "change_pct", "as_of",
    "code", "name", "quote", "live_quote", "price", "candles", "timeframe", "collected_at", "bars", "start",
    "open", "high", "low", "close", "volume", "confirmed",
    "flow", "unit", "rows", "foreign", "institution", "individual", "foreign_ratio_pct",
    "levels", "supports", "resistances", "breakout_line", "range_52w",
    "ranks", "volume_rank", "market_cap_rank", "trading_value", "text",
    "news", "disclosures", "title", "body", "source", "published_at",
    "fundamentals", "per", "pbr", "eps", "roe", "debt_ratio", "quick_ratio",
    "op_margin", "reserve_ratio", "dividend_yield", "latest_year",
})

# 재무는 stock.fundamentals 아래 원시값만 허용한다. 성장률 같은 파생 판단은 넣지 않는다.
FUNDAMENTAL_NUMBERS = (
    "per", "pbr", "eps", "roe", "debt_ratio", "quick_ratio", "op_margin", "reserve_ratio", "dividend_yield",
)
_FUNDAMENTAL_KEYS = frozenset((*FUNDAMENTAL_NUMBERS, "latest_year", "as_of"))

# 현재 어떤 배치도 저장하지 않는 항목
_NEVER_STORED = {
    "market.flow": "시장 전체 투자자별 수급을 수집하지 않음",
    "market.macro.us10y": "미국 10년물 금리를 수집하지 않음",
    "stock.sector": "업종과 업종 지수를 수집하지 않음",
    "stock.turnover_ratio": "회전율과 유통 주식 수를 수집하지 않음",
    "stock.ex_dividend_date": "배당락 등 권리락 일정을 수집하지 않음",
}


# 수백 종목을 한 번에 볼 때 같은 두 날짜로 거래소 달력을 거듭 조회하지 않는다
elapsed_sessions = lru_cache(maxsize=1024)(trading_days_since)


class ForbiddenFieldError(ValueError):
    """상태에 허용하지 않은 필드가 있다."""


class _Unavailable(Exception):
    """항목을 읽을 수 없다. 메시지는 missing 의 사유로 쓴다."""


def find_forbidden_fields(value: Any, path: str = "") -> list[str]:
    """허용 목록에 없는 키의 경로. 매핑과 목록을 모든 깊이까지 본다. 빈 목록이면 문제없다.

    재무 키는 stock.fundamentals 위치와 구조까지 검사한다. 다른 위치에 재무 키를 넣어
    허용 목록을 우회할 수 없다.
    """
    found: list[str] = []
    if isinstance(value, Mapping):
        for key, child in value.items():
            child_path = f"{path}.{key}" if path else str(key)
            if key not in ALLOWED_KEYS:
                found.append(child_path)
            elif key == "fundamentals" and child_path != "stock.fundamentals":
                found.append(child_path)
            elif child_path == "stock.fundamentals":
                found += _fundamental_errors(child, child_path)
                continue
            found += find_forbidden_fields(child, child_path)
    elif isinstance(value, (list, tuple)):
        for i, child in enumerate(value):
            found += find_forbidden_fields(child, f"{path}[{i}]")
    return found


def _fundamental_errors(value: Any, path: str) -> list[str]:
    if not isinstance(value, Mapping):
        return [path]
    found = []
    for key, child in value.items():
        if key not in _FUNDAMENTAL_KEYS:
            found.append(f"{path}.{key}")
        elif key in FUNDAMENTAL_NUMBERS:
            if child is not None and (type(child) not in (int, float) or child != child
                                      or child in (float("inf"), float("-inf"))):
                found.append(f"{path}.{key}")
        elif child is not None and not isinstance(child, str):
            found.append(f"{path}.{key}")
    return found


def fundamentals_injected(state: Mapping[str, Any] | None) -> bool:
    """state 에 실제 재무 수치가 들어 있었는지. 전부 null 이면 반영된 것이 아니다."""
    stock = state.get("stock") if isinstance(state, Mapping) else None
    fundamentals = stock.get("fundamentals") if isinstance(stock, Mapping) else None
    return isinstance(fundamentals, Mapping) and any(
        type(fundamentals.get(key)) in (int, float) for key in FUNDAMENTAL_NUMBERS
    )


def ensure_raw_state(state: Mapping[str, Any]) -> None:
    """LLM 에 보내기 직전에도 호출한다."""
    if found := find_forbidden_fields(state):
        raise ForbiddenFieldError(f"허용하지 않은 필드: {', '.join(found)}")


def _dict(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _dicts(value: Any) -> list[Mapping[str, Any]]:
    return [item for item in value if isinstance(item, Mapping)] if isinstance(value, list) else []


def _number(value: Any) -> int | float | None:
    parsed = num(value)
    return int(parsed) if parsed is not None and parsed.is_integer() else parsed


def _required(value: Any, label: str) -> int | float:
    parsed = _number(value)
    if parsed is None:
        raise _Unavailable(f"{label} 값 없음")
    return parsed


def _check_day(day: date, now: datetime) -> None:
    """직전 거래일 자료까지 쓴다. 장 시작 전에는 전 거래일 마감 자료가 최신이다."""
    if day > now.date():
        raise _Unavailable(f"기준일이 스냅샷 시각보다 뒤임 ({day})")
    if elapsed_sessions(day, now.date()) > 1:
        raise _Unavailable(f"직전 거래일보다 오래된 자료 ({day})")


def _timestamp(value: Any) -> datetime:
    try:
        at = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise _Unavailable("기준 시각을 확인할 수 없음") from None
    return at.replace(tzinfo=KST) if at.tzinfo is None else at.astimezone(KST)


def _as_of(value: Any, now: datetime) -> str:
    """자료의 기준 시각. 시각이 없거나, 미래이거나, 오래됐으면 쓰지 않는다."""
    at = _timestamp(value)
    if at > now:
        raise _Unavailable(f"기준 시각이 스냅샷 시각보다 뒤임 ({at.isoformat()})")
    _check_day(at.date(), now)
    return at.isoformat(timespec="seconds")


# 판정 대상 전체의 상태를 만들 때 종목마다 같은 문서를 다시 읽지 않는다. 돌려준 값은 읽기만 한다.
@lru_cache(maxsize=2)
def _parse_snapshot(data_dir: Path, _version: tuple[int, ...]) -> Mapping[str, Any]:
    return _dict(Store(data_dir, api=True).read("market_snapshot"))


@lru_cache(maxsize=2)
def _parse_screen(data_dir: Path, _version: tuple[int, ...]) -> Mapping[str, Any] | None:
    return load_judge_screen(data_dir / "judge_screen.json", api=True)


def _read_snapshot(data_dir: Path) -> Mapping[str, Any]:
    try:
        version = Store(data_dir, api=True).version("market_snapshot")
        if version is None:
            raise _Unavailable("market_snapshot.json 없음")
        return _parse_snapshot(data_dir, version)
    except StoreNotFoundError:
        raise _Unavailable("market_snapshot.json 없음") from None
    except (StoreMalformedError, OSError, ValueError):
        raise _Unavailable("market_snapshot.json 손상") from None


def _calendar(now: datetime) -> dict[str, Any]:
    today = now.date()
    before = trading_sessions(today - timedelta(days=20), today - timedelta(days=1))
    after = trading_sessions(today + timedelta(days=1), today + timedelta(days=20))
    trading = bool(trading_sessions(today, today))
    if not trading:
        session = "holiday"
    elif now.time() < MARKET_OPEN:
        session = "pre_open"
    else:
        session = "regular" if now.time() < MARKET_CLOSE else "after_close"
    return {
        "date": today.isoformat(),
        "weekday": "월화수목금토일"[today.weekday()],
        "is_trading_day": trading,
        "session": session,
        "previous_trading_day": before[-1].isoformat(),
        "next_trading_day": after[0].isoformat(),
    }


def _future_bars(count: int) -> str:
    return f"기준 시각에 알 수 없던 봉 {count}개 제외"


def _index_bars(cache: RawCache, market: str, now: datetime) -> tuple[list[dict[str, Any]], list[str]]:
    """build_judge.py 가 남긴 지수 일봉. 진행 중인 당일 봉도 넣는다. (최근 봉, 누락 사유)."""
    entry = _dict(cache.load(INDEX_CACHE).get(market))
    rows = _dicts(entry.get("bars"))
    if not rows:
        raise _Unavailable(f"{market} 지수 일봉이 저장되지 않음")
    fetched_at = _timestamp(entry.get("fetched_at"))
    seen_at = min(fetched_at, now)
    bars, future = [], 0
    for row in rows:
        values = {
            name: _number(row.get(key))
            for name, key in (("open", "o"), ("high", "h"), ("low", "l"), ("close", "c"), ("volume", "v"))
        }
        try:
            day = datetime.strptime(str(row.get("date")), "%Y%m%d").date()
        except ValueError:
            continue
        if None in values.values():
            continue
        closes_at = datetime.combine(day, MARKET_CLOSE, KST)
        # 기준 시각 뒤에 받은 자료라도 그 전에 끝난 봉은 값이 같다. 진행 중이던 봉에는 뒤의 체결이 섞였다.
        if closes_at > now and (fetched_at > now or day > now.date()):
            future += 1
            continue
        bars.append({
            "date": day.isoformat(), **values,
            "as_of": min(seen_at, closes_at).isoformat(timespec="seconds"),
            "confirmed": seen_at >= closes_at,
        })
    notes = [_future_bars(future)] if future else []
    if not bars:
        raise _Unavailable(", ".join([f"쓸 수 있는 {market} 지수 일봉 없음", *notes]))
    _check_day(date.fromisoformat(bars[-1]["date"]), now)
    bars = bars[-INDEX_BARS:]
    if len(bars) < INDEX_BARS:
        notes.append(f"지수 일봉 {INDEX_BARS}개 중 {len(bars)}개만 있음")
    return bars, notes


def _kospi_closes(cache: RawCache, now: datetime) -> tuple[list[dict[str, Any]], list[str]]:
    """지수 일봉이 아직 없을 때 쓰는 {YYYYMMDD: 확정 종가}. 당일 종가는 장 마감 뒤에만 쓴다. (종가, 누락 사유)."""
    today = f"{now:%Y%m%d}"
    closes, future = [], 0
    for key, close in sorted(cache.load("KOSPI").items()):
        value = _number(close)
        if not re.fullmatch(r"\d{8}", key) or value is None:
            continue
        if key > today or (key == today and now.time() < MARKET_CLOSE):
            future += 1
        else:
            closes.append({"date": f"{key[:4]}-{key[4:6]}-{key[6:]}", "close": value})
    notes = [_future_bars(future)] if future else []
    if len(closes) < INDEX_BARS:
        raise _Unavailable(", ".join([f"KOSPI 확정 종가 {INDEX_BARS}개 미만", *notes]))
    _check_day(date.fromisoformat(closes[-1]["date"]), now)
    return closes[-INDEX_BARS:], notes


def _breadth(snapshot: Mapping[str, Any], now: datetime) -> dict[str, Any]:
    raw = _dict(_dict(snapshot.get("market_breadth")).get("1d"))
    return {
        "up_ratio": _required(raw.get("up_ratio"), "상승 종목 비율"),
        "above_ma20_ratio": _required(raw.get("above_ma20_ratio"), "20일선 상회 비율"),
        "as_of": _as_of(snapshot.get("generated_at"), now),
    }


def _live_quote(snapshot: Mapping[str, Any], code: str, now: datetime) -> dict[str, Any]:
    """가격 관측 시각(quoted_at)이 있으면 그 시각을 쓴다.

    신규 형식(quote_source 있음)인데 관측 시각이 없으면 쓰지 않는다. 구형 스냅샷은 기존
    LLM 입력·조기 만료 의미를 유지해 전체 수집 시각을 쓰며, 상세 quote_snapshot 에서는
    별도로 제외한다(생성 시각만으로 최신성을 판단하지 않는다).
    """
    raw = _dict(_dict(snapshot.get("tickers")).get(code))
    price = _required(raw.get("current_price"), "현재가")
    if price <= 0:  # snapshot_builder 는 가격이 없으면 0 을 넣는다
        raise _Unavailable("현재가 값 없음")
    if "quote_source" in raw and not raw.get("quoted_at"):
        raise _Unavailable("현재가 관측 시각 없음")
    return {
        "price": price,
        "change_pct": _number(raw.get("change_pct")),
        "as_of": _as_of(raw.get("quoted_at") or snapshot.get("generated_at"), now),
    }


def _market_index(snapshot: Mapping[str, Any], key: str, now: datetime) -> dict[str, Any]:
    """항목별 수집 시각 quoted_at 이 기준이다. 항목별 시각을 남기지 않던 파일만 전체 수집 시각을 쓴다."""
    raw = _dict(_dict(snapshot.get("market_indices")).get(key))
    quoted_at = raw["quoted_at"] if "quoted_at" in raw else _dict(snapshot.get("source")).get("collected_at")
    return {
        "value": _required(raw.get("value"), key),
        "change_pct": _number(raw.get("change_pct")),
        "as_of": _as_of(quoted_at, now),
    }


def _vkospi(snapshot: Mapping[str, Any], now: datetime) -> dict[str, Any]:
    raw = _dict(snapshot.get("v_kospi"))
    value = _required(raw.get("value"), "VKOSPI")
    _as_of(raw.get("asof"), now)
    return {"value": value, "change_pct": _number(raw.get("change_pct")), "as_of": raw["asof"]}


def _read_screen(data_dir: Path) -> Mapping[str, Any] | None:
    try:
        version = Store(data_dir, api=True).version("judge_screen")
        return None if version is None else _parse_screen(data_dir, version)
    except StoreMalformedError:
        return None


def _screen_stock(screen: Mapping[str, Any] | None, code: str, now: datetime) -> tuple[Mapping[str, Any], str]:
    if screen is None:
        raise _Unavailable("judge_screen.json 없음 또는 손상")
    as_of = _as_of(screen.get("generated_at"), now)
    for stock in screen["stocks"]:
        if stock["code"].upper() == code:
            return stock, as_of
    raise _Unavailable("judge_screen.json 에 판정된 종목이 아님")


def _quote(screened: Mapping[str, Any], as_of: str) -> dict[str, Any]:
    """스크리너 가격. 신규 배치는 가격 관측 시각과 등락 검증 여부를 함께 준다.

    관측 시각이 명시적으로 비어 있으면(미확정 봉 종가) 배치 시각으로 대신하지 않는다.
    구형 배치는 기존 LLM 입력 의미를 유지한다. 상세 quote_snapshot 에서는 제외한다.
    """
    if "price_as_of" in screened:
        if not screened.get("price_as_of"):
            raise _Unavailable("현재가 관측 시각 없음")
        return {
            "price": _required(screened.get("price"), "현재가"),
            "change_pct": _number(screened.get("pct_change")) if screened.get("change_pct_verified") else None,
            "as_of": screened["price_as_of"],
        }
    return {
        "price": _required(screened.get("price"), "현재가"),
        "change_pct": _number(screened.get("pct_change")),
        "as_of": as_of,
    }


QuoteDocuments = tuple[Mapping[str, Any], Mapping[str, Any] | None]


def read_quote_documents(data_dir: Path) -> QuoteDocuments:
    """현재가를 찾을 (시장 스냅샷, 판정 결과). 버전 확인도 본문 전체를 읽으므로 여러 종목을 볼 때는 한 번만 읽어 넘긴다."""
    snapshot: Mapping[str, Any] = {}
    with suppress(_Unavailable):
        snapshot = _read_snapshot(data_dir)
    return snapshot, _read_screen(data_dir)


def latest_quotes(
    code: str, now: datetime, *, data_dir: Path, documents: QuoteDocuments | None = None,
) -> dict[str, Any]:
    """build_state 와 같은 규칙으로 두 출처의 현재가만 읽은 상태. 읽지 못한 출처는 키가 없다."""
    code, now = code.upper(), now.astimezone(KST)
    snapshot, screen = documents or read_quote_documents(data_dir)
    stock: dict[str, Any] = {}
    with suppress(_Unavailable):
        stock["live_quote"] = _live_quote(snapshot, code, now)
    with suppress(_Unavailable):
        stock["quote"] = _quote(*_screen_stock(screen, code, now))
    return {"stock": stock}



def _snapshot_candidate(
    price: Any, change_pct: Any, as_of: Any, source: str, time_basis: str, now: datetime,
) -> dict[str, Any] | None:
    """신뢰할 수 있는 시세 후보. 관측 시각이 없거나 미래·오래된 후보는 제외한다."""
    value = _number(price)
    if value is None or value <= 0 or not as_of:
        return None
    try:
        at = _timestamp(as_of)
    except _Unavailable:
        return None
    if at > now or elapsed_sessions(at.date(), now.date()) > 1:
        return None
    return {
        "price": value, "changePct": _number(change_pct),
        "asOf": at.isoformat(timespec="seconds"), "source": source, "timeBasis": time_basis,
        "_at": at,
    }


def quote_snapshot(
    code: str, now: datetime, *, data_dir: Path, documents: QuoteDocuments | None = None,
) -> dict[str, Any]:
    """상세 헤더의 단일 최신 시세. 실제 관측 시각이 가장 새로운 후보를 고른다.

    배치 생성 시각만 있는 가격, 보유 가격, 선정 당시 가격은 후보가 아니다.
    등락 근거를 확인할 수 없으면 changePct 는 None 이고, 시간외·NXT 는 미제공이다.
    """
    code, now = code.upper(), now.astimezone(KST)
    snapshot, screen = documents or read_quote_documents(data_dir)
    candidates: list[dict[str, Any]] = []

    raw = _dict(_dict(snapshot.get("tickers")).get(code))
    if raw.get("quoted_at"):
        source = raw.get("quote_source")
        confirmed = source in ("daily_close", "supplement_close")
        candidate = _snapshot_candidate(
            raw.get("current_price"), raw.get("change_pct"), raw.get("quoted_at"),
            "confirmed_close" if confirmed else "live_quote",
            "confirmed_close" if confirmed else "observed", now,
        )
        if candidate:
            candidates.append(candidate)

    for stock in _dicts(_dict(screen).get("stocks")) if screen else []:
        if str(stock.get("code", "")).upper() != code:
            continue
        if stock.get("price_as_of"):
            confirmed = stock.get("price_source") == "confirmed_close"
            candidate = _snapshot_candidate(
                stock.get("price"),
                stock.get("pct_change") if stock.get("change_pct_verified") else None,
                stock.get("price_as_of"),
                "confirmed_close" if confirmed else "screen_quote",
                "confirmed_close" if confirmed else "observed", now,
            )
            if candidate:
                candidates.append(candidate)
        break

    # 같은 시각이면 live_quote 우선
    priority = {"live_quote": 2, "screen_quote": 1, "confirmed_close": 0}
    best = max(candidates, key=lambda c: (c["_at"], priority[c["source"]]), default=None)
    session = _calendar(now)["session"]
    if best is None:
        return {
            "price": None, "changePct": None, "asOf": None, "session": session,
            "source": None, "timeBasis": None, "afterHours": None, "nxt": None,
        }
    return {
        "price": best["price"], "changePct": best["changePct"], "asOf": best["asOf"],
        "session": session, "source": best["source"], "timeBasis": best["timeBasis"],
        "afterHours": None, "nxt": None,
    }


def _ten_minute_bars(minutes: pd.DataFrame) -> pd.DataFrame:
    """1분봉을 10분봉으로 묶는다. index 는 봉의 시작 시각이다.

    1분봉의 거래량은 그날의 누적값이라 직전 분봉과의 차이로 되돌린다. 09시대 첫 10분보다 늦게 시작한 날의
    첫 분봉이나 누적값이 줄어든 분봉은 차이를 알 수 없으므로, 그 분봉이 든 10분봉의 거래량은 비운다.

    앞 10분봉이 끝나기 전에 분봉이 끊기면 다음 분봉의 차이에 두 10분봉의 거래가 섞인다. 거래가 없던 분과
    누락된 분을 구별할 수 없으므로 양쪽의 거래량을 비운다. 종가 단일가 시간(15:20~15:29)에는 체결이 없다.
    """
    times = minutes.index.to_series()
    day, start = times.dt.normalize(), times.dt.floor("10min")
    minute = pd.Timedelta(minutes=1)
    from_open = ~day.duplicated() & (times - day < pd.Timedelta(hours=9, minutes=10))
    traded = minutes["volume"].groupby(day).diff().where(~from_open, minutes["volume"])

    closing = start - day == pd.Timedelta(hours=15, minutes=30)
    last_before = (start - minute).where(~closing, start - 11 * minute)  # 이 봉 직전에 체결될 수 있던 마지막 분
    mixed = times.groupby(day).shift() < last_before
    cut_short = mixed.groupby(day).shift(-1, fill_value=False) & (times < start + 9 * minute)
    known = (traded >= 0) & ~mixed & ~cut_short

    bars = minutes.assign(volume=traded).groupby(start).agg({
        "open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum",
    })
    bars["volume"] = bars["volume"].where(known.groupby(start).all())
    return bars


def _candles(
    cache_root: Path, code: str, timeframe: str, now: datetime, count: int,
) -> tuple[dict[str, Any], list[str]]:
    """(최근 봉, 누락 사유). confirmed 는 그 봉이 끝난 뒤에 저장한 파일에서 읽었는지다."""
    source = TIMEFRAMES[timeframe]
    daily = timeframe == "1D"
    label = "일봉" if daily else "1분봉"
    path = cache_root / source / f"{code}.parquet"
    try:
        saved_at = datetime.fromtimestamp(file_mtime(path), KST)
        frame = read_parquet_file(path, columns=["open", "high", "low", "close", "volume"])
    except FileNotFoundError:
        raise _Unavailable(f"{label} 캐시 없음") from None
    except Exception:  # 손상 형태에 따라 pyarrow 예외 종류가 다르다
        raise _Unavailable(f"{label} 캐시 손상") from None
    if not isinstance(frame.index, pd.DatetimeIndex):
        raise _Unavailable(f"{label} 캐시 손상")
    frame = frame.dropna().sort_index()
    frame = frame[(frame[["open", "high", "low", "close"]] > 0).all(axis=1)]

    # 기준 시각 뒤에 저장한 파일이라도 그 전에 끝난 봉은 값이 같다. 진행 중이던 봉은 뒤의 체결이 섞였으므로 뺀다.
    local_now = pd.Timestamp(now.replace(tzinfo=None))
    span = pd.Timedelta(hours=MARKET_CLOSE.hour, minutes=MARKET_CLOSE.minute) if daily else pd.Timedelta(minutes=1)
    known = frame.index + span <= local_now
    if saved_at <= now:
        known |= frame.index <= local_now
    notes = [_future_bars(int((~known).sum()))] if not known.all() else []
    frame = frame[known]
    if frame.empty:
        raise _Unavailable(", ".join([f"쓸 수 있는 {label} 없음", *notes]))
    _check_day(frame.index[-1].date(), now)

    seen_at = min(saved_at, now)
    last = frame.index[-1].to_pydatetime().replace(tzinfo=KST)
    as_of = min(seen_at, last + span)
    if not daily:
        frame, span = _ten_minute_bars(frame), pd.Timedelta(minutes=10)
    frame = frame.tail(count)
    if len(frame) < count:
        notes.append(f"{'일봉' if daily else '10분봉'} {count}개 중 {len(frame)}개만 있음")
    bars = []
    for index, row in frame.iterrows():
        start = index.to_pydatetime().replace(tzinfo=KST)
        bars.append({
            **({"date": start.date().isoformat()} if daily else {"start": start.isoformat()}),
            **{column: _number(row[column]) for column in frame.columns},
            "confirmed": seen_at >= start + span,
        })
    return {
        "timeframe": timeframe,
        "as_of": as_of.isoformat(timespec="seconds"),
        "collected_at": saved_at.isoformat(timespec="seconds"),
        "bars": bars,
    }, notes


def daily_snapshot(cache_root: Path, code: str, now: datetime) -> dict[str, Any] | None:
    """공개 차트용 실측 일봉. 60일 화면에서 MA60 첫 지점을 계산할 선행 봉까지 최대 119개를 준다.

    판정 원본용 _candles 와 달리 거래량·OHLC 결측 봉을 버리지 않는다. 종가가 유효하면
    종가선에 쓰고, 거래량 결측은 None(미제공)으로 실제 0과 구분한다. 합성값은 만들지 않는다.
    미래 봉·신선도 검증은 _candles 와 같은 기준을 쓴다.
    """
    path = cache_root / TIMEFRAMES["1D"] / f"{code}.parquet"
    try:
        saved_at = datetime.fromtimestamp(file_mtime(path), KST)
        frame = read_parquet_file(path, columns=["close", "volume"])
    except Exception:  # noqa: BLE001 - 없음·손상 형태에 따라 pyarrow 예외 종류가 다르다
        return None
    if not isinstance(frame.index, pd.DatetimeIndex) or "close" not in frame:
        return None
    frame = frame.sort_index()
    frame = frame[frame["close"].notna() & (frame["close"] > 0)]
    span = pd.Timedelta(hours=MARKET_CLOSE.hour, minutes=MARKET_CLOSE.minute)
    local_now = pd.Timestamp(now.replace(tzinfo=None))
    known = frame.index + span <= local_now
    if saved_at <= now:
        known |= frame.index <= local_now
    frame = frame[known].tail(119)
    if frame.empty:
        return None
    try:
        _check_day(frame.index[-1].date(), now)
    except _Unavailable:
        return None
    seen_at = min(saved_at, now)
    bars = []
    for index, row in frame.iterrows():
        start = index.to_pydatetime().replace(tzinfo=KST)
        volume = _number(row.get("volume")) if "volume" in frame else None
        bars.append({
            "date": start.date().isoformat(),
            "close": _number(row["close"]),
            "volume": volume if volume is not None and volume >= 0 else None,
            "confirmed": seen_at >= start + span,
        })
    last = frame.index[-1].to_pydatetime().replace(tzinfo=KST)
    return {
        "timeframe": "1D",
        "as_of": min(seen_at, last + span).isoformat(timespec="seconds"),
        "collected_at": saved_at.isoformat(timespec="seconds"),
        "bars": bars,
    }


def _raw_item(stored: Mapping[str, Any], item: str, now: datetime) -> tuple[Any, str]:
    entry = _dict(stored.get(item))
    if "data" not in entry:
        raise _Unavailable(f"판정 캐시에 {item} 응답 없음")
    return entry["data"], _as_of(entry.get("fetched_at"), now)


def _flow(stored: Mapping[str, Any], now: datetime) -> dict[str, Any]:
    data, as_of = _raw_item(stored, "trend", now)
    rows = [
        {
            "date": f"{row.date[:4]}-{row.date[4:6]}-{row.date[6:]}",
            "foreign": _number(row.foreign),
            "institution": _number(row.organ),
            "individual": _number(row.individual),
            "foreign_ratio_pct": _number(row.foreignRatio),
        }
        for row in sorted(parse_trend(data), key=lambda r: r.date, reverse=True)
        if re.fullmatch(r"\d{8}", row.date) and row.date <= f"{now:%Y%m%d}"
        and (row.foreign, row.organ, row.individual) != (None, None, None)
    ][:FLOW_DAYS]
    if not rows:
        raise _Unavailable("투자자별 순매수 수량 없음")
    return {"unit": "주", "rows": rows, "as_of": as_of}


def _trading_value(stored: Mapping[str, Any], now: datetime) -> dict[str, Any]:
    """네이버가 단위를 붙여 준 문자열을 그대로 쓴다."""
    data, as_of = _raw_item(stored, "integration", now)
    for info in _dicts(_dict(data).get("totalInfos")):
        if info.get("code") == "accumulatedTradingValue" and num(info.get("value")) is None:
            text = str(info.get("value") or "").strip()
            if re.search(r"\d", text):
                return {"text": text, "as_of": as_of}
    raise _Unavailable("integration 응답에 단위가 있는 거래대금 없음")



def _fundamentals(stored: Mapping[str, Any], now: datetime) -> dict[str, Any]:
    """규칙 판정과 같은 parse_finance 산출의 원시 재무. 기준은 docs/llm-judgments.md.

    PER·PBR·EPS·배당수익률은 integration 원천값, ROE·부채비율·당좌비율·영업이익률·유보율은
    최근 연간 결산 기간 값이다. 시장 스냅샷의 별도 fundamentals 와 섞지 않는다.
    """
    integration, integration_at = _raw_item(stored, "integration", now)
    annual, annual_at = _raw_item(stored, "finance_annual", now)
    finance = parse_finance(integration, annual, None)
    values = {
        "per": finance.per, "pbr": finance.pbr, "eps": finance.eps, "roe": finance.roe,
        "debt_ratio": finance.debtRatio, "quick_ratio": finance.quickRatio,
        "op_margin": finance.opMargin, "reserve_ratio": finance.reserveRatio,
        "dividend_yield": finance.dividendYield,
    }
    if all(value is None for value in values.values()) and not finance.latestYear:
        raise _Unavailable("재무 값 없음")
    return {
        **{key: _number(value) for key, value in values.items()},
        "latest_year": finance.latestYear,
        "as_of": max(integration_at, annual_at),
    }


def _published_at(value: Any) -> datetime | None:
    """네이버 시각(KST). 뉴스는 YYYYMMDDHHMM, 공시는 ISO 형식이다."""
    text = str(value or "")
    try:
        at = datetime.strptime(text, "%Y%m%d%H%M") if text.isdigit() else datetime.fromisoformat(text)
    except ValueError:
        return None
    return at.replace(tzinfo=KST) if at.tzinfo is None else at.astimezone(KST)


published_at = _published_at  # 실시간 공시 정규화와 같은 시각 해석을 쓴다


def _documents(rows: Any, now: datetime) -> tuple[list[dict[str, Any]], int]:
    """(제목·본문 원문 목록, 시각을 몰라 뺀 건수). 스냅샷 시각 뒤의 문서는 넣지 않는다."""
    documents, undated = [], 0
    for row in _dicts(rows):
        if not row.get("title"):
            continue
        at = _published_at(row.get("datetime"))
        if at is None:
            undated += 1
        elif at <= now:
            document = {"title": str(row["title"]), "published_at": at.isoformat(timespec="seconds")}
            for key, source_key in (("body", "body"), ("source", "officeName"), ("source", "author")):
                if row.get(source_key):
                    document[key] = str(row[source_key])
            documents.append(document)
    return documents, undated


def _cached_documents(stored: Mapping[str, Any], item: str, now: datetime) -> tuple[list[dict[str, Any]], int]:
    data, _ = _raw_item(stored, item, now)
    if item == "news":  # 관련 기사끼리 묶인 목록
        data = [row for group in _dicts(data) for row in _dicts(group.get("items"))]
    return _documents(data, now)


def cached_disclosures(
    code: str, now: datetime, *, data_dir: Path,
) -> tuple[list[dict[str, Any]], str]:
    """저장 공시와 관측 상태(ok|empty|partial|unavailable).

    시각을 모르는 공시를 빈 목록으로 바꾸지 않는다. 조회 실패와 공시 없음을 구분한다.
    """
    now = now.astimezone(KST)
    stored = RawCache(data_dir / "judge_cache").load(code.upper())
    try:
        data, _ = _raw_item(stored, "disclosure", now)
    except _Unavailable:
        return [], "unavailable"
    if not isinstance(data, list):
        return [], "unavailable"
    documents, undated = _documents(data, now)
    titled = [row for row in _dicts(data) if row.get("title")]
    if undated or len(titled) != len(_dicts(data)):
        return documents, "partial"
    return documents, "ok" if documents else "empty"


def latest_observations(
    code: str, now: datetime, *, data_dir: Path, documents: QuoteDocuments | None = None,
) -> dict[str, Any]:
    """공개 조회에서는 봉·지표를 계산하지 않고 조기 만료에 필요한 입력만 읽는다."""
    state, _ = latest_observations_with_status(code, now, data_dir=data_dir, documents=documents)
    return state


def latest_observations_with_status(
    code: str, now: datetime, *, data_dir: Path, documents: QuoteDocuments | None = None,
) -> tuple[dict[str, Any], str]:
    """(조기 만료 비교용 상태, 공시 관측 상태)."""
    state = latest_quotes(code, now, data_dir=data_dir, documents=documents)
    stored = RawCache(data_dir / "judge_cache").load(code.upper())
    with suppress(_Unavailable):
        state["stock"]["news"], _ = _cached_documents(stored, "news", now.astimezone(KST))
    disclosures, status = cached_disclosures(code, now, data_dir=data_dir)
    if status != "unavailable":
        state["stock"]["disclosures"] = disclosures
    return state, status


def build_state(
    code: str, now: datetime, *, timeframe: str = "1D",
    data_dir: Path = Path("data"), cache_root: Path = Path(".cache"), candles: int = CANDLES,
) -> dict[str, Any]:
    """종목 하나의 원시 상태. 읽지 못한 항목은 키를 만들지 않고 missing 에 {field, reason} 으로 남긴다.

    일부만 읽은 항목은 값과 사유를 함께 남긴다. timeframe 은 stock.candles 의 봉 종류를, candles 는 개수를 정한다.
    """
    if not re.fullmatch(r"[0-9A-Za-z]{6}", code):
        raise ValueError(f"종목 코드 형식 오류: {code!r}")
    if timeframe not in TIMEFRAMES:
        raise ValueError(f"지원하지 않는 시간봉: {timeframe!r}")
    if now.tzinfo is None:
        raise ValueError("now 에 시간대가 필요함")
    code, now = code.upper(), now.astimezone(KST)
    cache = RawCache(data_dir / "judge_cache")
    stored = cache.load(code)
    missing = [{"field": field, "reason": reason} for field, reason in _NEVER_STORED.items()]
    if timeframe == "1D":
        missing.append({"field": "stock.candles_intraday", "reason": "일봉 요청이라 분봉을 넣지 않음"})

    def noted(field: str, result: tuple[Any, list[str]]) -> Any:
        value, notes = result
        missing.extend({"field": field, "reason": note} for note in notes)
        return value

    def put(target: dict[str, Any], section: str, key: str, read: Callable[[], Any]) -> None:
        try:
            target[key] = read()
        except _Unavailable as exc:
            missing.append({"field": f"{section}.{key}", "reason": str(exc)})

    calendar = _calendar(now)

    def index_bars(market: str) -> list[dict[str, Any]]:
        field = f"market.indices.{market}"
        try:
            bars = noted(field, _index_bars(cache, market, now))
        except _Unavailable:
            if market != "KOSPI":
                raise
            bars = noted(field, _kospi_closes(cache, now))
            missing.append({"field": f"{field}.open_high_low_volume", "reason": "캐시에 종가만 저장함"})
        if calendar["session"] in ("regular", "after_close") and bars[-1]["date"] != calendar["date"]:
            missing.append({
                "field": f"{field}.current_bar", "reason": f"오늘 봉이 저장되지 않음 (마지막 봉 {bars[-1]['date']})",
            })
        return bars

    indices: dict[str, Any] = {}
    for key in ("KOSPI", "KOSDAQ"):
        put(indices, "market.indices", key, lambda key=key: index_bars(key))
    live: dict[str, Any] = {}
    for key in ("KOSPI", "KOSDAQ"):
        put(live, "market.live_indices", key,
            lambda key=key: _market_index(_read_snapshot(data_dir), key.lower(), now))
    macro: dict[str, Any] = {}
    for key in ("usd_krw", "vix"):
        put(macro, "market.macro", key, lambda key=key: _market_index(_read_snapshot(data_dir), key, now))
    put(macro, "market.macro", "vkospi", lambda: _vkospi(_read_snapshot(data_dir), now))
    market: dict[str, Any] = {"indices": indices, "macro": macro}
    if live:
        market["live_indices"] = live
    put(market, "market", "breadth", lambda: _breadth(_read_snapshot(data_dir), now))

    stock: dict[str, Any] = {"code": code}
    try:
        screened, screen_at = _screen_stock(_read_screen(data_dir), code, now)
    except _Unavailable as exc:
        missing += [{"field": f"stock.{key}", "reason": str(exc)} for key in ("quote", "levels", "ranks")]
    else:
        stock["name"], stock["market"] = str(screened.get("name") or ""), screened.get("market")
        put(stock, "stock", "quote", lambda: _quote(screened, screen_at))
        stock["levels"] = {
            **{
                side: [_number(level.get("price")) for level in _dicts(screened.get(side))]
                for side in ("supports", "resistances")
            },
            "breakout_line": _number(screened.get("breakout_line")),
            "as_of": screen_at,
        }
        put(stock, "stock", "ranks", lambda: {
            "volume_rank": _required(screened.get("volume_rank"), "거래량 순위"),
            "market_cap_rank": _required(screened.get("market_cap_rank"), "시가총액 순위"),
            "as_of": screen_at,
        })

    def range_52w() -> dict[str, Any]:
        snapshot = _read_snapshot(data_dir)
        raw = _dict(_dict(_dict(snapshot.get("tickers")).get(code)).get("fundamentals"))
        return {
            "high": _required(raw.get("high_52w"), "52주 최고가"),
            "low": _required(raw.get("low_52w"), "52주 최저가"),
            "as_of": _as_of(snapshot.get("generated_at"), now),
        }

    def documents(item: str, field: str) -> list[dict[str, Any]]:
        found, undated = _cached_documents(stored, item, now)
        if undated:
            missing.append({"field": f"stock.{field}", "reason": f"시각을 확인할 수 없는 {undated}건 제외"})
        return found

    put(stock, "stock", "range_52w", range_52w)
    put(stock, "stock", "live_quote", lambda: _live_quote(_read_snapshot(data_dir), code, now))
    put(stock, "stock", "candles", lambda: noted(
        "stock.candles", _candles(cache_root, code, timeframe, now, candles),
    ))
    if unknown := sum(bar["volume"] is None for bar in _dict(stock.get("candles")).get("bars", [])):
        missing.append({
            "field": "stock.candles.volume", "reason": f"분봉이 비어 거래량을 나눌 수 없는 10분봉 {unknown}개",
        })
    put(stock, "stock", "fundamentals", lambda: _fundamentals(stored, now))
    put(stock, "stock", "flow", lambda: _flow(stored, now))
    put(stock, "stock", "trading_value", lambda: _trading_value(stored, now))
    put(stock, "stock", "news", lambda: documents("news", "news"))
    put(stock, "stock", "disclosures", lambda: documents("disclosure", "disclosures"))

    state = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": now.isoformat(timespec="seconds"),
        "timeframe": timeframe,
        "calendar": calendar,
        "market": market,
        "stock": stock,
        "missing": missing,
    }
    ensure_raw_state(state)
    return state
