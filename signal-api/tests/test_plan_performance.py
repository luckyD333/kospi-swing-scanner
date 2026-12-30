import json

import pytest
from app.main import app
from httpx import ASGITransport, AsyncClient


@pytest.fixture
def path(tmp_path, monkeypatch):
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    return tmp_path / "plan_ledger.json"


async def get():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/plan-performance")
        assert response.headers["cache-control"] == "no-cache"
        return response


def trade(exit_date="2026-06-04", price=11000, allowed=True, **changes):
    return {
        "code": "000010", "name": "가나", "signal_date": "2026-06-01", "trade_allowed": allowed,
        "block_reasons": [] if allowed else ["손익비 1 미만"], "entry": 10000, "stop": 9500, "target": 11000,
        "fill_date": "2026-06-02", "fill_price": 10000, "exit_date": exit_date, "exit_price": price,
        "holding_days": 2, "reason": "target" if price > 10000 else "stop",
        "return_pct": (price / 10000 - 1) * 100 - 0.3, **changes,
    }


def save(path, trades, **changes):
    active = {k: v for k, v in trade().items() if k in (
        "code", "name", "signal_date", "trade_allowed", "block_reasons", "entry", "stop", "target",
    )}
    path.write_text(json.dumps({
        "schema_version": "1.0", "started_at": "2026-06-01", "last_run_date": "2026-06-05",
        "missing_dates": [], "active": [{**active, "status": "pending"}], "trades": trades,
        "unfilled": {"allowed": 1, "blocked": 0}, "void": {"allowed": 0, "blocked": 0}, **changes,
    }))


async def test_empty(path):
    response = await get()
    assert response.status_code == 200
    body = response.json()
    assert (body["status"], body["summary"], body["recent_trades"]) == ("empty", None, [])
    assert (body["cost_pct"], body["holding_limit"]) == (0.3, 10)


async def test_summary_and_recent_trades(path):
    days = [f"2026-06-{d:02}" for d in range(1, 31)]
    trades = [trade(d, code=f"{i:06}") for i, d in enumerate(days)]
    save(path, [*trades, trade("2026-07-01", 9500), trade("2026-07-02", 9500, allowed=False)])
    before = path.read_bytes()
    body = (await get()).json()
    assert body["status"] == "ok"
    assert (body["summary"]["allowed"]["trade_count"], body["summary"]["blocked"]["trade_count"]) == (31, 1)
    assert body["summary"]["allowed"]["win_rate_pct"] == pytest.approx(100 * 30 / 31)
    assert body["summary"]["blocked"]["avg_return_pct"] == pytest.approx(-5.3)
    assert body["summary"]["allowed"]["pending_count"] == 1
    assert len(body["recent_trades"]) == 30
    assert [t["exit_date"] for t in body["recent_trades"][:3]] == ["2026-07-02", "2026-07-01", "2026-06-30"]
    assert path.read_bytes() == before


@pytest.mark.parametrize("raw", ["{", "{}", "[]", '{"schema_version":"1.0"}'])
async def test_corrupt(path, raw):
    path.write_text(raw)
    response = await get()
    assert response.status_code == 503
    assert response.json() == {"error": "plan_ledger_malformed"}


@pytest.mark.parametrize("changes", [
    {"unfilled": {"allowed": 1}}, {"last_run_date": "2026-05-01"}, {"trades": [trade(return_pct=99.0)]},
    {"unsettled": [{"code": "000010"}]},
    {"unsettled": [{"code": "000099", "trade_allowed": True, "signal_date": "2026-06-02"}]},
], ids=["집계 누락", "날짜 역행", "수익률 불일치", "미확정 필드 누락", "미확정 종목 불일치"])
async def test_inconsistent(path, changes):
    save(path, **{"trades": [], **changes})
    assert (await get()).status_code == 503
