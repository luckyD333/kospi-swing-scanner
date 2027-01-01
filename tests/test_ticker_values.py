"""종목 최종 값의 수정 규칙과 저장, 종목 뉴스, 종목 목록 테스트."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from core.dates import KST, next_pre_open
from core.store import StoreError, connect, transaction
from core.store.ticker_info import read_news, read_ticker_list, replace_ticker_list, save_news
from core.store.ticker_values import (
    InvalidValuesError,
    Recommendation,
    TickerValues,
    VersionConflictError,
    apply_judgment,
    apply_recommendation,
    expire_early,
    fill_values,
    patch_values,
    read_value,
    read_values,
)

CODE = "005930"
NOW = datetime(2026, 12, 23, 10, 0, tzinfo=KST)  # 수요일
NEXT_OPEN = datetime(2026, 12, 24, 8, 10, tzinfo=KST)
AFTER_EXPIRY = NEXT_OPEN + timedelta(minutes=1)
FIRST = {"passed": True, "confidence": 62, "entry": 1000, "stop": 900, "target": 1200, "reason": "근거"}
JUDGED = NOW - timedelta(minutes=30)
JUDGMENT = TickerValues(
    passed=True, confidence=70.0, entry=1000, stop=900, target=1200, reason="판정 근거",
    judged_at=JUDGED, expires_at=NEXT_OPEN,
)


@pytest.fixture
def db(tmp_path: Path) -> Path:
    return tmp_path / "data" / "sigbora.sqlite3"


def _write(db: Path, func, *args):
    with closing(connect(db)) as conn:
        return func(conn, *args)


def _patch(db: Path, version: int, changes: dict, now: datetime = NOW) -> dict:
    return _write(db, patch_values, CODE, version, changes, now)


def _prices(value: dict) -> tuple:
    return value["stop"], value["entry"], value["target"]


@pytest.mark.parametrize(("day", "expected"), [
    (date(2026, 12, 23), datetime(2026, 12, 24, 8, 10, tzinfo=KST)),
    (date(2026, 12, 24), datetime(2026, 12, 28, 8, 10, tzinfo=KST)),  # 성탄절과 주말
    (date(2026, 12, 26), datetime(2026, 12, 28, 8, 10, tzinfo=KST)),
])
def test_다음_거래일_0810(day: date, expected: datetime) -> None:
    assert next_pre_open(day) == expected


def test_조회는_DB_를_만들지_않고_값이_없으면_버전_0이다(db: Path) -> None:
    value = read_value(db, CODE, NOW)
    assert (value["version"], value["passed"], value["expired"], value["prices_valid"]) == (0, None, False, False)
    assert read_values(db, NOW) == {}
    assert read_news(db, CODE) == read_ticker_list(db) == []
    assert not db.exists()
    db.parent.mkdir()
    db.touch()  # 표가 없는 DB
    assert read_value(db, CODE, NOW)["version"] == 0
    assert db.stat().st_size == 0


def test_손상된_DB_는_값_없음으로_보지_않는다(db: Path) -> None:
    db.parent.mkdir()
    db.write_bytes(b"not a database" * 100)
    with pytest.raises(StoreError):
        read_value(db, CODE, NOW)


def test_처음_넣고_일부만_고친다(db: Path) -> None:
    first = _patch(db, 0, FIRST)
    assert first["version"] == 1
    assert first["prices_valid"]
    assert first["expires_at"] == NEXT_OPEN.isoformat()
    later = NOW + timedelta(hours=1)
    second = _patch(db, 1, {"target": 1300}, later)
    assert second == {**first, "version": 2, "target": 1300}  # 판정 시각과 만료도 그대로
    assert read_value(db, CODE, later) == second
    cleared = _patch(db, 2, {"stop": None}, later)
    assert cleared == {**second, "version": 3, "stop": None, "prices_valid": False}
    assert _patch(db, 3, {"target": 1300}, later)["version"] == 3  # 같은 값이면 버전도 그대로


def test_여러_종목을_요청한_코드로_돌려준다(db: Path) -> None:
    _write(db, patch_values, "0001a0", 0, FIRST, NOW)
    values = read_values(db, NOW, ["0001a0", "000660"])
    assert {code: value["version"] for code, value in values.items()} == {"0001a0": 1, "000660": 0}
    assert list(read_values(db, NOW)) == ["0001A0"]


def test_옛_버전이면_현재_값을_알리고_바꾸지_않는다(db: Path) -> None:
    _patch(db, 0, FIRST)
    current = _patch(db, 1, {"target": 1300})
    with pytest.raises(VersionConflictError) as caught:
        _patch(db, 1, {"target": 1400})
    assert caught.value.current == current == read_value(db, CODE, NOW)


def test_동시에_처음_보내면_하나만_저장한다(db: Path) -> None:
    connect(db).close()

    def send(confidence: int) -> dict | None:
        try:
            return _patch(db, 0, {**FIRST, "confidence": confidence})
        except VersionConflictError:
            return None

    with ThreadPoolExecutor(8) as pool:
        saved = [value for value in pool.map(send, range(8)) if value]
    assert saved == [read_value(db, CODE, NOW)]
    assert saved[0]["version"] == 1


@pytest.mark.parametrize("changes", [
    {}, {"unknown": 1}, {"judged_at": NOW},
    {"target": 950}, {"stop": 1000}, {"entry": None, "stop": 1200},
    {"target": 0}, {"target": -1}, {"target": 1300.0}, {"target": True}, {"target": 1_000_000_001},
    {"confidence": 100.1}, {"confidence": -1}, {"score": float("nan")}, {"score": float("inf")},
    {"score": True}, {"confidence": 10**400}, {"passed": None}, {"passed": 1}, {"reason": "가" * 501},
    {"expires_at": None}, {"expires_at": NOW}, {"expires_at": datetime(2027, 1, 1)},
])
def test_규칙에_맞지_않으면_바꾸지_않는다(db: Path, changes: dict) -> None:
    before = _patch(db, 0, FIRST)
    with pytest.raises(InvalidValuesError):
        _patch(db, 1, changes)
    assert read_value(db, CODE, NOW) == before


def test_경계값을_받는다(db: Path) -> None:
    value = _patch(db, 0, {
        "passed": False, "confidence": 0, "score": 100, "stop": 1, "target": 1_000_000_000, "reason": "가" * 500,
    })
    assert (value["confidence"], value["score"], value["prices_valid"]) == (0, 100, False)


def test_만료된_종목은_가격을_남기고_새로_넣는_것으로_본다(db: Path) -> None:
    _patch(db, 0, FIRST)
    assert not read_value(db, CODE, NEXT_OPEN - timedelta(seconds=1))["expired"]
    expired = read_value(db, CODE, NEXT_OPEN)
    assert (expired["expired"], expired["version"], expired["confidence"]) == (True, 1, 62)
    assert _prices(expired) == _prices(read_value(db, CODE, NOW)) != (None, None, None)
    assert not expired["prices_valid"]
    with pytest.raises(InvalidValuesError, match="passed"):
        _patch(db, 1, {"target": 1300}, AFTER_EXPIRY)
    fresh = _patch(db, 1, {"passed": True, "target": 1300}, AFTER_EXPIRY)
    assert fresh["version"] == 2
    assert _prices(fresh) == (None, None, 1300)
    assert (fresh["confidence"], fresh["reason"]) == (None, None)
    assert fresh["judged_at"] == AFTER_EXPIRY.isoformat()
    assert fresh["expires_at"] == datetime(2026, 12, 28, 8, 10, tzinfo=KST).isoformat()


def test_만료_시각을_직접_정한다(db: Path) -> None:
    until = NOW + timedelta(hours=1)
    assert _patch(db, 0, {**FIRST, "expires_at": until})["expires_at"] == until.isoformat()
    assert read_value(db, CODE, until)["expired"]


def test_판정은_점수만_남기고_전체를_바꾼다(db: Path) -> None:
    _patch(db, 0, {**FIRST, "score": 55})
    failed = TickerValues(
        passed=False, entry=1000, stop=900, target=1200, reason="가" * 600, judged_at=JUDGED, expires_at=NEXT_OPEN,
    )
    _write(db, apply_judgment, CODE, failed)
    value = read_value(db, CODE, NOW)
    assert (value["version"], value["passed"], value["confidence"], value["score"]) == (2, False, None, 55)
    assert _prices(value) == (900, 1000, 1200)
    assert value["reason"] == "가" * 500


def test_가격이_없는_판정은_만료되지_않은_가격만_유지한다(db: Path) -> None:
    saved = _patch(db, 0, FIRST)
    unpriced = TickerValues(passed=False, confidence=30.0, judged_at=NOW, expires_at=NEXT_OPEN)
    _write(db, apply_judgment, CODE, unpriced)
    value = read_value(db, CODE, NOW)
    assert (value["passed"], value["confidence"], _prices(value)) == (False, 30, _prices(saved))
    late = TickerValues(passed=False, judged_at=AFTER_EXPIRY, expires_at=AFTER_EXPIRY + timedelta(days=1))
    _write(db, apply_judgment, CODE, late)
    assert _prices(read_value(db, CODE, AFTER_EXPIRY)) == (None, None, None)


def test_같은_판정은_버전을_올리지_않고_판정_시각은_새_판정을_따른다(db: Path) -> None:
    _write(db, apply_judgment, CODE, JUDGMENT)
    _write(db, apply_judgment, CODE, JUDGMENT)
    assert read_value(db, CODE, NOW)["version"] == 1
    later = TickerValues(
        passed=True, confidence=70.0, entry=1000, stop=900, target=1200, reason="판정 근거",
        judged_at=NOW, expires_at=NEXT_OPEN,
    )
    _write(db, apply_judgment, CODE, later)
    value = read_value(db, CODE, NOW)
    assert (value["version"], value["judged_at"]) == (1, NOW.isoformat())


def test_추천이_가격을_바꾸면_새로_넣은_값이라_이전_판정의_조기_만료를_받지_않는다(db: Path) -> None:
    _write(db, apply_judgment, CODE, JUDGMENT)
    rec = Recommendation(judged_at=NOW, score=80.0, entry=1010.5, stop=909.4, target=1250.0)
    _write(db, apply_recommendation, CODE, rec, NOW)
    value = read_value(db, CODE, NOW)
    assert _prices(value) == (909, 1011, 1250)
    assert (value["passed"], value["confidence"], value["score"], value["reason"]) == (True, 70, 80, None)
    assert value["judged_at"] == NOW.isoformat()
    _write(db, expire_early, CODE, JUDGED, NOW)
    assert read_value(db, CODE, NOW) == value
    _write(db, apply_recommendation, CODE, rec, NOW + timedelta(minutes=5))
    assert read_value(db, CODE, NOW) == value  # 같은 추천을 다시 받음


@pytest.mark.parametrize("prices", [
    {}, {"entry": 1010.0, "stop": 910.0}, {"entry": 900.0, "stop": 910.0, "target": 1200.0},
    {"entry": 1000.4, "stop": 1000.0, "target": 1200.0}, {"entry": 0.4, "stop": 0.3, "target": 0.5},
])
def test_세_가격이_온전하지_않은_추천은_가격과_판정_시각을_유지한다(db: Path, prices: dict) -> None:
    _write(db, apply_judgment, CODE, JUDGMENT)
    before = read_value(db, CODE, NOW)
    _write(db, apply_recommendation, CODE, Recommendation(judged_at=NOW, passed=False, confidence=40.0, **prices), NOW)
    assert read_value(db, CODE, NOW) == {
        **before, "version": 2, "passed": False, "confidence": 40, "prices_valid": False,
    }


def test_값이_없거나_만료된_종목의_추천은_이전_값과_합치지_않는다(db: Path) -> None:
    _write(db, apply_recommendation, CODE, Recommendation(judged_at=NOW, confidence=60.0), NOW)
    first = read_value(db, CODE, NOW)
    assert (first["version"], first["passed"], first["expires_at"]) == (1, True, NEXT_OPEN.isoformat())
    _write(db, apply_recommendation, CODE, Recommendation(judged_at=AFTER_EXPIRY, score=80.0), AFTER_EXPIRY)
    second = read_value(db, CODE, AFTER_EXPIRY)
    assert (second["version"], second["confidence"], second["score"], second["expired"]) == (2, None, 80, False)


def test_조기_만료는_같은_판정에서_온_값에만_적용한다(db: Path) -> None:
    _write(db, expire_early, CODE, JUDGED, NOW)  # 값이 없는 종목
    _write(db, apply_judgment, CODE, JUDGMENT)
    _patch(db, 1, {"target": 1300})
    _write(db, expire_early, CODE, JUDGED.astimezone(tz=None), NOW)  # 표기가 달라도 같은 시각
    value = read_value(db, CODE, NOW)
    assert (value["expired"], value["version"]) == (True, 3)
    _write(db, expire_early, CODE, JUDGED, NOW + timedelta(hours=1))
    assert read_value(db, CODE, NOW) == value  # 만료를 뒤로 미루지 않는다


def test_채우기는_값이_한_번도_없던_종목에만_한다(db: Path) -> None:
    _write(db, fill_values, CODE, JUDGMENT)
    first = read_value(db, CODE, AFTER_EXPIRY)
    assert (first["version"], first["expired"], first["confidence"]) == (1, True, 70)
    _write(db, fill_values, CODE, TickerValues(passed=False, judged_at=NOW, expires_at=NEXT_OPEN))
    assert read_value(db, CODE, AFTER_EXPIRY) == first


def test_열린_트랜잭션이_취소되면_함께_취소된다(db: Path) -> None:
    with closing(connect(db)) as conn:
        with pytest.raises(RuntimeError), transaction(conn):
            apply_judgment(conn, CODE, JUDGMENT)
            save_news(conn, CODE, [{"title": "제목", "url": "https://example.com", "published_at": NOW}])
            raise RuntimeError
    assert read_value(db, CODE, NOW)["version"] == 0
    assert read_news(db, CODE) == []


def test_뉴스는_같은_링크를_한_건만_남기고_최신순으로_준다(db: Path) -> None:
    def item(url: str, at: datetime, title: str = "제목") -> dict:
        return {"title": title, "url": f"https://example.com/{url}", "published_at": at}

    utc_later = datetime.fromisoformat("2026-12-23T02:00:00+00:00")  # KST 11시
    _write(db, save_news, CODE, [item("a", NOW), item("b", utc_later), item("c", NOW - timedelta(days=1))])
    _write(db, save_news, CODE, [{**item("a", NOW, "고친 제목"), "publisher": "언론사", "summary": "요약"}])
    _write(db, save_news, "000660", [item("a", NOW)])
    news = read_news(db, CODE)
    assert [row["url"][-1] for row in news] == ["b", "a", "c"]
    assert news[1] == {
        "title": "고친 제목", "url": "https://example.com/a", "publisher": "언론사", "summary": "요약",
        "published_at": "2026-12-23T01:00:00.000000+00:00",
    }
    assert len(read_news(db, CODE, limit=2)) == 2
    assert len(read_news(db, "000660")) == 1


def test_종목_목록은_전체를_바꾸고_실패하면_이전_목록을_유지한다(db: Path) -> None:
    stock = {"code": "005930", "name": "삼성전자", "market": "KOSPI", "type": "stock"}
    etf = {"code": "069500", "name": "KODEX 200", "market": "KOSPI", "type": "etf"}
    _write(db, replace_ticker_list, [stock, etf])
    _write(db, replace_ticker_list, [etf, stock])
    assert read_ticker_list(db) == [etf, stock]
    with pytest.raises(StoreError):
        _write(db, replace_ticker_list, [stock, stock])
    assert read_ticker_list(db) == [etf, stock]
