import json
from datetime import datetime

import pytest
from app.main import app
from httpx import ASGITransport, AsyncClient

URL = "/api/muse-market"
PAYLOAD = {
    "generated_at": "2025-01-01T09:00:00+09:00",
    "source": "other-app",
    "kind": "premarket",
    "title": "장전 시황",
    "body_markdown": "## 시황",
    "news_items": [],
}


@pytest.fixture
async def client(tmp_path, monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2025, 1, 2, 9, tzinfo=tz)

    monkeypatch.setattr("app.api.muse_market.datetime", Clock)
    monkeypatch.setenv("MUSE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MUSE_INGEST_TOKEN", "test")
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"X-Muse-Token": "test"},
    ) as session:
        yield session


async def test_auth_before_parsing(client, monkeypatch):
    client.headers.clear()
    assert (await client.post(URL, content=b"{")).status_code == 401
    assert (
        await client.post(URL, json=PAYLOAD, headers={"X-Muse-Token": "bad"})
    ).status_code == 401
    monkeypatch.delenv("MUSE_INGEST_TOKEN")
    assert (await client.post(URL, json=PAYLOAD)).status_code == 503


@pytest.mark.parametrize(
    "invalid",
    [
        {"unknown": True},
        {"kind": "open"},
        {"source": " "},
        {"title": ""},
        {"generated_at": "2025-01-01T09:00:00"},
        {"generated_at": "2025-01-01+09:00"},
        {"generated_at": "2025-01-01T09:00:00+08:00"},
        {"generated_at": "2025-01-01T09:00:00.1234567+09:00"},
        {"generated_at": "2025-01-01T09:00:00,12345678+09:00"},
        {"body_markdown": "한" * 68267},
        {"news_items": [{"title": "뉴스", "url": "https://example.org", "extra": 1}]},
    ],
)
async def test_validation(client, invalid):
    assert (await client.post(URL, json=PAYLOAD | invalid)).status_code == 422


async def test_generated_at_preserves_microseconds(client):
    timestamp = "2025-01-01T09:00:00.123456+09:00"
    response = await client.post(URL, json=PAYLOAD | {"generated_at": timestamp})
    assert response.status_code == 200
    assert (await client.get(URL)).json()["history"][0]["generated_at"] == timestamp


async def test_round_trip(client, tmp_path):
    payload = PAYLOAD | {"body_markdown": "a" * 204800}
    response = await client.post(URL, json=payload)
    assert response.status_code == 200
    meta = response.json()
    assert meta["history_count"] == 1
    client.headers.clear()
    response = await client.get(URL)
    assert response.headers["cache-control"] == "no-cache"
    data = response.json()
    assert data["status"] == "ok"
    assert data["latest"] == payload | {
        "id": meta["id"],
        "received_at": meta["received_at"],
        "duplicate_news": [],
    }
    assert data["history"][0]["id"] == meta["id"]
    assert "body_markdown" not in data["history"][0]
    assert json.loads((tmp_path / "muse_market.json").read_text()) == {
        "history": [data["latest"]]
    }


async def test_duplicates(client):
    original = {"title": "뉴스", "url": "https://example.org/a"}
    items = [
        original | {"title": "변경"},
        original | {"url": "https://example.org/b"},
        {"title": "신규", "url": "https://example.org/c"},
    ]
    await client.post(URL, json=PAYLOAD | {"news_items": [original]})
    payload = PAYLOAD | {
        "news_items": items,
        "source": "muse-judge",
        "body_markdown": "뉴스 원문",
    }
    assert (await client.post(URL, json=payload)).json()["duplicate_news"] == items[:2]
    latest = (await client.get(URL)).json()["latest"]
    assert latest["duplicate_news"] == items[:2]
    assert latest["news_items"] == items
    assert latest["body_markdown"] == "뉴스 원문"


async def test_history_limit_and_window(client):
    news = [{"title": "뉴스", "url": "https://example.org"}]
    for i in range(101):
        response = await client.post(
            URL,
            json=PAYLOAD
            | {
                "title": str(i),
                "news_items": news if i in (0, 21) else [],
                "generated_at": f"2025-01-01T09:{i // 60:02}:{i % 60:02}+09:00",
            },
        )
        assert response.json()["duplicate_news"] == []
    old = await client.post(URL, json=PAYLOAD | {"generated_at": "2024-12-03T08:59:59+09:00"})
    assert old.json()["status"] == "outside_history"
    history = (await client.get(URL)).json()["history"]
    assert [row["title"] for row in history] == [str(i) for i in range(100, -1, -1)]


@pytest.mark.parametrize("broken", ["{", '{"history":[{}]}'])
async def test_missing_and_corrupt_file(client, tmp_path, broken):
    response = await client.get(URL)
    assert response.json() == {"status": "empty", "latest": None, "history": []}
    assert response.headers["cache-control"] == "no-cache"
    path = tmp_path / "muse_market.json"
    path.write_text(broken)
    for response in (await client.get(URL), await client.post(URL, json=PAYLOAD)):
        assert response.status_code == 503
        assert response.headers["cache-control"] == "no-cache"
    assert path.read_text() == broken


async def test_select_history(client):
    first = (await client.post(URL, json=PAYLOAD)).json()
    await client.post(URL, json={**PAYLOAD, "body_markdown": "최신"})
    data = (await client.get(URL, params={"id": first["id"]})).json()
    assert data["latest"]["body_markdown"] == "최신"
    assert data["selected"]["body_markdown"] == PAYLOAD["body_markdown"]
    assert (await client.get(URL, params={"id": "missing"})).json()["selected"] is None
    assert "selected" not in (await client.get(URL)).json()


async def test_date_and_expiration(client, tmp_path):
    first = (await client.post(URL, json=PAYLOAD)).json()
    path = tmp_path / "muse_market.json"
    stored = json.loads(path.read_text())
    stored["history"][0]["generated_at"] = "2024-12-02T09:00:00+09:00"
    path.write_text(json.dumps(stored))
    await client.post(URL, json=PAYLOAD)
    assert len(json.loads(path.read_text())["history"]) == 1
    assert (await client.get(URL, params={"id": first["id"]})).json()["selected"] is None
    await client.post(URL, json=PAYLOAD | {"generated_at": "2024-12-03T09:00:00+09:00"})
    for date, day in [("latest", "2025-01-01"), ("2024-12-03", "2024-12-03")]:
        data = (await client.get(URL, params={"date": date})).json()
        assert len(data["history"]) == 2
        [row] = data["briefings"]
        assert row["generated_at"].startswith(day)
        assert row["body_markdown"] == PAYLOAD["body_markdown"]
