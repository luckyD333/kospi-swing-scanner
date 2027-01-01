"""GET /api/plan-candidates 는 수식 가격을 주므로 토큰이 있어야 조회할 수 있다."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from .llm_helpers import TOKEN, get

DAY = "2026-06-01"
PATHS = ("plan-candidates", f"plan-candidates?date={DAY}")


@pytest.fixture(autouse=True)
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv("MUSE_DATA_DIR", raising=False)
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SIG_BORA_INGEST_TOKEN", TOKEN)
    history = tmp_path / "judge_history"
    history.mkdir()
    (history / f"{DAY}.json").write_text(json.dumps({
        "date": DAY, "generated_at": f"{DAY}T16:10:00+09:00",
        "stocks": [{
            "code": "000010", "name": "가나", "market": "KOSPI", "base_date": DAY, "price": 10000,
            "score": 70, "stage": 4, "stage_name": "돌파", "exclusions": [],
            "plan": {"entry": 10000, "stop": 9500, "target": 11000, "rr": 2.0, "trade_allowed": True, "block_reasons": []},
        }],
    }, ensure_ascii=False), encoding="utf-8")
    return tmp_path


@pytest.mark.parametrize("path", PATHS)
async def test_token_gives_plan_prices(path: str) -> None:
    response = await get(path, TOKEN)
    assert (response.status_code, response.json()["date"]) == (200, DAY)
    (candidate,) = response.json()["candidates"]
    assert (candidate["code"], candidate["plan"]["entry"], len(candidate["input_hash"])) == ("000010", 10000, 64)


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("token", [None, "", "wrong"])
async def test_missing_or_wrong_token_is_rejected(path: str, token: str | None) -> None:
    response = await get(path, token)
    assert (response.status_code, response.json()) == (401, {"error": "unauthorized"})


async def test_unconfigured_server_does_not_open(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SIG_BORA_INGEST_TOKEN")
    response = await get("plan-candidates", TOKEN)
    assert (response.status_code, response.json()) == (503, {"error": "muse_ingest_not_configured"})


async def test_judgments_stay_public() -> None:
    assert (await get("plan-judgments")).status_code == 200
