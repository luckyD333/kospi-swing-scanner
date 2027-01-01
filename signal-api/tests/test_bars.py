"""여러 종목의 봉 조회 API. 임시 폴더에 저장한 parquet 만 읽는다."""
from __future__ import annotations

import random
import threading
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from app.main import app
from core.cache.ohlcv_disk import OhlcvDiskCache
from core.store.external import ExternalStore
from fastapi.testclient import TestClient

TOKEN = "bars-token-for-test"
CODE = "005930"
client = TestClient(app, headers={"X-Sig-Bora-Token": TOKEN})


@pytest.fixture(autouse=True)
def cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> OhlcvDiskCache:
    for name in ("SIGNAL_API_CACHE_ROOT", "SIGBORA_DB_PATH", "SIGNAL_API_ADMIN_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SIG_BORA_INGEST_TOKEN", TOKEN)
    return OhlcvDiskCache(tmp_path / ".cache")


def frame(rows: dict[str, tuple[float, ...]]) -> pd.DataFrame:
    """{시각: (시가, 고가, 저가, 종가, 거래량)}"""
    return pd.DataFrame.from_dict(
        rows, orient="index", columns=["open", "high", "low", "close", "volume"], dtype=float,
    ).set_axis(pd.to_datetime(list(rows)))


def minutes(times: list[str], cumulative: list[float]) -> pd.DataFrame:
    return frame({time: (100, 100, 100, 100, volume) for time, volume in zip(times, cumulative, strict=True)})


def full_day(day: str) -> pd.DataFrame:
    """09:00~15:19 와 15:30 에 1분마다 10주씩 거래된 날. 종가는 분마다 1씩 오른다."""
    index = pd.date_range(f"{day} 09:00", f"{day} 15:19", freq="min").append(pd.DatetimeIndex([f"{day} 15:30"]))
    close = pd.Series(range(1000, 1000 + len(index)), index=index, dtype=float)
    volume = pd.Series(range(10, 10 * len(index) + 1, 10), index=index, dtype=float)
    return pd.DataFrame({"open": close, "high": close + 5, "low": close - 5, "close": close, "volume": volume})


def get(**params: Any) -> dict[str, list[dict[str, Any]]]:
    response = client.get("/api/bars", params={"codes": CODE, **params})
    assert response.status_code == 200, response.text
    assert response.json()["timeframe"] == params["timeframe"]
    return response.json()["bars"]


def volumes(**params: Any) -> dict[str, float | None]:
    return {bar["start"][11:16]: bar["volume"] for bar in get(**params)[CODE]}


def test_daily_bars_of_many_codes(cache: OhlcvDiskCache) -> None:
    cache.write(CODE, "1D", frame({"2026-12-29": (1, 4, 1, 3, 10), "2026-12-30": (3, 6, 2, 5, 20)}))
    cache.write("00088K", "1D", frame({"2026-12-30": (7, 9, 6, 8, 30)}))
    assert get(codes=f"{CODE},00088k,000010,{CODE}", timeframe="1D", limit=1) == {
        CODE: [{"date": "2026-12-30", "open": 3, "high": 6, "low": 2, "close": 5, "volume": 20}],
        "00088K": [{"date": "2026-12-30", "open": 7, "high": 9, "low": 6, "close": 8, "volume": 30}],
        "000010": [],
    }


def test_minute_bars_are_grouped_and_volume_is_not_cumulative(cache: OhlcvDiskCache) -> None:
    cache.write(CODE, "1m", pd.concat([full_day("2026-12-29"), full_day("2026-12-30")]))
    assert get(timeframe="1m", limit=1)[CODE] == [{
        "date": "2026-12-30", "start": "2026-12-30T15:30:00+09:00",
        "open": 1380, "high": 1385, "low": 1375, "close": 1380, "volume": 10,
    }]
    ten = get(timeframe="10m", limit=500)[CODE]
    assert len(ten) == 78
    assert ten[39] == {
        "date": "2026-12-30", "start": "2026-12-30T09:00:00+09:00",
        "open": 1000, "high": 1014, "low": 995, "close": 1009, "volume": 100,
    }
    hours = get(timeframe="1h", limit=7)[CODE]
    assert [bar["start"][11:13] for bar in hours] == ["09", "10", "11", "12", "13", "14", "15"]
    assert [bar["volume"] for bar in hours] == [600] * 6 + [210]
    assert hours[1] == {
        "date": "2026-12-30", "start": "2026-12-30T10:00:00+09:00",
        "open": 1060, "high": 1124, "low": 1055, "close": 1119, "volume": 600,
    }


