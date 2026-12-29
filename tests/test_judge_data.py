"""core/judge_data: 유니버스 선정, 응답 변환, 캐시·일봉 출처 선택."""
from __future__ import annotations

import json
import math
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest
import requests

from core.cache.ohlcv_disk import OhlcvDiskCache
from core.judge.context import _relative_strength
from core.judge_data import client as client_module
from core.judge_data.client import NaverJudgeClient
from core.judge_data.collect import (
    CACHED_ITEMS,
    CollectError,
    RawCache,
    StockInput,
    collect_stock,
    drop_unconfirmed,
    fetch_index_bars,
    fetch_raw_items,
)
from core.judge_data.convert import (
    build_extra,
    is_preferred,
    is_spac,
    num,
    parse_bars,
    parse_disclosures,
    parse_finance,
    parse_good_news,
    parse_index_bars,
    parse_market_cap_eok,
    parse_trend,
)
from core.judge_data.universe import (
    UniverseEntry,
    fetch_universe,
    parse_ranking_page,
    select_universe,
)
from tests.fixtures_judge_data import (
    AFTER_CLOSE,
    INTEGRATION,
    INTRADAY,
    TODAY,
    TREND,
    FakeNaver,
    chart_rows,
    finance_table,
    ranking_row,
)

CODE = "000010"


def _entry(code: str, volume: float = 1, cap: float = 1, **overrides) -> UniverseEntry:
    values = {"name": "보통주", "market": "KOSPI", "price": 5000, "end_type": "stock", **overrides}
    return UniverseEntry(code=code, volume=volume, market_cap_eok=cap, **values)


# ── 유니버스 ──


def test_universe_merges_markets_before_cutting_at_500() -> None:
    """시장별이 아니라 합산 순위로 자른다. 거래량 순위와 시총 순위는 서로 반대로 둔다."""
    rows = [
        _entry(f"{i:05d}0", volume=2000 - i, cap=i + 1, market="KOSPI" if i % 2 else "KOSDAQ") for i in range(800)
    ]
    universe = select_universe(rows, rows)
    # 거래량 상위 500 = 0~499, 시총 상위 500 = 300~799
    assert [e.code for e in universe.entries] == [f"{i:05d}0" for i in range(300, 500)]
    assert universe.intersection_count == 200
    first = universe.entries[0]
    assert (first.volume_rank, first.market_cap_rank) == (301, 500)


def test_universe_cuts_duplicates_by_their_final_rank() -> None:
    """원본 순서: 병합 뒤에 자른다. 거래량 1위와 501위에 겹친 종목은 최종 순위가 501위다."""
    others = [_entry(f"{i:05d}0", volume=1000 - i) for i in range(100, 599)]
    by_volume = [_entry(CODE, volume=5000), *others, _entry(CODE, volume=1)]
    assert len(by_volume) == 501
    universe = select_universe(by_volume, [_entry(CODE)])
    assert (universe.intersection_count, universe.entries) == (0, [])


def test_universe_duplicate_keeps_first_info() -> None:
    by_volume = [
        _entry(CODE, volume=9, name="처음", price=5000, end_type=""),
        _entry("000020", volume=5),
        _entry(CODE, volume=1, name="나중", price=10, end_type=""),
    ]
    by_cap = [_entry(CODE, name="시총", price=20, end_type="stock"), _entry("000020", cap=0)]
    first, second = select_universe(by_volume, by_cap).entries
    assert (first.code, first.name, first.price, first.end_type) == (CODE, "처음", 5000, "stock")
    assert (first.volume_rank, first.market_cap_rank) == (3, 1)
    assert (second.code, second.volume_rank, second.market_cap_rank) == ("000020", 2, 2)


def test_universe_requires_both_rankings() -> None:
    universe = select_universe([_entry("000010"), _entry("000020")], [_entry("000020"), _entry("000030")])
    assert [e.code for e in universe.entries] == ["000020"]


