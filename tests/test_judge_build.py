"""scripts/build_judge.py: 출력 스키마, 부분 실패, 기존 파일 보존."""
from __future__ import annotations

import json
import stat
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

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
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, naver: FakeNaver, now: datetime = AFTER_CLOSE,
) -> tuple[int, Path]:
    clock = SimpleNamespace(now=lambda tz: now, strptime=datetime.strptime)
    monkeypatch.setattr(build_judge, "datetime", clock)
    monkeypatch.setattr(build_judge, "NaverJudgeClient", lambda max_seconds: naver)
    code = build_judge.main(["--data-dir", str(tmp_path / "data"), "--cache-root", str(tmp_path / ".cache")])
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
        "bars_source", "missing_inputs", "core_parts",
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
    assert set(stock["plan"]) == {"entry", "stop", "target", "rr", "target_estimated"}
    assert stock["plan"]["stop"] < stock["plan"]["entry"] < stock["plan"]["target"]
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

    monkeypatch.setattr("core.judge_data.collect.os.replace", fail)
    with pytest.raises(OSError, match="디스크"):
        _run(monkeypatch, tmp_path, FakeNaver(STOCKS[:1]))
    assert path.read_bytes() == before
    assert not list(path.parent.glob(".judge_screen*"))


def test_votes_always_sum_to_24() -> None:
    verdicts = ["매수", "중립", "매도 근거 약함", "매도", "판단 유보", "과다"]
    votes = build_judge.count_votes(SimpleNamespace(verdict=v) for v in verdicts)
    assert votes == {"buy": 1, "neutral": 2, "sell": 1, "hold": 2}


@pytest.mark.parametrize("now,expected", [(INTRADAY, False), (AFTER_CLOSE, True)])
def test_confirmed_kospi(monkeypatch, tmp_path, now, expected):
    _, path = _run(monkeypatch, tmp_path, FakeNaver(STOCKS), now)
    cache = _load(path.parent / "judge_cache/KOSPI.json")
    assert cache and ("20261228" in cache) == expected