def test_weekly_bar_is_dated_monday_even_when_monday_is_closed(cache: OhlcvDiskCache) -> None:
    cache.write(CODE, "1D", frame({
        "2026-12-15": (10, 12, 9, 11, 1), "2026-12-18": (11, 15, 10, 14, 2),
        "2026-12-21": (14, 16, 8, 9, 4), "2026-12-23": (9, 10, 7, 8, 8),
    }))
    first = {"date": "2026-12-14", "open": 10, "high": 15, "low": 9, "close": 14, "volume": 3}
    second = {"date": "2026-12-21", "open": 14, "high": 16, "low": 7, "close": 8, "volume": 12}
    assert get(timeframe="1W")[CODE] == [first, second]
    assert get(timeframe="1W", end="2026-12-22")[CODE] == [first, second], "end 로 자른 일봉이 아니라 전체 봉"
    assert get(timeframe="1W", end="2026-12-21")[CODE] == [first]


@pytest.mark.parametrize("timeframe", ["1m", "10m", "1h", "1D", "1W"])
def test_paging_with_oldest_bar_has_no_overlap_or_gap(cache: OhlcvDiskCache, timeframe: str) -> None:
    days = [day.strftime("%Y-%m-%d") for day in pd.bdate_range("2026-12-14", "2026-12-30")]
    history = pd.concat([full_day(day) for day in days[-2:]])
    # 거래가 드문 구간이 있어도 개수를 채워야 한다
    cache.write(CODE, "1m", history[(history.index.hour != 11) | (history.index.minute == 5)])
    cache.write(CODE, "1D", frame({day: (i, i, i, i, i) for i, day in enumerate(days, 1)}))
    whole, end = [], None
    limit = 500 if timeframe == "1m" else 7
    expected = get(timeframe=timeframe, limit=500)[CODE]
    while page := get(timeframe=timeframe, limit=limit, **({"end": end} if end else {}))[CODE]:
        whole = page + whole
        end = page[0].get("start", page[0]["date"])
    assert whole[-500:] == expected
    assert len(whole) == {"1m": 2 * 322, "10m": 2 * 34, "1h": 14, "1D": 13, "1W": 3}[timeframe]


def test_end_inside_a_bar_keeps_the_whole_bar(cache: OhlcvDiskCache) -> None:
    cache.write(CODE, "1m", full_day("2026-12-30"))
    kst, utc = (get(timeframe="10m", limit=1, end=end)[CODE]
                for end in ("2026-12-30T10:05:00", "2026-12-30T01:05:00Z"))
    assert kst == utc
    assert (kst[0]["start"], kst[0]["close"], kst[0]["volume"]) == ("2026-12-30T10:00:00+09:00", 1069, 100)
    assert get(timeframe="10m", limit=1, end="2026-12-30T10:00:00")[CODE][0]["start"][11:16] == "09:50"


def test_end_before_the_first_minute_of_a_started_bar(cache: OhlcvDiskCache) -> None:
    """08시 봉은 첫 분봉이 08:30 이어도 시작 시각이 08:00 이므로 end 가 08:10 이면 준다."""
    cache.write(CODE, "1m", pd.concat([
        minutes(["2026-12-29 15:30"], [70]), minutes(["2026-12-30 08:35", "2026-12-30 09:07"], [5, 9]),
    ]))

    def starts(timeframe: str, end: str, limit: int = 1) -> list[str]:
        return [bar["start"][5:16] for bar in get(timeframe=timeframe, limit=limit, end=end)[CODE]]

    assert starts("1h", "2026-12-30T08:10:00") == ["12-30T08:00"]
    assert starts("1h", "2026-12-30T08:10:00", limit=2) == ["12-29T15:00", "12-30T08:00"]
    assert starts("10m", "2026-12-30T08:35:00") == ["12-30T08:30"]
    assert starts("1h", "2026-12-30T08:00:00") == ["12-29T15:00"]
    assert starts("1h", "2026-12-29T15:10:00") == ["12-29T15:00"], "저장된 첫날"
    assert starts("1h", "2026-12-29T15:00:00") == []


