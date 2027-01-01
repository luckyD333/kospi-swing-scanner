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
            return cls(2025, 1, 1, 12, tzinfo=tz)

    monkeypatch.setattr("app.api.muse_market.datetime", Clock)
    monkeypatch.setenv("MUSE_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SIG_BORA_INGEST_TOKEN", "test")
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"X-Sig-Bora-Token": "test"},
    ) as session:
        yield session


async def test_auth_before_parsing(client, monkeypatch):
    client.headers.clear()
    assert (await client.post(URL, content=b"{")).status_code == 401
    assert (
        await client.post(URL, json=PAYLOAD, headers={"X-Sig-Bora-Token": "bad"})
    ).status_code == 401
    monkeypatch.delenv("SIG_BORA_INGEST_TOKEN")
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
    old = await client.post(URL, json=PAYLOAD | {"generated_at": "2024-12-31T23:59:59+09:00"})
    assert old.status_code == 200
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
    stored["history"][0]["generated_at"] = YESTERDAY
    path.write_text(json.dumps(stored))
    await client.post(URL, json=PAYLOAD)
    assert len(json.loads(path.read_text())["history"]) == 1
    assert (await client.get(URL, params={"id": first["id"]})).json()["selected"] is None
    await client.post(URL, json=PAYLOAD | {"generated_at": YESTERDAY})
    for date, count in [("latest", 1), ("2025-01-01", 1), ("2024-12-31", 0)]:
        data = (await client.get(URL, params={"date": date})).json()
        assert len(data["history"]) == 1
        assert [row["body_markdown"] for row in data["briefings"]] == [PAYLOAD["body_markdown"]] * count


YESTERDAY = "2024-12-31T23:59:59.999999+09:00"


def _stored(generated_at, title):
    return PAYLOAD | {
        "generated_at": generated_at, "title": title, "id": title,
        "received_at": generated_at, "duplicate_news": [],
    }


def _write(path, *rows):
    path.write_text(json.dumps({"history": [_stored(*row) for row in rows]}))


def _titles(path):
    return [row["title"] for row in json.loads(path.read_text())["history"]]


async def test_only_yesterday_is_empty(client, tmp_path):
    """오늘 것이 없으면 어제 것으로 대신하지 않으며, 조회만으로도 파일이 정리된다."""
    path = tmp_path / "muse_market.json"
    _write(path, (YESTERDAY, "어제"))
    data = (await client.get(URL, params={"date": "latest", "id": "어제"})).json()
    assert data == {
        "status": "empty", "latest": None, "history": [], "briefings": [], "selected": None,
    }
    assert _titles(path) == []


async def test_get_purges_past_and_keeps_today(client, tmp_path):
    path = tmp_path / "muse_market.json"
    _write(path, ("2025-01-01T00:00:00+09:00", "오늘"), (YESTERDAY, "어제"))
    data = (await client.get(URL)).json()
    assert data["latest"]["title"] == "오늘"
    assert [row["title"] for row in data["history"]] == ["오늘"]
    assert _titles(path) == ["오늘"]


async def test_ignored_post_still_purges(client, tmp_path):
    path = tmp_path / "muse_market.json"
    _write(path, ("2025-01-01T00:00:00+09:00", "오늘"), (YESTERDAY, "어제"))
    response = await client.post(URL, json=PAYLOAD | {"generated_at": YESTERDAY, "title": "늦은 전송"})
    assert response.status_code == 200
    assert (response.json()["status"], response.json()["history_count"]) == ("outside_history", 1)
    assert _titles(path) == ["오늘"]


async def test_get_survives_purge_failure(client, tmp_path, monkeypatch):
    """파일을 정리하지 못해도 조회는 성공하고 어제 것은 노출하지 않는다."""
    path = tmp_path / "muse_market.json"
    _write(path, (YESTERDAY, "어제"))

    def fail(*_args):
        raise OSError("replace failed")

    monkeypatch.setattr("app.api.muse_results.os.replace", fail)
    response = await client.get(URL)
    assert response.status_code == 200
    assert response.json()["status"] == "empty"
    assert _titles(path) == ["어제"]


async def test_tomorrow_within_tolerance_is_hidden_until_midnight(client, tmp_path, monkeypatch):
    """허용 오차 안의 내일 날짜는 보관하되 자정이 지난 뒤에 노출한다."""
    now = [datetime(2025, 1, 1, 23, 58)]

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now[0].replace(tzinfo=tz)

    monkeypatch.setattr("app.api.muse_market.datetime", Clock)
    await client.post(URL, json=PAYLOAD | {"title": "오늘"})
    response = await client.post(
        URL, json=PAYLOAD | {"generated_at": "2025-01-02T00:01:00+09:00", "title": "내일"}
    )
    assert response.json()["status"] == "stored"
    assert (await client.get(URL)).json()["latest"]["title"] == "오늘"
    now[0] = datetime(2025, 1, 2, 0, 2)
    assert (await client.get(URL)).json()["latest"]["title"] == "내일"
    assert _titles(tmp_path / "muse_market.json") == ["내일"]
