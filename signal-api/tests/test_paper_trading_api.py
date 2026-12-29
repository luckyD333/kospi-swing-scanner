import json

import pytest
from app.main import app
from httpx import ASGITransport, AsyncClient

DAY = "2026-06-02"


@pytest.fixture
def path(tmp_path, monkeypatch):
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    return tmp_path / "paper_trading.json"


async def get():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/api/performance")
        assert response.headers["cache-control"] == "no-cache"
        return response


async def test_empty(path):
    response = await get()
    assert response.status_code == 200
    assert response.json()["status"] == "empty"
    assert response.json()["accounts"] == []


@pytest.mark.parametrize("raw", ["{", "{}", '{"accounts":[]}'])
async def test_corrupt(path, raw):
    path.write_text(raw)
    assert (await get()).status_code == 503


@pytest.fixture
def saved(path):
    from core.paper_trading import LABELS

    p = {
        "ticker": "005930",
        "name": "테스트",
        "signal_date": DAY,
        "stop": 90,
        "target": 120,
        "holding_limit": 10,
        "quantity": 10,
        "avg_price": 100,
        "close": 101,
        "entry_date": DAY,
        "holding_days": 1,
    }
    trade = dict(p, exit_date=DAY, exit_price=120, reason="target", pnl=200)
    a = {
        "label": "전략",
        "initial_capital": 50_000_000,
        "cash": 49_998_990,
        "positions": [p],
        "pending_orders": [],
        "trades": [trade, dict(trade, pnl=-210, reason="stop", exit_price=79)],
        "equity_curve": [
            {
                "date": "2026-06-01",
                "equity": 62_500_000,
                "cash": 62_500_000,
                "positions_value": 0,
            },
            {
                "date": DAY,
                "equity": 50_000_000,
                "cash": 49_998_990,
                "positions_value": 1010,
            },
        ],
    }
    path.write_text(
        json.dumps(
            {
                "schema_version": "1.0",
                "started_at": "2026-06-01",
                "last_run_date": DAY,
                "accounts": {key: a for key in LABELS},
                "benchmark_curve": [],
                "consumed_muse_generated_at": [],
            }
        )
    )
    return path


async def test_live(saved):
    path = saved
    original = path.read_bytes()
    assert (await get()).json()["accounts"][0]["equity"] == 50_000_000
    (path.parent / "market_snapshot.json").write_text(
        json.dumps(
            {
                "generated_at": "2026-06-04T09:30:00+09:00",
                "tickers": {"005930": {"current_price": 111}},
            }
        )
    )
    response = await get()
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    account = response.json()["accounts"][0]
    assert account["equity"] == 50_000_100
    assert account["positions"][0]["unrealized_pnl"] == 110
    assert account["return_pct"] == pytest.approx(0.0002)
    assert account["mdd_pct"] == pytest.approx(-20)
    assert account["win_rate_pct"] == 50
    assert account["trade_count"] == 2
    assert account["equity_curve"][-1]["equity"] == 50_000_000
    assert original == path.read_bytes()


@pytest.mark.parametrize(
    "stamp",
    [
        None,
        "2026-06-02T09:30:00+09:00",
        "2026-06-03T10:00:00+09:00",
        "2026-06-05T10:00:00+09:00",
    ],
)
async def test_ignore_snapshot(saved, stamp):
    snapshot = {"tickers": {"005930": {"current_price": 111}}}
    if stamp:
        snapshot["generated_at"] = stamp
    (saved.parent / "market_snapshot.json").write_text(json.dumps(snapshot))
    assert (await get()).json()["accounts"][0]["equity"] == 50_000_000


@pytest.mark.parametrize(
    "field", ["cash", "initial_capital", "equity", "date", "close", "id"]
)
async def test_inconsistent(saved, field):
    state = json.loads(saved.read_text())
    accounts = state["accounts"]
    key = next(iter(accounts))
    a = accounts[key]
    if field == "id":
        accounts["unknown"] = accounts.pop(key)
    elif field == "close":
        a["positions"][0]["close"] += 1
    elif field in ("date", "equity"):
        a["equity_curve"][-1][field] = "2026-06-04" if field == "date" else 1
    else:
        a[field] += 1
    saved.write_text(json.dumps(state))
    assert (await get()).status_code == 503