@pytest.mark.parametrize("timeframe", ["1m", "10m", "1h", "1D", "1W"])
def test_any_end_and_limit_is_a_slice_of_all_bars(cache: OhlcvDiskCache, timeframe: str) -> None:
    """어떤 end 와 limit 을 줘도 전체 봉에서 시작 시각이 end 보다 이른 마지막 limit 개와 같다."""
    rng = random.Random(7)
    days = [day.strftime("%Y-%m-%d") for day in pd.bdate_range("2026-12-14", "2026-12-30")]
    sparse = []
    for day, opened in zip(days[-5:], ("08:35", "09:07", "10:31", "15:30", "08:30"), strict=True):
        clock = pd.date_range(f"{day} {opened}", f"{day} 15:59", freq="min")
        kept = [clock[0], *sorted(rng.sample(list(clock[1:]), min(60, len(clock) - 1)))]
        sparse.append(minutes([str(at) for at in kept], [10.0 * i for i in range(1, len(kept) + 1)]))
    stored = pd.concat(sparse)
    cache.write(CODE, "1m", stored)
    cache.write(CODE, "1D", frame({day: (i, i, i, i, i) for i, day in enumerate(days, 1)}))
    whole = get(timeframe=timeframe, limit=500)[CODE]
    assert 3 <= len(whole) < 500

    span = pd.Timestamp("2026-12-31") - pd.Timestamp("2026-12-12")
    ends = [pd.Timestamp("2026-12-12") + rng.random() * span for _ in range(60)]
    ends += [first + pd.Timedelta(minutes=shift) for first in (day.index[0] for day in sparse) for shift in (-1, 0, 1)]
    for end in ends:
        limit = rng.choice([1, 2, 7, 500])
        end = end.floor("s")
        earlier = [bar for bar in whole if pd.Timestamp(bar.get("start", bar["date"])).tz_localize(None) < end]
        assert get(timeframe=timeframe, limit=limit, end=end.isoformat())[CODE] == earlier[-limit:], (end, limit)


@pytest.mark.parametrize("timeframe", ["1m", "10m", "1h", "1D", "1W"])
def test_end_out_of_range_is_rejected_for_every_timeframe(cache: OhlcvDiskCache, timeframe: str) -> None:
    cache.write(CODE, "1m", full_day("2026-12-30"))
    cache.write(CODE, "1D", frame({"2026-12-30": (1, 1, 1, 1, 1)}))
    for end in ("9999-12-31", "2262-04-12", "1600-01-01", "9999-12-31T23:59:59-10:00", "0001-01-01"):
        response = client.get("/api/bars", params={"codes": CODE, "timeframe": timeframe, "end": end})
        assert response.status_code == 422, end
    assert len(get(timeframe=timeframe, limit=1, end="2262-04-11T23:47:00")[CODE]) == 1
    assert get(timeframe=timeframe, end="1677-09-22")[CODE] == []


def test_volume_is_null_when_a_missing_minute_may_mix_bars(cache: OhlcvDiskCache) -> None:
    times = [f"2026-12-30 {t}" for t in ("09:00", "09:01", "09:03", "09:09", "09:10", "09:17", "09:21", "09:29")]
    cache.write(CODE, "1m", minutes(times, [10, 30, 60, 100, 150, 210, 280, 360]))
    assert volumes(timeframe="1m") == {
        "09:00": 10, "09:01": 20, "09:03": None, "09:09": None, "09:10": 50, "09:17": None, "09:21": None, "09:29": None,
    }
    assert volumes(timeframe="10m") == {"09:00": 100, "09:10": None, "09:20": None}
    assert volumes(timeframe="1h") == {"09:00": 360}
    # 첫 봉 뒤에서 자르거나 개수를 줄여도 같은 값이다
    assert volumes(timeframe="10m", limit=1, end="2026-12-30T09:20:00") == {"09:10": None}


def test_volume_is_null_when_the_day_starts_late(cache: OhlcvDiskCache) -> None:
    cache.write(CODE, "1m", minutes(["2026-12-30 10:30", "2026-12-30 10:31"], [500, 510]))
    assert volumes(timeframe="1m") == {"10:30": None, "10:31": 10}
    assert volumes(timeframe="1h") == {"10:00": None}