@pytest.mark.parametrize(("overrides", "reason"), [
    ({"end_type": "etf"}, "etf"),
    ({"end_type": "ETN"}, "etf"),
    ({"code": "000015"}, "preferred"),
    ({"code": "000017"}, "preferred"),
    ({"code": "00088K", "name": "한화3우B"}, "preferred"),
    ({"code": "000020", "name": "가나2우(전환)"}, "preferred"),
    ({"name": "하나34호스팩"}, "spac"),
    ({"name": "가나기업인수목적"}, "spac"),
    ({"price": 999}, "low_price"),
    ({"price": 1000}, None),
    ({"end_type": ""}, None),
    ({"code": "069500", "name": "KODEX 200", "end_type": ""}, "etf"),
    ({"name": "TIGER 미국S&P500", "end_type": " "}, "etf"),
    ({"name": "신한 레버리지 WTI원유 선물 ETN(H)", "end_type": ""}, "etf"),
    ({"code": "138930", "name": "BNK금융지주", "end_type": ""}, None),
    ({"code": "010120", "name": "LS ELECTRIC", "end_type": ""}, None),
    ({"name": "KODEX 이름의 주식", "end_type": "stock"}, None),  # 유형이 있으면 이름을 보지 않는다
    ({"code": "006800", "name": "미래에셋대우"}, None),  # '우' 로 끝나는 보통주
])
def test_exclusion_rules(overrides: dict, reason: str | None) -> None:
    rows = [_entry(**{"code": CODE, **overrides})]
    universe = select_universe(rows, rows)
    assert {k for k, v in universe.excluded.items() if v} == ({reason} if reason else set())
    assert len(universe.entries) == (0 if reason else 1)


def test_missing_end_type_field_keeps_stocks_and_drops_etf() -> None:
    """응답에서 stockEndType 이 통째로 사라져도 유니버스가 비지 않는다."""
    stocks = [ranking_row(CODE, "가나"), ranking_row("069500", "KODEX 200"), ranking_row("005930", "삼성전자")]
    for row in stocks:
        del row["stockEndType"]
    with ThreadPoolExecutor(2) as executor:
        universe = fetch_universe(FakeNaver(stocks), executor)
    assert {e.code for e in universe.entries} == {CODE, "005930"}
    assert universe.excluded["etf"] == 1


def test_ranking_page_parsing() -> None:
    page = {"stocks": [
        ranking_row(" 0046a0 ", "신형코드", "1,234", 5_000, 99),
        ranking_row("12345", "코드 오류"), ranking_row("000020", "가격 없음", "-"), None,
    ]}
    [entry] = parse_ranking_page(page, "KOSDAQ")
    assert entry == UniverseEntry("0046A0", "신형코드", "KOSDAQ", 1234, 5000, 99, "stock")
    assert parse_ranking_page(None, "KOSPI") is None
    assert parse_ranking_page({"error": "x"}, "KOSPI") is None


def test_fetch_universe_requests_five_pages_per_market() -> None:
    naver = FakeNaver([ranking_row(CODE, "가나")])
    with ThreadPoolExecutor(2) as executor:
        universe = fetch_universe(naver, executor)
    assert [e.code for e in universe.entries] == [CODE]
    assert not universe.partial
    assert len(set(naver.calls)) == 20


def test_fetch_universe_fails_when_one_ranking_is_missing() -> None:
    with ThreadPoolExecutor(2) as executor:
        assert fetch_universe(FakeNaver([ranking_row(CODE, "가나")], marketValue=None), executor) is None


def test_fetch_universe_marks_partial_when_a_page_fails() -> None:
    naver = FakeNaver([ranking_row(CODE, "가나")])
    original = naver.fetch_json
    naver.fetch_json = lambda url: None if "KOSDAQ?page=3" in url else original(url)
    with ThreadPoolExecutor(2) as executor:
        universe = fetch_universe(naver, executor)
    assert universe.partial and len(universe.entries) == 1


# ── 변환 ──


@pytest.mark.parametrize(("raw", "want"), [
    ("1,234", 1234), ("+5.5%", 5.5), ("12.3배", 12.3), ("-100원", -100), (0, 0),
    ("-", None), ("", None), ("N/A", None), ("nan", None), (None, None),
])
def test_num(raw, want) -> None:
    assert num(raw) == want


@pytest.mark.parametrize(("raw", "want"), [
    ("1,000조 5,678억", 10_005_678), ("2조", 20_000), ("345억", 345), ("345", None), (None, None),
])
def test_market_cap(raw, want) -> None:
    assert parse_market_cap_eok(raw) == want


