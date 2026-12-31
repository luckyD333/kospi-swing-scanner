"""후보 단계·AI 통과 필터·신뢰도 정렬 (이슈 5)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from app.main import app
from app.services.candidates import build_candidates, filter_candidates
from httpx import ASGITransport, AsyncClient


def _stock(code: str, name: str, score: float, **overrides: Any) -> dict[str, Any]:
    return {
        "code": code, "name": name, "price": 10000, "pct_change": 1.0, "score": score,
        "verdict": "관심", "exclusions": [], "matched": [], "unknown": [],
        "base_date": "2026-12-31", **overrides,
    }


SCREEN = {
    "status": "ok", "generated_at": "2026-12-31T15:30:00+09:00",
    "algorithms": [{"id": "R1", "name": "핵심조합1"}],
    "stocks": [
        _stock("000001", "가", 90, matched=["R1"]),
        _stock("000002", "나", 80, core_parts={
            "R1": [{"label": "추세", "ok": True}, {"label": "거래량", "ok": False}],
        }),
        _stock("000003", "다", 85, core_parts={
            "R1": [{"label": "추세", "ok": True}, {"label": "거래량", "ok": False}],
        }),
        _stock("000004", "라", 70, exclusions=["과열"], matched=["R1"]),
        _stock("000005", "마", 95, matched=["R1"]),  # 확정 신호라 후보 제외
    ],
}
LLM = {"000002": {"status": "valid", "confidence": 60.0},
       "000003": {"status": "valid", "confidence": 90.0}}


def test_filter_stage_and_counts() -> None:
    built = build_candidates(SCREEN, confirmed=["000005"])
    assert built is not None
    assert built["counts"] == {
        "analyzed": 5, "confirmed": 1, "met": 1, "imminent": 2,
        "preparing": 0, "interest": 0,
    }
    # 단계 안 기본 순서는 점수순이다.
    assert [c["stock"]["code"] for c in built["stages"]["imminent"]] == ["000003", "000002"]
    only_met = filter_candidates(built, stage="1")
    assert [c["stock"]["code"] for c in only_met["stages"]["met"]] == ["000001"]
    assert only_met["stages"]["imminent"] == []


def test_ai_pass_and_confidence_sort() -> None:
    built = build_candidates(SCREEN, confirmed=["000005"])
    assert built is not None
    passed = filter_candidates(built, ai_pass=True, llm=LLM)
    assert [c["stock"]["code"] for c in passed["stages"]["imminent"]] == ["000003", "000002"]
    assert passed["stages"]["met"] == []
    by_confidence = filter_candidates(built, sort="confidence", llm=LLM)
    assert [c["stock"]["code"] for c in by_confidence["stages"]["imminent"]] == [
        "000003", "000002",
    ]


@pytest.fixture()
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    (tmp_path / "signals.json").write_text(json.dumps({
        "generated_at": "2026-12-31T15:30:00+09:00",
        "signals": [{
            "ticker": "000005", "name": "마",
            "strategy": {"id": "strategy_one_d_v2", "label": "S1", "timeframe": "1D"},
            "live_quote": {"current_price": 10000, "change_pct": 1.0},
            "ranking": {"rank": 1, "signal_strength": 90},
            "signal_status": "VALID", "trade_plan": {},
        }],
    }, ensure_ascii=False))
    (tmp_path / "judge_screen.json").write_text(json.dumps(
        {**SCREEN, "universe": {"count": 5}, "failed": []}, ensure_ascii=False))
    return tmp_path


async def test_candidates_api(data_dir: Path) -> None:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        response = await c.get("/api/candidates?stage=imminent&sort=score")
    body = response.json()
    assert response.status_code == 200
    assert body["counts"]["met"] == 1
    assert [c["stock"]["code"] for c in body["stages"]["imminent"]] == ["000003", "000002"]
    assert body["stages"]["met"] == []