def test_volume_across_hours_without_trading(cache: OhlcvDiskCache) -> None:
    """장전 시간외, 종가 단일가, 장후 시간외 사이의 빈 시간에는 체결이 없다."""
    times = [f"2026-12-30 {t}" for t in ("08:30", "08:39", "09:00")]
    closing = [f"2026-12-30 15:{m}" for m in ("19", "30", "40", "41")]
    cache.write(CODE, "1m", minutes(times + closing, [1, 3, 10, 100, 150, 151, 153]))
    got = volumes(timeframe="1m")
    assert (got["09:00"], got["15:30"], got["15:40"], got["15:41"]) == (7, 50, 1, 2)


def test_cumulative_volume_that_drops_does_not_make_a_spike(cache: OhlcvDiskCache) -> None:
    """장후 시간외에는 누적값이 작은 값으로 바뀌었다가 되돌아오는 날이 있다."""
    times = [f"2026-12-30 15:{m}" for m in ("40", "41", "42", "43", "44")]
    cache.write(CODE, "1m", minutes(["2026-12-30 15:30", *times], [5000, 5008, 3, 12, 5100, 5107]))
    assert volumes(timeframe="1m") == {
        "15:30": None, "15:40": 8, "15:41": None, "15:42": None, "15:43": None, "15:44": 7,
    }


def test_nan_becomes_null_and_damaged_file_is_empty(cache: OhlcvDiskCache, tmp_path: Path) -> None:
    cache.write(CODE, "1D", frame({"2026-12-30": (1, 1, 1, 1, float("nan"))}))
    (tmp_path / ".cache" / "1D" / "000010.parquet").write_bytes(b"broken")
    got = get(codes=f"{CODE},000010", timeframe="1D")
    assert got[CODE][0]["volume"] is None
    assert got["000010"] == []


def test_fifty_codes_allowed_and_fifty_one_rejected() -> None:
    codes = [f"{number:06d}" for number in range(51)]
    assert get(codes=",".join([*codes[:50], codes[0]]), timeframe="1D") == {code: [] for code in codes[:50]}
    assert client.get("/api/bars", params={"codes": ",".join(codes), "timeframe": "1D"}).status_code == 422


@pytest.mark.parametrize("params", [
    {"codes": ""}, {"codes": "005930,"}, {"codes": "00593"}, {"codes": "../../x"}, {"codes": "005930\n"},
    {"codes": "../005930"}, {"timeframe": "5m"}, {"timeframe": None}, {"limit": 0}, {"limit": 501}, {"limit": "x"},
    {"end": ""}, {"end": "yesterday"}, {"end": "2026-13-01"}, {"end": "0001-01-01T00:00:00+14:00"},
])
def test_invalid_request(params: dict[str, Any]) -> None:
    query = {"codes": CODE, "timeframe": "1D", **params}
    response = client.get("/api/bars", params={key: value for key, value in query.items() if value is not None})
    assert response.status_code == 422


def test_requires_read_token(tmp_path: Path) -> None:
    query = {"codes": CODE, "timeframe": "1D"}
    anonymous = TestClient(app)
    assert anonymous.get("/api/bars", params=query).status_code == 401
    token = ExternalStore(tmp_path / "data").register_service("reader")
    allowed = anonymous.get("/api/bars", params=query, headers={"Authorization": f"Bearer {token}"})
    assert allowed.status_code == 200


def test_reading_while_the_file_is_rewritten(cache: OhlcvDiskCache) -> None:
    """쓰는 동안 조회해도 이전 봉 전체나 새 봉 전체가 나온다."""
    days = pd.bdate_range("2025-01-01", periods=400).strftime("%Y-%m-%d")
    old, new = (frame({day: (value,) * 5 for day in days}) for value in (1, 2))
    cache.write(CODE, "1D", old)
    stop = threading.Event()

    def rewrite() -> None:
        while not stop.is_set():
            cache.write(CODE, "1D", new)
            cache.write(CODE, "1D", old)

    writer = threading.Thread(target=rewrite)
    writer.start()
    try:
        seen = set()
        for attempt in range(300):
            bars = get(timeframe="1D", limit=500)[CODE]
            assert len(bars) == 400
            values = {bar[column] for bar in bars for column in ("open", "high", "low", "close", "volume")}
            assert len(values) == 1, "이전 봉과 새 봉이 섞였다"
            seen |= values
            if seen == {1, 2} and attempt >= 50:
                break
    finally:
        stop.set()
        writer.join()
    assert seen == {1, 2}