def test_parse_finance() -> None:
    annual = finance_table({
        "매출액": ["100", "200", "250", "999"], "영업이익": ["-5", "-10", "20", "999"],
        "당기순이익": ["1", "2", "3", "999"], "ROE": ["9.9", "12", "15", "999"],
        "EPS": ["10", "20", "30", "999"], "부채비율": ["1", "2", "80.5", "999"],
        "당좌비율": ["1", "2", "150", "999"], "영업이익률": ["1", "2", "8", "999"],
        "유보율": ["1", "2", "1,200", "999"], "주당배당금": ["-", "0", "500", "999"],
    }, consensus=1)
    quarter = finance_table({"당기순이익": ["1", "2", "3", "4", "-5"], "EPS": ["10", "1", "1", "1", "15"]})
    f = parse_finance(INTEGRATION, annual, quarter)

    assert (f.per, f.pbr, f.eps, f.marketCapEok, f.dividendYield) == (12.34, 1.1, -1234, 12_345, 2.5)
    # 추정치 열(999)을 쓰지 않는다
    assert (f.latestYear, f.roe, f.debtRatio, f.quickRatio) == ("202212", 15, 80.5, 150)
    assert (f.opMargin, f.reserveRatio, f.dividendYears) == (8, 1200, 1)
    assert (f.revenueGrowth, f.epsGrowth) == (25, 50)
    assert f.opGrowth is None, "전년이 적자면 증가율을 계산하지 않는다"
    assert (f.consistentRoe, f.consecutiveProfit, f.epsSteadyGrowth) == (False, True, True)
    assert (f.quarterProfit, f.quarterEpsGrowth) == (-5, 50)


def test_parse_finance_keeps_unknown_values_as_none() -> None:
    f = parse_finance(None, None, None)
    assert all(getattr(f, name) is None for name in f.__dataclass_fields__)

    gaps = finance_table({"ROE": ["10", None, "20"], "당기순이익": ["1", "2", "-"], "EPS": ["1", "2", "3"]})
    f = parse_finance({}, gaps, finance_table({"EPS": ["1", "2", "3", "4"]}))
    assert (f.roe, f.consistentRoe, f.consecutiveProfit, f.dividendYears) == (20, None, None, None)
    assert f.quarterEpsGrowth is None, "전년 동기가 없으면 확인 불가"


@pytest.mark.parametrize(("title", "bad"), [
    ("주요사항보고서(유상증자결정)", True), ("전환사채권발행결정", True), ("소송등의제기", True),
    ("전환사채 만기 전 취득", False), ("유상증자 철회", False), ("유상증자결정(종속회사의주요경영사항)", False),
    ("단일판매ㆍ공급계약체결", False),
])
def test_bad_disclosure(title: str, bad: bool) -> None:
    result, _ = parse_disclosures([{"title": title, "datetime": "2026-12-01 09:00:00"}], AFTER_CLOSE)
    assert result == ([title] if bad else [])


@pytest.mark.parametrize(("title", "treasury"), [
    ("자기주식취득결정", True), ("자사주 소각 결정", True), ("자기주식처분결정", False),
    ("자기주식취득 신탁계약 철회", False), ("현금배당결정", False),
])
def test_treasury_disclosure(title: str, treasury: bool) -> None:
    assert parse_disclosures([{"title": title, "datetime": "2026-12-01T09:00:00"}], AFTER_CLOSE)[1] is treasury


def test_disclosure_window_limit_and_failure() -> None:
    def rows(at: str, count: int = 1) -> list[dict]:
        return [{"title": "유상증자", "datetime": at}] * count

    just_inside = (AFTER_CLOSE - timedelta(days=180)).strftime("%Y-%m-%d %H:%M:%S")
    just_outside = (AFTER_CLOSE - timedelta(days=180, seconds=1)).strftime("%Y-%m-%d %H:%M:%S")
    assert parse_disclosures(rows(just_inside), AFTER_CLOSE)[0] == ["유상증자"]
    assert parse_disclosures(rows(just_outside) + rows("날짜 아님"), AFTER_CLOSE) == ([], False)
    assert len(parse_disclosures(rows("2026-12-01 09:00:00", 25), AFTER_CLOSE)[0]) == 20
    assert parse_disclosures(None, AFTER_CLOSE) == (None, None)


def test_good_news() -> None:
    def news(*titles: str) -> list[dict]:
        return [{"items": [{"title": t} for t in titles]}]

    assert parse_good_news(news("평범한 소식", "신제품 공개")) is True
    assert parse_good_news(news("평범한 소식")) is False
    assert parse_good_news(news(*["평범"] * 5, "수주")) is False, "최근 5건만 본다"
    for empty in (None, [], news(), {"error": 1}):
        assert parse_good_news(empty) is None


