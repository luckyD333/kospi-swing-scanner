"""여러 종목의 봉 조회. 저장된 1분봉과 일봉(parquet)만 읽고 외부를 호출하지 않는다."""
from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from core.cache.resampler import resample_to
from core.store.files import read_parquet_file

from ..models.muse import KST
from .external_data import _cache_root, _num

logger = logging.getLogger(__name__)

_COLUMNS = ["open", "high", "low", "close", "volume"]
_MINUTES = {"1m": 1, "10m": 10, "1h": 60}
_MINUTE = pd.Timedelta(minutes=1)
_PRE_OPEN, _OPEN = pd.Timedelta(hours=8, minutes=30), pd.Timedelta(hours=9)
# 체결이 없는 시간 [시작, 끝): 장전 시간외 종료~개장, 종가 단일가 접수, 종가 체결~장후 시간외 시작
_NO_TRADE = [
    (pd.Timedelta(hours=8, minutes=40), _OPEN),
    (pd.Timedelta(hours=15, minutes=20), pd.Timedelta(hours=15, minutes=30)),
    (pd.Timedelta(hours=15, minutes=31), pd.Timedelta(hours=15, minutes=40)),
]


def _last_tradable(clock: pd.Series) -> pd.Series:
    """그 시각이나 그 전에서 체결될 수 있던 마지막 분."""
    for begin, finish in _NO_TRADE:
        clock = clock.where((clock < begin) | (clock >= finish), begin - _MINUTE)
    return clock


def _intraday_bars(minutes: pd.DataFrame, span: pd.Timedelta) -> pd.DataFrame:
    """1분봉을 span 길이로 묶는다. index 는 봉의 시작 시각이다.

    저장된 거래량은 그날의 누적값이라 직전 분봉과의 차이로 되돌린다. 차이를 그 봉의 거래량이라고 할 수 없으면
    비운다. 봉의 경계에서 분봉이 빠져 앞 봉의 거래가 섞일 수 있을 때, 그날의 첫 분봉이 늦게 시작할 때,
    누적값이 앞선 값보다 작을 때다. core.llm_state 의 10분봉과 같은 원칙이다.
    """
    times = minutes.index.to_series()
    day = times.dt.normalize()
    clock, start = times - day, times.dt.floor(span)
    start_clock = start - day

    volume = minutes["volume"]
    volume = volume.where(volume == volume.groupby(day).cummax())
    first = ~day.duplicated()
    traded = volume.groupby(day).diff().where(~first, volume)

    late = first & (start_clock > _PRE_OPEN) & (start_clock != _OPEN)
    mixed = clock.groupby(day).shift() < _last_tradable(start_clock - _MINUTE)
    cut_short = mixed.groupby(day).shift(-1, fill_value=False) & (clock < _last_tradable(start_clock + span - _MINUTE))
    known = traded.notna() & ~late & ~mixed & ~cut_short

    bars = minutes.assign(volume=traded).groupby(start).agg({
        "open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum",
    })
    bars["volume"] = bars["volume"].where(known.groupby(start).all())
    return bars


def _recent_days(minutes: pd.DataFrame, limit: int, span: pd.Timedelta, end: pd.Timestamp | None) -> pd.DataFrame:
    """시작 시각이 end 보다 이른 마지막 봉 limit 개가 걸친 날들의 하루 전체 분봉.

    거래량 계산이 하루 안에서 끝나므로 나머지 날은 필요 없다. 봉의 첫 분봉이 end 뒤에 있을 수 있어
    분봉의 시각이 아니라 그 분봉이 속한 봉의 시작 시각을 end 와 비교한다.
    """
    index = minutes.index
    stop = len(index) if end is None else index.floor(span).searchsorted(end)
    if stop == 0:
        return minutes.iloc[:0]
    since = index[max(0, stop - limit * (span // _MINUTE))].normalize()
    until = index[stop - 1].normalize() + pd.Timedelta(days=1)
    return minutes.iloc[index.searchsorted(since):index.searchsorted(until)]


def _read(code: str, source: str) -> pd.DataFrame | None:
    path = _cache_root() / source / f"{code}.parquet"
    try:
        return read_parquet_file(path, columns=_COLUMNS).sort_index()
    except FileNotFoundError:
        return None
    except Exception as exc:  # 손상 형태에 따라 예외 종류가 다르다. 한 종목 때문에 나머지를 못 주지 않게 한다
        logger.warning("봉 파일을 읽을 수 없음 (%s/%s): %s", source, code, exc)
        return None


def _bars(code: str, timeframe: str, limit: int, end: pd.Timestamp | None) -> list[dict[str, Any]]:
    minutes = _MINUTES.get(timeframe)
    frame = _read(code, "1m" if minutes else "1D")
    if frame is None or frame.empty:
        return []
    if minutes:
        span = pd.Timedelta(minutes=minutes)
        frame = _intraday_bars(_recent_days(frame, limit, span, end), span)
    elif timeframe == "1W":
        frame = resample_to(frame, "1W")
        frame.index = frame.index - pd.Timedelta(days=4)  # 금요일 표기를 그 주 월요일로 바꾼다
    if end is not None:
        frame = frame[frame.index < end]
    frame = frame.tail(limit)
    bars = []
    for start, *values in zip(frame.index, *(frame[column].tolist() for column in _COLUMNS), strict=True):
        bar: dict[str, Any] = {"date": start.date().isoformat()}
        if minutes:
            bar["start"] = start.to_pydatetime().replace(tzinfo=KST).isoformat()
        bar.update(zip(_COLUMNS, map(_num, values), strict=True))
        bars.append(bar)
    return bars


def bars_by_code(
    codes: list[str], *, timeframe: str, limit: int, end: pd.Timestamp | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """종목 코드별로 시작 시각이 end(KST, 시간대 없는 값)보다 이른 최근 봉 limit 개. 봉이 없으면 빈 목록이다."""
    return {code: _bars(code, timeframe, limit, end) for code in codes}
