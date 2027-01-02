"""scripts/build_judge.py: 출력 스키마, 부분 실패, 기존 파일 보존."""
from __future__ import annotations

import json
import stat
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from core.judge import compute
from core.plan_judgments import build_candidate
from core.plan_ledger import new_records
from scripts import build_judge
from tests.fixtures_judge_data import (
    AFTER_CLOSE,
    INTRADAY,
    FakeNaver,
    chart_rows,
    ranking_row,
)

STOCKS = [
    ranking_row("000010", "가나", volume=300),
    ranking_row("000020", "다라", volume=200),
    ranking_row("000030", "마바", volume=100),
    ranking_row("000040", "사아스팩"),
]


def _run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, naver: FakeNaver, now: datetime = AFTER_CLOSE, *extra: str,
) -> tuple[int, Path]:
    clock = SimpleNamespace(now=lambda tz: now, strptime=datetime.strptime)
    monkeypatch.setattr(build_judge, "datetime", clock)
    monkeypatch.setattr(build_judge, "create_judge_collector", lambda max_seconds: naver)
    code = build_judge.main(["--data-dir", str(tmp_path / "data"), "--cache-root", str(tmp_path / ".cache"), *extra])
    return code, tmp_path / "data" / "judge_screen.json"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def test_output_schema(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    code, path = _run(monkeypatch, tmp_path, FakeNaver(STOCKS))
    payload = _load(path)

    assert code == 0
    assert set(payload) == {"schema_version", "generated_at", "universe", "algorithms", "stocks", "failed"}
    assert payload["generated_at"] == "2026-12-28T16:45:00+09:00"
    assert payload["failed"] == []
    universe = payload["universe"]
    assert (universe["count"], universe["intersection_count"], universe["excluded_count"]) == (3, 4, 1)
    assert universe["excluded"] == {"etf": 0, "preferred": 0, "spac": 1, "low_price": 0}
    assert universe["partial"] is False

    stock = next(s for s in payload["stocks"] if s["code"] == "000010")
    assert set(stock) == {
        "code", "name", "market", "price", "pct_change", "volume_rank", "market_cap_rank", "score", "verdict",
        "stage", "stage_name", "stage_sub", "matched", "unknown", "votes24", "masters", "plan", "plan_reason", "checklist",
        "supports", "resistances", "breakout_line", "exclusions", "judges", "base_date", "intraday_excluded",
        "bars_source", "missing_inputs", "core_parts", "input_hash", "metrics",
            "price_as_of", "price_source", "change_pct_verified",
    }
    assert stock["breakout_line"] is None or stock["breakout_line"] > 0
    assert (stock["name"], stock["market"], stock["price"], stock["pct_change"]) == ("가나", "KOSPI", 10_000, -0.35)
    assert (stock["base_date"], stock["missing_inputs"]) == ("2026-12-28", [])
    assert {"K17", "K49"} <= set(stock["matched"])  # 정배열, 자사주 취득 공시
    assert {"K25", "K26", "K29", "K45", "K50"} <= set(stock["unknown"])
    assert set(stock["votes24"]) == {"buy", "neutral", "sell", "hold"} and sum(stock["votes24"].values()) == 24
    masters = stock["masters"]
    assert isinstance(masters.pop("representative"), str) and sum(masters.values()) == 12
    assert stock["plan_reason"] is None
    assert set(stock["plan"]) == {
        "entry", "stop", "target", "rr", "rr_label", "target_estimated", "trade_allowed", "block_reasons",
    }
    assert stock["plan"]["stop"] < stock["plan"]["entry"] < stock["plan"]["target"]
    assert stock["plan"]["trade_allowed"] is (not stock["plan"]["block_reasons"])
    assert all(set(c) == {"label", "ok"} for c in stock["checklist"])
    assert stock["supports"] and all(set(x) == {"price", "strength"} for x in stock["supports"])
    assert [j["no"] for j in stock["judges"]] == list(range(1, 25))
    assert set(stock["judges"][0]) == {"no", "name", "group", "verdict", "confidence", "reason"}


@pytest.mark.parametrize(("overrides", "flow_skipped"), [({}, False), ({"000010/trend": None}, True)])
def test_core_parts_are_written(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, overrides: dict, flow_skipped: bool,
) -> None:
    payload = _load(_run(monkeypatch, tmp_path, FakeNaver(STOCKS[:1], **overrides))[1])
    [stock] = payload["stocks"]
    parts = stock["core_parts"]
    assert {combo: len(items) for combo, items in parts.items()} == {"R1": 4, "R5": 4, "R3": 4, "R4": 3}
    assert all(set(p) == {"label", "ok"} for items in parts.values() for p in items)
    for combo, items in parts.items():
        assert (combo in stock["matched"]) is all(p["ok"] is True for p in items)
    for combo in ("R3", "R4"):
        assert parts[combo][-1]["label"].endswith("(데이터 없으면 미적용)") is flow_skipped


def test_algorithm_counts_match_stocks(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    payload = _load(_run(monkeypatch, tmp_path, FakeNaver(STOCKS))[1])
    algorithms = payload["algorithms"]
    assert len(algorithms) == 77
    kinds = [a["kind"] for a in algorithms]
    assert [kinds.count(k) for k in ("core", "strategy", "condition")] == [4, 23, 50]
    for a in algorithms:
        assert a["matched_count"] == sum(a["id"] in s["matched"] for s in payload["stocks"])
        assert a["unknown_count"] == sum(a["id"] in s["unknown"] for s in payload["stocks"])
        assert (a["evidence"] is not None) is (a["kind"] == "core")
        if not a["computable"]:
            assert (a["matched_count"], a["unknown_count"]) == (0, 3)


def test_partial_failures_are_reported(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    broken_bars = chart_rows(30)
    broken_bars[5]["localDate"] = "날짜아님"
    naver = FakeNaver(STOCKS, **{"000020/basic": None, "000030/chart": broken_bars, "000010/trend": None})
    code, path = _run(monkeypatch, tmp_path, naver)
    payload = _load(path)

    assert code == 0
    assert payload["universe"]["count"] == 3
    [stock] = payload["stocks"]
    assert (stock["code"], stock["missing_inputs"]) == ("000010", ["trend"])
    assert {"K04", "K23", "K24", "K27"} <= set(stock["unknown"]), "수급이 없으면 미충족이 아니라 확인 불가"
    assert [(f["code"], f["name"]) for f in payload["failed"]] == [("000020", "다라"), ("000030", "마바")]
    assert payload["failed"][0]["reason"] == "기본 정보 조회 실패"
    assert payload["failed"][1]["reason"].startswith("판정 오류")


@pytest.mark.parametrize(("status", "price", "now", "want"), [
    ("OPEN", "10,300", INTRADAY, 3.0),
    ("OPEN", "10,000", INTRADAY, 0),
    ("CLOSE", "10,300", AFTER_CLOSE, 3.0),
    ("CLOSE", "10,000", AFTER_CLOSE, -0.35),
], ids=["장중", "장중 보합", "마감 뒤 차트 지연", "휴장일"])
def test_change_when_chart_has_no_bar_for_today(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, status: str, price: str, now: datetime, want: float,
) -> None:
    """오늘(28일) 봉이 없으면 24일 종가 10,000 이 전일 종가다. 휴장일은 24일의 등락률을 그대로 쓴다."""
    basic = {"stockName": "가나", "closePrice": price, "marketStatus": status}
    rows = chart_rows(300, last="20261224")
    naver = FakeNaver(STOCKS[:1], basic=basic, chart=rows, index=rows)
    [stock] = _load(_run(monkeypatch, tmp_path, naver, now)[1])["stocks"]
    assert (stock["pct_change"], stock["base_date"], stock["intraday_excluded"]) == (want, "2026-12-24", False)


def test_intraday_change_is_measured_from_last_confirmed_close(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
    basic = {"stockName": "가나", "closePrice": "10,035", "marketStatus": "OPEN"}
    payload = _load(_run(monkeypatch, tmp_path, FakeNaver(STOCKS[:1], basic=basic), INTRADAY)[1])
    [stock] = payload["stocks"]
    assert stock["intraday_excluded"] is True
    assert (stock["price"], stock["pct_change"], stock["base_date"]) == (10_035, 0, "2026-12-25")


@pytest.mark.parametrize("overrides", [
    {"quantTop": None}, {"basic": None}, {"quantTop": {"stocks": []}},
], ids=["순위 실패", "전 종목 실패", "순위 0건"])
def test_total_failure_keeps_previous_file(monkeypatch, tmp_path: Path, overrides: dict) -> None:
    output = tmp_path / "data" / "judge_screen.json"
    output.parent.mkdir()
    output.write_text("이전 결과", encoding="utf-8")
    code, _ = _run(monkeypatch, tmp_path, FakeNaver(STOCKS, **overrides))
    assert code == 1
    assert output.read_text(encoding="utf-8") == "이전 결과"


def test_output_is_written_atomically(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _, path = _run(monkeypatch, tmp_path, FakeNaver(STOCKS))
    before = path.read_bytes()
    assert not list(path.parent.glob(".judge_screen*"))
    assert path.stat().st_mode & stat.S_IRUSR

    def fail(source: Path, target: Path) -> None:
        raise OSError("디스크 오류")

    monkeypatch.setattr("core.store.files.os.replace", fail)
    with pytest.raises(OSError, match="디스크"):
        _run(monkeypatch, tmp_path, FakeNaver(STOCKS[:1]))
    assert path.read_bytes() == before
    assert not list(path.parent.glob(".judge_screen*"))


def test_close_batch_saves_history_with_inputs(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _, path = _run(monkeypatch, tmp_path, FakeNaver(STOCKS), AFTER_CLOSE, "--save-history")
    [saved] = (path.parent / "judge_history").iterdir()
    assert saved.name == "2026-12-28.json"
    history, screen = _load(saved), _load(path)
    assert {k: history[k] for k in screen} == screen
    assert "inputs" not in screen and history["date"] == "2026-12-28"
    assert set(history["inputs"]) == {s["code"] for s in screen["stocks"]}
    item = history["inputs"]["000010"]
    assert set(item) == {"last_bar", "bars_count", "bars_from", "metrics", "extra"}
    assert (item["last_bar"]["date"], item["last_bar"]["c"], item["bars_count"]) == ("20261228", 10_000, 300)
    assert item["metrics"]["ma20"] and len(item["extra"]["trend"]) == 5 and "indexBars" not in item["extra"]
    assert item["extra"]["finance"]["per"] == 12.34
    # 무기한 보존의 근거: 종목당 12KB 이하면 500종목이어도 하루 6MB, 1년(약 245거래일) 1.5GB 이하다
    size = len(saved.read_bytes()) - len(json.dumps(history["algorithms"], ensure_ascii=False).encode())
    assert size / len(history["stocks"]) < 12_000


def test_history_failure_does_not_stop_close_batch(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def fail(*args: object) -> None:
        raise OSError("디스크 오류")

    monkeypatch.setattr(build_judge, "save_history", fail)
    code, path = _run(monkeypatch, tmp_path, FakeNaver(STOCKS), AFTER_CLOSE, "--save-history")
    assert code == 0 and len(_load(path)["stocks"]) == 3


def test_intraday_and_deploy_runs_keep_closing_history(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """옵션 없는 재생성은 저장하지 않고, 옵션이 있어도 장중이면 저장하지 않는다. 마감 재실행만 교체한다."""
    _, path = _run(monkeypatch, tmp_path, FakeNaver(STOCKS), AFTER_CLOSE, "--save-history")
    saved = path.parent / "judge_history" / "2026-12-28.json"
    before = saved.read_bytes()
    one = FakeNaver(STOCKS[:1])
    _run(monkeypatch, tmp_path, one, INTRADAY)
    _run(monkeypatch, tmp_path, one, INTRADAY, "--save-history")
    _run(monkeypatch, tmp_path, one, AFTER_CLOSE)
    assert len(_load(path)["stocks"]) == 1
    assert saved.read_bytes() == before
    _run(monkeypatch, tmp_path, one, AFTER_CLOSE, "--save-history")
    assert len(_load(saved)["stocks"]) == 1


def test_screen_carries_hash_of_judged_plan(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """화면 파일의 해시가 판정 후보·원장이 마감본에서 계산하는 값과 같고, 계획이 바뀌면 달라진다."""
    _, path = _run(monkeypatch, tmp_path, FakeNaver(STOCKS), AFTER_CLOSE, "--save-history")
    screen, history = _load(path), _load(path.parent / "judge_history" / "2026-12-28.json")
    hashes = {s["code"]: s["input_hash"] for s in screen["stocks"]}
    assert hashes["000010"] == next(r for r in new_records(history, "2026-12-28") if r["code"] == "000010")["input_hash"]
    for stock in history["stocks"]:
        assert hashes[stock["code"]] == (build_candidate(stock)["input_hash"] if stock["plan"] else None)

    basic = {"stockName": "가나", "closePrice": "10,035", "marketStatus": "OPEN"}
    _run(monkeypatch, tmp_path, FakeNaver(STOCKS[:1], basic=basic), INTRADAY)
    assert _load(path)["stocks"][0]["input_hash"] != hashes["000010"]


def test_next_day_intraday_quote_keeps_hash(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """다음 거래일 장중 배치가 현재가와 PER 을 바꿔도 계획이 같으면 후보·원장·화면의 해시가 같다."""
    _, path = _run(monkeypatch, tmp_path, FakeNaver(STOCKS[:1]), AFTER_CLOSE, "--save-history")
    history = _load(path.parent / "judge_history" / "2026-12-28.json")
    [closing], [record] = history["stocks"], new_records(history, "2026-12-28")

    today = {**chart_rows(1, "20261229")[0], "closePrice": 10_350, "highPrice": 10_400}
    naver = FakeNaver(
        STOCKS[:1], chart=[*chart_rows(300), today],
        integration={"totalInfos": [{"code": "per", "value": "9.50배"}, {"code": "pbr", "value": "0.90배"}]},
        basic={"stockName": "가나", "closePrice": "10,350", "marketStatus": "OPEN"},
    )
    _run(monkeypatch, tmp_path, naver, datetime(2026, 12, 29, 11, 0, tzinfo=AFTER_CLOSE.tzinfo))
    [live] = _load(path)["stocks"]
    assert (live["base_date"], live["price"], live["pct_change"]) == ("2026-12-28", 10_350, 3.5)
    assert live["price"] != closing["price"] and live["matched"] != closing["matched"]
    assert live["input_hash"] == record["input_hash"] == build_candidate(closing)["input_hash"]


def test_stock_without_plan_has_no_hash(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def without_plan(*args: object) -> object:
        return replace(compute(*args), plan=None, plan_reason="사유")

    monkeypatch.setattr(build_judge, "compute", without_plan)
    [stock] = _load(_run(monkeypatch, tmp_path, FakeNaver(STOCKS[:1]))[1])["stocks"]
    assert (stock["plan"], stock["input_hash"]) == (None, None)


@pytest.mark.parametrize(("ledger", "replaced"), [
    ('{"last_run_date": "2026-12-24"}', True), ('{"last_run_date": "2026-12-28"}', False),
    ('{"last_run_date": null}', False), ("{", False),
], ids=["정산 전", "정산 뒤", "정산일 없음", "손상"])
def test_settled_history_is_immutable(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, ledger: str, replaced: bool,
) -> None:
    """정산한 뒤 마감 배치를 다시 실행해도 판정 후보와 원장이 같은 계획을 본다."""
    _, path = _run(monkeypatch, tmp_path, FakeNaver(STOCKS), AFTER_CLOSE, "--save-history")
    saved = path.parent / "judge_history" / "2026-12-28.json"
    before = saved.read_bytes()
    (path.parent / "plan_ledger.json").write_text(ledger, encoding="utf-8")
    code, _ = _run(monkeypatch, tmp_path, FakeNaver(STOCKS[:1]), AFTER_CLOSE, "--save-history")
    assert code == 0 and len(_load(path)["stocks"]) == 1, "화면용 파일은 교체한다"
    assert (saved.read_bytes() != before) is replaced


def test_history_is_saved_when_missing_even_if_ledger_is_corrupt(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "plan_ledger.json").write_text("{", encoding="utf-8")
    _, path = _run(monkeypatch, tmp_path, FakeNaver(STOCKS), AFTER_CLOSE, "--save-history")
    assert (path.parent / "judge_history" / "2026-12-28.json").exists()


@pytest.mark.parametrize("day", [26, 25], ids=["토요일", "성탄절"])
def test_history_is_not_saved_on_closed_days(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, day: int) -> None:
    now = AFTER_CLOSE.replace(day=day)
    code, path = _run(monkeypatch, tmp_path, FakeNaver(STOCKS), now, "--save-history")
    assert code == 0 and path.exists()
    assert not (path.parent / "judge_history").exists()


def test_votes_always_sum_to_24() -> None:
    verdicts = ["매수", "중립", "매도 근거 약함", "매도", "판단 유보", "과다"]
    votes = build_judge.count_votes(SimpleNamespace(verdict=v) for v in verdicts)
    assert votes == {"buy": 1, "neutral": 2, "sell": 1, "hold": 2}


@pytest.mark.parametrize("now,expected", [(INTRADAY, False), (AFTER_CLOSE, True)])
def test_confirmed_kospi(monkeypatch, tmp_path, now, expected):
    _, path = _run(monkeypatch, tmp_path, FakeNaver(STOCKS), now)
    cache = _load(path.parent / "judge_cache/KOSPI.json")
    assert cache and ("20261228" in cache) == expected