def test_parse_trend() -> None:
    row = parse_trend(TREND)[0]
    assert (row.date, row.foreign, row.organ, row.individual, row.foreignRatio) == (TODAY, 1000, -500, -500, 51.2)
    assert parse_trend([{"bizdate": TODAY}])[0].foreign is None
    assert parse_trend(None) == []


def test_parse_bars_drops_invalid_and_sorts() -> None:
    rows = chart_rows(3)
    rows[1]["openPrice"] = 0
    assert [b.date for b in parse_bars(rows[::-1])] == [rows[0]["localDate"], TODAY]
    assert parse_bars([]) is None
    assert parse_bars({"code": "error"}) is None


def test_index_bars_follow_original_conversion() -> None:
    """원본 fetchIndexBarsRaw: 가격이 0 인 봉도 남기고 정렬하지 않으며 Number() 규칙으로 바꾼다."""
    rows = chart_rows(4)[::-1]
    rows[0]["openPrice"] = 0
    rows[1] |= {"closePrice": None, "accumulatedTradingVolume": "-"}
    rows[2]["closePrice"] = "1,234"
    del rows[3]["closePrice"]
    bars = fetch_index_bars(FakeNaver([], index=rows), "KOSPI", AFTER_CLOSE)
    assert [b.date for b in bars] == [r["localDate"] for r in rows]
    assert (bars[0].o, bars[0].c) == (0, 10_000)
    assert (bars[1].c, bars[1].v) == (0, 0)
    assert math.isnan(bars[2].c) and math.isnan(bars[3].c)
    for empty in ([], None, {"code": "error"}):
        assert parse_index_bars(empty) is None


@pytest.mark.parametrize("close", [0, "오류"])
def test_unusable_index_close_leaves_relative_strength_unknown(close: object) -> None:
    rows = chart_rows(100)
    bars = parse_bars(rows)
    assert _relative_strength(bars, parse_index_bars(rows)) == 0
    broken = [*rows[:-1], {**rows[-1], "closePrice": close}]
    assert _relative_strength(bars, parse_index_bars(broken)) is None


def test_risk_free_is_never_claimed() -> None:
    """관리·환기 지정 여부는 확인할 수 없어 True 가 될 수 없다."""
    bad = [{"title": "횡령 혐의 발생", "datetime": "2026-12-01 09:00:00"}]

    def risk_free(name: str, disclosure: list | None) -> bool | None:
        return build_extra(CODE, name, {"disclosure": disclosure}, None, AFTER_CLOSE).finance.riskFree

    assert risk_free("가나", []) is None
    assert risk_free("가나", None) is None
    assert risk_free("가나", bad) is False
    assert risk_free("가나스팩", []) is False


def test_name_rules() -> None:
    assert is_spac("하나스팩") and not is_spac("스페코")
    assert is_preferred("005935", "삼성전자우") and not is_preferred("005930", "삼성전자")


# ── 장중 당일봉 ──


@pytest.mark.parametrize(("status", "clock", "excluded"), [
    ("OPEN", "16:00", True), ("CLOSE", "15:29", True), ("CLOSE", "15:30", False),
])
def test_unconfirmed_bar(status: str, clock: str, excluded: bool) -> None:
    now = datetime.fromisoformat(f"2026-12-28T{clock}:00+09:00")
    bars = parse_bars(chart_rows(5))
    kept, dropped = drop_unconfirmed(bars, status, now)
    assert dropped is excluded and len(kept) == (4 if excluded else 5)
    past = bars[:-1]
    assert drop_unconfirmed(past, status, now) == (past, False)


# ── 수집과 캐시 ──


def _collect(naver: FakeNaver, tmp_path: Path, now: datetime = AFTER_CLOSE) -> StockInput:
    index = {"KOSPI": fetch_index_bars(naver, "KOSPI", now)}
    return collect_stock(naver, RawCache(tmp_path / "judge"), tmp_path / "ohlcv", index, CODE, now)


def _naver(**overrides) -> FakeNaver:
    return FakeNaver([ranking_row(CODE, "가나")], **overrides)


def _write_parquet(tmp_path: Path, rows: list[dict], saved_at: datetime = AFTER_CLOSE) -> None:
    frame = pd.DataFrame(
        {
            "open": [r["openPrice"] for r in rows], "high": [r["highPrice"] for r in rows],
            "low": [r["lowPrice"] for r in rows], "close": [r["closePrice"] for r in rows],
            "volume": [r["accumulatedTradingVolume"] for r in rows],
        },
        index=pd.to_datetime([r["localDate"] for r in rows]), dtype=float,
    )
    OhlcvDiskCache(tmp_path / "ohlcv").write(CODE, "1D", frame)
    os.utime(tmp_path / "ohlcv" / "1D" / f"{CODE}.parquet", (saved_at.timestamp(),) * 2)


def test_parquet_cache_replaces_chart_request(tmp_path: Path) -> None:
    rows = chart_rows(450)
    _write_parquet(tmp_path, rows)
    naver = _naver()
    result = _collect(naver, tmp_path)
    assert result.bars_source == "cache"
    assert result.bars == parse_bars(rows)
    assert not any("/domestic/item/" in url for url in naver.calls)


def _split_rows() -> list[dict]:
    rows = chart_rows(450)
    for row in rows[:200]:
        for key in ("openPrice", "highPrice", "lowPrice", "closePrice"):
            row[key] *= 5
    return rows


@pytest.mark.parametrize(("rows", "saved_at", "overrides"), [
    (chart_rows(399), AFTER_CLOSE, {}),
    (chart_rows(450, last="20261225"), AFTER_CLOSE, {}),
    (chart_rows(450), INTRADAY, {}),
    (chart_rows(450), AFTER_CLOSE, {"basic": {"stockName": "가나", "closePrice": "10,010"}}),
    (_split_rows(), AFTER_CLOSE, {}),
    (chart_rows(450), AFTER_CLOSE, {"index": None}),
], ids=["봉 부족", "최신 거래일 없음", "장중에 저장", "종가 불일치", "분할 전 가격", "지수 조회 실패"])
def test_unreliable_parquet_falls_back_to_chart(tmp_path: Path, rows, saved_at, overrides) -> None:
    _write_parquet(tmp_path, rows, saved_at)
    result = _collect(_naver(**overrides), tmp_path)
    assert result.bars_source == "chart" and len(result.bars) == 300


def test_corrupt_parquet_is_left_untouched(tmp_path: Path) -> None:
    """판정 배치는 Job A 의 캐시를 옮기거나 고치지 않는다."""
    _write_parquet(tmp_path, chart_rows(450))
    path = tmp_path / "ohlcv" / "1D" / f"{CODE}.parquet"
    path.write_bytes(b"PAR1 broken")
    assert _collect(_naver(), tmp_path).bars_source == "chart"
    assert list(path.parent.iterdir()) == [path]
    assert path.read_bytes() == b"PAR1 broken"


def test_missing_cache_root_is_not_created(tmp_path: Path) -> None:
    assert _collect(_naver(), tmp_path).bars_source == "chart"
    assert not (tmp_path / "ohlcv").exists()


@pytest.mark.parametrize("column", ["open", "high", "low", "close", "volume", None])
def test_parquet_with_wrong_shape_falls_back_to_chart(tmp_path: Path, column: str | None) -> None:
    """column 이 None 이면 날짜 index 가 없는 파일."""
    _write_parquet(tmp_path, chart_rows(450))
    path = tmp_path / "ohlcv" / "1D" / f"{CODE}.parquet"
    frame = pd.read_parquet(path)
    (frame.drop(columns=column) if column else frame.reset_index(drop=True)).to_parquet(path)
    os.utime(path, (AFTER_CLOSE.timestamp(),) * 2)
    result = _collect(_naver(), tmp_path)
    assert result.bars_source == "chart" and len(result.bars) == 300


def test_intraday_uses_previous_close_from_either_source(tmp_path: Path) -> None:
    basic = {"stockName": "가나", "closePrice": "10,300", "marketStatus": "OPEN"}
    chart = _collect(_naver(basic=basic), tmp_path, INTRADAY)
    _write_parquet(tmp_path, chart_rows(450), INTRADAY)  # 14:00 잡이 남긴 당일 봉 포함
    cached = _collect(_naver(basic=basic), tmp_path, INTRADAY)
    assert (chart.bars_source, cached.bars_source) == ("chart", "cache")
    for result in (chart, cached):
        assert result.intraday_excluded
        assert result.bars[-1].date == "20261225"
        assert result.current_price == 10_300


def test_failed_items_stay_unknown(tmp_path: Path) -> None:
    failures = dict.fromkeys(
        ("integration", "trend", "disclosure", "news", "finance/annual", "finance/quarter", "index"),
    )
    result = _collect(_naver(**failures), tmp_path)
    assert set(result.missing) == {*CACHED_ITEMS, "index_bars"}
    extra = result.extra
    assert (extra.trend, extra.badDisclosure, extra.goodNews, extra.indexBars) == ([], None, None, None)
    assert extra.finance.per is None and extra.finance.treasuryDisclosure is None
    assert not (tmp_path / "judge").exists(), "실패는 캐시하지 않는다"


@pytest.mark.parametrize(("item", "message"), [("basic", "기본 정보"), ("chart", "일봉")])
def test_missing_essentials_raise(tmp_path: Path, item: str, message: str) -> None:
    with pytest.raises(CollectError, match=message):
        _collect(_naver(**{item: None}), tmp_path)


def test_only_unconfirmed_bar_raises(tmp_path: Path) -> None:
    with pytest.raises(CollectError, match="확정된 일봉"):
        _collect(_naver(chart=chart_rows(1)), tmp_path, INTRADAY)


def test_raw_cache_ttl(tmp_path: Path) -> None:
    cache, naver = RawCache(tmp_path), _naver()

    def requested(minutes: int) -> int:
        naver.calls.clear()
        fetch_raw_items(naver, cache, CODE, AFTER_CLOSE + timedelta(minutes=minutes))
        return len(naver.calls)

    assert requested(0) == 6
    assert requested(29) == 0
    assert requested(30) == 4, "재무 두 건은 아직 유효하다"
    assert requested(20 * 60) == 6


def test_expired_cache_is_not_used_when_refetch_fails(tmp_path: Path) -> None:
    cache = RawCache(tmp_path)
    fetch_raw_items(_naver(), cache, CODE, AFTER_CLOSE)
    raw = fetch_raw_items(_naver(trend=None), cache, CODE, AFTER_CLOSE + timedelta(hours=1))
    assert raw["trend"] is None and raw["integration"] == INTEGRATION


@pytest.mark.parametrize("content", ["{깨짐", "[]", json.dumps({"trend": "x"})])
def test_corrupt_raw_cache_is_refetched(tmp_path: Path, content: str) -> None:
    (tmp_path / f"{CODE}.json").write_text(content, encoding="utf-8")
    assert fetch_raw_items(_naver(), RawCache(tmp_path), CODE, AFTER_CLOSE)["trend"] == TREND


# ── HTTP client ──


class _Response:
    def __init__(self, status: int, body: object = None) -> None:
        self.status_code, self._body, self.ok = status, body, status < 400

    def json(self) -> object:
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


@pytest.mark.parametrize(("responses", "want", "calls"), [
    ([_Response(200, {"a": 1})], {"a": 1}, 1),
    ([_Response(503), _Response(200, [1])], [1], 2),
    ([requests.Timeout(), _Response(200, [1])], [1], 2),
    ([_Response(429), _Response(429)], None, 2),
    ([_Response(404, {"error": 1})], None, 1),
    ([_Response(200, ValueError("html"))], None, 1),
])
def test_client_retry(monkeypatch: pytest.MonkeyPatch, responses: list, want, calls: int) -> None:
    seen = []

    def get(url: str, headers: dict, timeout: float) -> _Response:
        seen.append(timeout)
        response = responses[len(seen) - 1]
        if isinstance(response, Exception):
            raise response
        return response

    monkeypatch.setattr(client_module, "RETRY_DELAY_SEC", 0)
    monkeypatch.setattr(client_module.requests, "get", get)
    assert NaverJudgeClient().fetch_json("https://example.test") == want
    assert seen == [client_module.REQUEST_TIMEOUT_SEC] * calls


def test_client_rechecks_deadline_after_retry_delay(monkeypatch: pytest.MonkeyPatch) -> None:
    """첫 요청이 9.8초에 실패하면 0.5초 쉰 뒤에는 제한 시간 10초가 지나 있다."""
    clock, calls = [0.0], []

    def sleep(seconds: float) -> None:
        clock[0] += seconds

    def get(url: str, **_: object) -> _Response:
        calls.append(url)
        clock[0] = 9.8
        return _Response(503)

    monkeypatch.setattr(client_module, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=sleep))
    monkeypatch.setattr(client_module.requests, "get", get)
    assert NaverJudgeClient(max_seconds=10).fetch_json("https://example.test") is None
    assert len(calls) == 1


def test_client_stops_after_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(client_module.requests, "get", lambda *a, **k: pytest.fail("요청하면 안 된다"))
    assert NaverJudgeClient(max_seconds=0).fetch_json("https://example.test") is None
