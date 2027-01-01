from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from app.api.muse_results import post_muse_results
from app.main import app
from app.models.muse import MuseResultsPayload
from httpx import ASGITransport, AsyncClient

from tests.conftest import store_delete, store_write

TOKEN = "test-token"
HEADERS = {"X-Sig-Bora-Token": TOKEN}
JSON_HEADERS = {**HEADERS, "Content-Type": "application/json"}
URL = "/api/muse-results"


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


_VOTE_COUNTS = {"expert1_votes", "expert2_votes", "judges24"}


def _published(pick: dict[str, Any]) -> dict[str, Any]:
    """투표 수와 추천의 원래 가격은 저장만 하고 공개하지 않는다."""
    kept = {key: value for key, value in pick.items() if key not in _VOTE_COUNTS}
    return {**kept, "votes_detail": None, "group_conclusions": None, "entry": None, "stop": None, "target": None}


def _published_final(pick: dict[str, Any]) -> dict[str, Any]:
    """받은 가격이 유효한 최종 값이면 그 최종 가격을 공개한다."""
    return {**_published(pick), **{name: pick[name] for name in ("entry", "stop", "target")}}


def _pick(rank: int = 1, **overrides: Any) -> dict[str, Any]:
    return {
        "rank": rank,
        "code": f"{rank:06d}",
        "name": f"종목{rank}",
        "price": 15050,
        "pct_change": -1.2,
        "score": 82.5,
        "stage": "매수",
        "core_matches": ["추세+수급"],
        "filter_passed": True,
        "win_prob": 57.1,
        "expert1_votes": 5,
        "expert2_votes": {"short": 3, "mid": 4, "long": None},
        "judges24": {"buy": 15, "neutral": 5, "sell": 2, "hold": 2},
        "entry": 15000,
        "stop": 14500,
        "target": 16200,
        "reason": "거래량을 동반한 돌파",
        "counter": "단기 과열",
        **overrides,
    }


def _payload(**overrides: Any) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "source": "muse",
        "generated_at": "2026-12-28T15:40:00+09:00",
        "market_summary": "코스피 강보합",
        "picks": [_pick(rank) for rank in range(1, 11)],
        **overrides,
    }


@pytest.fixture(autouse=True)
def results_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    # 디렉터리가 없는 상태에서 시작해 자동 생성까지 확인한다.
    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat("2026-12-28T16:00:00+09:00").astimezone(tz)

    monkeypatch.setattr("app.api.muse_results.datetime", FixedClock)
    data_dir = tmp_path / "data"
    monkeypatch.delenv("MUSE_DATA_DIR", raising=False)
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(data_dir))
    monkeypatch.setenv("SIG_BORA_INGEST_TOKEN", TOKEN)
    screen = store_write(tmp_path, "judge_screen", {
        "generated_at": "2026-12-28T15:30:00+09:00",
        "stocks": [{"code": f"{i:06d}"} for i in range(1, 11)],
        "failed": [{"code": "0126Z0"}],
    })
    monkeypatch.setattr("app.api.muse_results._screen_path", lambda: screen)
    return data_dir / "muse_results.json"


@pytest.mark.parametrize("value", [None, "", "  "])
async def test_post_returns_503_when_token_not_configured(monkeypatch, results_path, value):
    if value is None:
        monkeypatch.delenv("SIG_BORA_INGEST_TOKEN")
    else:
        monkeypatch.setenv("SIG_BORA_INGEST_TOKEN", value)

    async with _client() as client:
        response = await client.post(URL, json=_payload(), headers={"X-Sig-Bora-Token": ""})

    assert response.status_code == 503
    assert response.json() == {"error": "muse_ingest_not_configured"}
    assert not results_path.exists()


@pytest.mark.parametrize(
    "headers",
    [{}, {"X-Sig-Bora-Token": "wrong"}, {"X-Sig-Bora-Token": "토큰".encode()}],
)
async def test_post_rejects_missing_or_wrong_token(results_path, headers):
    async with _client() as client:
        response = await client.post(URL, json=_payload(), headers=headers)

    assert response.status_code == 401
    assert response.json() == {"error": "unauthorized"}
    assert not results_path.exists()


async def test_token_is_checked_before_body():
    async with _client() as client:
        unauthorized = await client.post(URL, content="{broken")
        authorized = await client.post(URL, content="{broken", headers=HEADERS)

    assert unauthorized.status_code == 401
    assert authorized.status_code == 422


@pytest.mark.parametrize(
    "payload",
    [
        pytest.param(_payload(picks=[]), id="picks-0개"),
        pytest.param(_payload(picks=[_pick(r) for r in range(1, 12)]), id="picks-11개"),
        pytest.param(_payload(picks=[_pick(1), _pick(1, code="000002")]), id="rank-중복"),
        pytest.param(_payload(picks=[_pick(1), _pick(2, code="000001")]), id="code-중복"),
        pytest.param(_payload(picks=[_pick(0)]), id="rank-0"),
        pytest.param(_payload(picks=[_pick(code="12345")]), id="code-5자리"),
        pytest.param(_payload(picks=[_pick(code="00593!")]), id="code-특수문자"),
        pytest.param(_payload(picks=[_pick(code="005930\n")]), id="code-줄바꿈"),
        pytest.param(_payload(picks=[_pick(name=" ")]), id="name-공백"),
        pytest.param(_payload(picks=[_pick(reason="")]), id="reason-빈값"),
        pytest.param(_payload(picks=[_pick(price=0)]), id="price-0"),
        pytest.param(_payload(picks=[_pick(score=100.1)]), id="score-초과"),
        pytest.param(_payload(picks=[_pick(expert1_votes=-1)]), id="expert1-음수"),
        pytest.param(_payload(picks=[_pick(expert1_votes=True)]), id="expert1-bool"),
        pytest.param(
            _payload(picks=[_pick(expert2_votes={"short": 5, "mid": 0, "long": 0})]),
            id="expert2-초과",
        ),
        pytest.param(
            _payload(picks=[_pick(judges24={"buy": 20, "neutral": 5, "sell": 0, "hold": 0})]),
            id="judges24-합계-초과",
        ),
        pytest.param(
            _payload(picks=[_pick(judges24={"buy": -1, "neutral": 0, "sell": 0, "hold": 0})]),
            id="judges24-음수",
        ),
        pytest.param(_payload(unknown=1), id="extra-최상위"),
        pytest.param(_payload(picks=[_pick(unknown=1)]), id="extra-pick"),
        pytest.param(_payload(generated_at="어제"), id="generated_at-형식"),
        pytest.param(_payload(generated_at="2026-12-28"), id="generated_at-날짜만"),
        pytest.param(_payload(generated_at="2026-12-28Z"), id="generated_at-날짜만-Z"),
        pytest.param(_payload(generated_at="2026-12-28+09:00"), id="generated_at-날짜만-offset"),
        pytest.param({"picks": [_pick()]}, id="generated_at-누락"),
        pytest.param(_payload(market_summary="가" * 2001), id="market_summary-길이"),
        pytest.param(_payload(picks=[_pick(reason="가" * 2001)]), id="reason-길이"),
        pytest.param(_payload(picks=[_pick(counter="가" * 2001)]), id="counter-길이"),
        pytest.param(_payload(picks=[_pick(name="가" * 101)]), id="name-길이"),
        pytest.param(_payload(picks=[_pick(core_matches=["가"] * 21)]), id="core_matches-개수"),
        pytest.param(_payload(picks=[_pick(core_matches=["가" * 101])]), id="core_matches-길이"),
    ],
)
async def test_post_rejects_schema_violation(results_path, payload):
    async with _client() as client:
        response = await client.post(URL, json=payload, headers=HEADERS)

    assert response.status_code == 422
    assert response.json()["detail"]
    assert not results_path.exists()


@pytest.mark.parametrize("number", ["NaN", "Infinity"])
async def test_post_rejects_non_finite_number(number):
    # Python json 은 표준이 아닌 NaN/Infinity 도 파싱하므로 500 이 아닌 422 인지 확인한다.
    content = json.dumps(_payload(picks=[_pick(price=1234567)])).replace("1234567", number)

    async with _client() as client:
        response = await client.post(URL, content=content, headers=JSON_HEADERS)

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "picks", 0, "price"]


async def test_post_accepts_values_at_limits():
    pick = {
        "name": "가" * 100,
        "reason": "가" * 2000,
        "counter": "가" * 2000,
        "core_matches": ["가" * 100] * 20,
    }
    payload = _payload(
        market_summary="가" * 2000, picks=[_pick(rank, **pick) for rank in range(1, 11)],
    )
    content = json.dumps(payload, ensure_ascii=False).encode()

    async with _client() as client:
        stored = await client.post(URL, content=content, headers=JSON_HEADERS)
        response = await client.get(URL)

    assert stored.status_code == 201
    assert response.json()["latest"]["picks"] == [_published_final(item) for item in payload["picks"]]


async def test_post_limits_body_size(results_path):
    limit = 256 * 1024
    at_limit = json.dumps(_payload()).encode().ljust(limit)

    async def chunked():  # Content-Length 없이 전송
        for _ in range(limit // 1024 + 1):
            yield b" " * 1024

    async with _client() as client:
        too_large = await client.post(URL, content=at_limit + b" ", headers=JSON_HEADERS)
        too_large_chunked = await client.post(URL, content=chunked(), headers=JSON_HEADERS)
        unauthorized = await client.post(URL, content=at_limit + b" ")
        assert not results_path.exists()
        accepted = await client.post(URL, content=at_limit, headers=JSON_HEADERS)

    for response in (too_large, too_large_chunked):
        assert response.status_code == 413
        assert response.json() == {"error": "payload_too_large"}
    assert unauthorized.status_code == 401
    assert accepted.status_code == 201


async def test_failed_replace_keeps_original_and_removes_temp_file(results_path, monkeypatch):
    def fail(*_args: Any) -> None:
        raise OSError("replace failed")

    async with _client() as client:
        assert (await client.post(URL, json=_payload(), headers=HEADERS)).status_code == 201
        original = results_path.read_bytes()
        monkeypatch.setattr("app.api.muse_results.os.replace", fail)
        with pytest.raises(OSError, match="replace failed"):
            await client.post(URL, json=_payload(generated_at="2026-12-28T15:41:00+09:00", market_summary="새 요약"), headers=HEADERS)

    assert results_path.read_bytes() == original
    assert {p.name for p in results_path.parent.iterdir()} == {
        "muse_results.json", ".muse_results.lock", "sigbora.sqlite3",
    }


async def test_post_then_get_round_trip(results_path):
    first = _payload(generated_at="2026-12-28T06:39:00Z", market_summary="이전")
    second = _payload(edition=None)

    async with _client() as client:
        assert (await client.post(URL, json=first, headers=HEADERS)).status_code == 201
        stored = await client.post(URL, json=second, headers=HEADERS)
        response = await client.get(URL)

    assert stored.status_code == 201
    receipt = stored.json()
    assert datetime.fromisoformat(receipt["received_at"]).utcoffset() is not None
    assert receipt == {
        "status": "stored",
        "generated_at": second["generated_at"],
        "received_at": receipt["received_at"],
        "history_count": 1,
    }

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-cache"
    body = response.json()
    assert body["status"] == "ok"
    # 기존 집계 전용 요청에는 새 필드의 기본값이 적용된다.
    assert all("votes_detail" not in pick for pick in second["picks"])
    assert body["latest"] == {
        **second, "picks": [_published_final(pick) for pick in second["picks"]], "received_at": receipt["received_at"],
    }
    saved = json.loads(results_path.read_text(encoding="utf-8"))["history"][0]["picks"][0]
    assert {key: saved[key] for key in _VOTE_COUNTS} == {key: second["picks"][0][key] for key in _VOTE_COUNTS}
    # 지난 추천은 응답에도 파일에도 남지 않는다.
    assert body["history"] == []
    assert "이전" not in results_path.read_text(encoding="utf-8")
    # 임시 파일이 남지 않아야 한다.
    assert {p.name for p in results_path.parent.iterdir()} == {
        "muse_results.json", ".muse_results.lock", "sigbora.sqlite3",
    }


async def test_votes_detail_round_trip(results_path):
    detail = {
        "expert1": [{"name": "전문가", "stance": "for", "reason": "가" * 500}],
        "masters": [{"name": "거장", "style": "mid", "stance": "for", "reason": None}],
        "judges24": [{"name": "판정위원", "stance": "hold", "reason": "추세 확인"}],
    }
    picks = [_pick(votes_detail=detail), _pick(2, votes_detail={
        "expert1": None, "masters": [{"name": "거장", "style": "long", "stance": "against"}],
    })]
    async with _client() as client:
        response = await client.post(URL, json=_payload(picks=picks), headers=HEADERS)
        assert response.status_code == 201
        latest = (await client.get(URL)).json()["latest"]

    stored = json.loads(results_path.read_text())["history"][0]
    assert stored["picks"][0]["votes_detail"] == latest["picks"][0]["votes_detail"] == detail
    assert latest["picks"][1]["votes_detail"] == {
        "expert1": None, "judges24": None,
        "masters": [{"name": "거장", "style": "long", "stance": "against", "reason": None}],
    }


@pytest.mark.parametrize("style", ["short", "mid", "long"])
async def test_rejects_five_masters_of_one_style(results_path, style):
    masters = [
        {"name": f"거장{i}", "style": style, "stance": stance}
        for i, stance in enumerate(["for", "against", "neutral", "hold", "for"])
    ]
    payload = _payload(picks=[_pick(votes_detail={"masters": masters})])
    async with _client() as client:
        response = await client.post(URL, json=payload, headers=HEADERS)
    assert response.status_code == 422
    assert not results_path.exists()


async def test_accepts_four_masters_per_style():
    masters = [
        {"name": f"{style}{i}", "style": style, "stance": "for"}
        for style in ("short", "mid", "long")
        for i in range(4)
    ]
    payload = _payload(picks=[_pick(votes_detail={"masters": masters})])
    async with _client() as client:
        response = await client.post(URL, json=payload, headers=HEADERS)
    assert response.status_code == 201


@pytest.mark.parametrize("detail", [
    {"expert1": [{"name": "가", "stance": "buy"}]},
    {"masters": [{"name": "가", "stance": "sell", "style": "short"}]},
    {"masters": [{"name": "가", "stance": "for", "style": "medium"}]},
    {"judges24": [{"name": "가", "stance": "for"}]},
    {"expert1": "명단 오류"},
    {"masters": [{"name": "가", "stance": "for", "style": "long"}] * 13},
    {"judges24": [{"name": "가", "stance": "buy"}] * 25},
    {"expert1": [{"name": " ", "stance": "neutral"}]},
    {"expert1": [{"name": "가" * 101, "stance": "neutral"}]},
    {"expert1": [{"name": "가", "stance": "hold", "reason": "가" * 501}]},
    {"expert1": [{"name": "가", "stance": "hold", "reason": 1}]},
    {"expert1": [{"name": "가", "stance": "hold", "style": "mid"}]},
    {"unknown": []},
])
async def test_rejects_invalid_votes_detail(results_path, detail):
    payload = _payload(picks=[_pick(votes_detail=detail)])
    async with _client() as client:
        response = await client.post(URL, json=payload, headers=HEADERS)
    assert response.status_code == 422
    assert not results_path.exists()


async def test_post_applies_defaults_for_minimal_payload():
    payload = {
        "generated_at": "2026-12-28T15:40:00+09:00",
        "picks": [{"rank": 1, "code": "0126Z0", "name": "종목", "reason": "이유"}],
    }

    async with _client() as client:
        stored = await client.post(URL, json=payload, headers=HEADERS)
        latest = (await client.get(URL)).json()["latest"]

    assert stored.status_code == 201
    assert (latest["schema_version"], latest["source"], latest["market_summary"]) == (
        "1.0", "muse", "",
    )
    assert latest["picks"][0]["core_matches"] == []
    assert latest["picks"][0]["counter"] == ""
    assert not _VOTE_COUNTS & set(latest["picks"][0])


@pytest.mark.skipif(sys.version_info < (3, 11), reason="기본 ISO 형식 파싱은 Python 3.11부터 지원")
async def test_compact_timestamp_is_normalized_for_browser():
    async with _client() as client:
        stored = await client.post(URL, json=_payload(generated_at="20261228T154000+09"), headers=HEADERS)
        assert stored.status_code == 201
        latest = (await client.get(URL)).json()["latest"]
    assert latest["generated_at"] == "2026-12-28T15:40:00+09:00"


async def test_delayed_delivery_keeps_newest_pick(tmp_path, monkeypatch, results_path):
    directory = tmp_path / "muse"
    monkeypatch.setenv("MUSE_DATA_DIR", str(directory))
    async with _client() as client:
        for time, status in [
            ("2026-12-28T15:40:00", "stored"),
            ("2026-12-28T06:30:00Z", "outside_history"),
        ]:
            stored = await client.post(URL, json=_payload(generated_at=time), headers=HEADERS)
            assert stored.status_code == 201
            assert stored.json()["status"] == status
            assert stored.json()["history_count"] == 1
        future = await client.post(URL, json=_payload(generated_at="2099-01-01T00:00:00Z"), headers=HEADERS)
        assert future.status_code == 422
        body = (await client.get(URL)).json()
    assert body["latest"]["generated_at"] == "2026-12-28T15:40:00+09:00"
    assert body["history"] == []
    assert (directory / results_path.name).exists()
    assert not results_path.exists()


def _summaries(path: Path) -> list[str]:
    history = json.loads(path.read_text(encoding="utf-8"))["history"]
    return [entry["market_summary"] for entry in history]


async def test_history_keeps_latest_and_latest_close(results_path):
    """마감본 2건 뒤에 장중본이 이어져도 최신본과 최신 마감본만 남는다."""
    async with _client() as client:
        for i in range(52):
            response = await client.post(
                URL, json=_payload(
                    generated_at=f"2026-12-28T15:40:{i:02d}+09:00", market_summary=str(i),
                    edition="close" if i in (3, 7) else "intraday", picks=[_pick()],
                ), headers=HEADERS,
            )
        body = (await client.get(URL)).json()

    assert response.json()["history_count"] == 2
    assert _summaries(results_path) == ["51", "7"]
    assert body["latest"]["market_summary"] == "51"
    assert body["history"] == []


def test_concurrent_posts_do_not_lose_entries(results_path):
    """도착 순서와 관계없이 최신본(19)과 최신 마감본(18)이 유실되지 않는다."""
    payloads = [
        MuseResultsPayload(**_payload(
            generated_at=f"2026-12-28T15:40:{i:02d}+09:00", market_summary=str(i),
            edition="intraday" if i % 2 else "close", picks=[_pick()],
        )) for i in range(20)
    ]
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(post_muse_results, payloads))

    assert _summaries(results_path) == ["19", "18"]


def _legacy_file(path: Path) -> None:
    """이전 버전이 쌓아 둔 이력. 최신순이며 마감본이 여러 건이다."""
    rows = [
        ("2026-12-28T15:50:00+09:00", None, "최신"),
        ("2026-12-28T15:45:00+09:00", "close", "마감"),
        ("2026-12-28T14:45:00+09:00", "intraday", "지난 장중"),
        ("2026-12-24T15:45:00+09:00", "close", "지난 마감"),
    ]
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"history": [
        _payload(generated_at=at, received_at=at, edition=edition, market_summary=summary)
        for at, edition, summary in rows
    ]}), encoding="utf-8")


async def test_get_purges_legacy_history(results_path):
    _legacy_file(results_path)
    async with _client() as client:
        body = (await client.get(URL)).json()
        assert _summaries(results_path) == ["최신", "마감"]
        cleaned = results_path.read_bytes()
        assert (await client.get(URL)).json() == body
    assert body["latest"]["market_summary"] == "최신"
    assert body["history"] == []
    assert results_path.read_bytes() == cleaned


@pytest.mark.parametrize(("at", "status", "kept"), [
    ("2026-12-28T15:55:00+09:00", "stored", ["새 추천", "마감"]),
    ("2026-12-28T15:45:00+09:00", "stored", ["최신", "마감"]),  # 중복 재전송
    ("2026-12-28T15:00:00+09:00", "outside_history", ["최신", "마감"]),
])
async def test_post_purges_legacy_history(results_path, at, status, kept):
    _legacy_file(results_path)
    async with _client() as client:
        response = await client.post(
            URL, json=_payload(generated_at=at, market_summary="새 추천"), headers=HEADERS,
        )
    assert response.status_code == 201
    assert (response.json()["status"], response.json()["history_count"]) == (status, 2)
    assert _summaries(results_path) == kept


async def test_get_survives_purge_failure(results_path, monkeypatch):
    """디렉터리에 쓸 수 없어도 조회는 성공하고 지난 추천은 노출하지 않는다."""
    _legacy_file(results_path)
    original = results_path.read_bytes()

    def fail(*_args: Any) -> None:
        raise OSError("replace failed")

    monkeypatch.setattr("app.api.muse_results.os.replace", fail)
    async with _client() as client:
        response = await client.get(URL)
    assert response.status_code == 200
    assert response.json()["latest"]["market_summary"] == "최신"
    assert response.json()["history"] == []
    assert results_path.read_bytes() == original


async def test_paper_trading_reads_close_after_newer_intraday(results_path):
    """성과 계좌는 저장 파일을 직접 읽는다. 마감본 뒤에 장중본이 와도 마감본으로 주문한다."""
    from core.paper_trading import MUSE, candidates, initial_state

    day = "2026-12-28"
    async with _client() as client:
        for at, edition, rank in [("15:45", "close", 1), ("15:50", "intraday", 2)]:
            response = await client.post(URL, json=_payload(
                generated_at=f"{day}T{at}:00+09:00", edition=edition, picks=[_pick(rank)],
            ), headers=HEADERS)
            assert response.json()["status"] == "stored"
        latest = (await client.get(URL)).json()["latest"]
    assert latest["edition"] == "intraday"

    history = json.loads(results_path.read_text(encoding="utf-8"))["history"]
    state = initial_state(day)
    orders = candidates(state, day, [], history, frozenset({"000001", "000002"}))[MUSE]
    assert [order["ticker"] for order in orders] == ["000001"]
    assert state["consumed_muse_generated_at"] == [f"{day}T15:45:00+09:00"]


async def test_get_returns_empty_when_file_missing():
    async with _client() as client:
        response = await client.get(URL)

    assert response.status_code == 200
    assert response.json() == {"status": "empty", "latest": None, "history": []}
    assert response.headers["cache-control"] == "no-cache"


def _stored(**overrides: Any) -> bytes:
    entry = _payload(received_at="2026-12-28T15:40:03.120000+09:00", **overrides)
    return json.dumps({"history": [entry]}).encode()


async def test_get_reads_valid_stored_file(results_path):
    # 아래 손상 사례가 의도한 이유로 거부되는지 보증하는 대조군.
    results_path.parent.mkdir(parents=True)
    results_path.write_bytes(_stored())

    async with _client() as client:
        response = await client.get(URL)

    assert response.status_code == 200


@pytest.mark.parametrize(
    "content",
    [
        b"{broken",
        b"\xff\xfe",
        b"[]",
        b"{}",
        pytest.param(b"[" * 200_000, id="과도한-중첩"),
        b'{"history": [1]}',
        b'{"history": [{}]}',
        b'{"history":[{"picks":[{}]}]}',
        b'{"history":[{"picks":[{"price":NaN}]}]}',
        pytest.param(_stored(picks=[_pick(price=float("nan"))]), id="price-NaN"),
        pytest.param(_stored(picks=[_pick(pct_change=float("inf"))]), id="pct_change-Infinity"),
        pytest.param(json.dumps({"history": [_payload()]}).encode(), id="received_at-누락"),
        pytest.param(
            json.dumps({"history": [_payload(received_at="2026-12-28Z")]}).encode(),
            id="received_at-날짜만",
        ),
    ],
)
async def test_malformed_file_returns_503_and_is_preserved(results_path, content):
    results_path.parent.mkdir(parents=True)
    results_path.write_bytes(content)

    async with _client() as client:
        got = await client.get(URL)
        posted = await client.post(URL, json=_payload(), headers=HEADERS)

    for response in (got, posted):
        assert response.status_code == 503
        assert response.json() == {"error": "muse_results_malformed"}
    assert got.headers["cache-control"] == "no-cache"
    assert results_path.read_bytes() == content


_TURN = {"speaker": "김위원", "role": "전문가", "text": "수급 개선", "code": "000001"}


async def test_discussion_round_trip(results_path):
    turns = [_TURN, {"speaker": "사회자", "role": "의장", "stance": "final", "text": "선정 근거"}]
    async with _client() as client:
        response = await client.post(URL, json=_payload(discussion=turns), headers=HEADERS)
        assert response.is_success
        result = (await client.get(URL)).json()
    saved = json.loads(results_path.read_text())["history"][0]["discussion"]
    assert saved == result["latest"]["discussion"] == [
        dict(_TURN, stance=None), dict(turns[1], code=None)
    ]
    assert result["history"] == []


@pytest.mark.parametrize("changes", [
    {"text": " "}, {"text": "가" * 2001}, {"speaker": "a" * 101}, {"speaker": ""},
    {"role": "기타"}, {"stance": "final"}, {"stance": "기타"}, {"code": "123"}, {"extra": 1},
])
async def test_invalid_discussion_turn(changes):
    async with _client() as client:
        response = await client.post(URL, json=_payload(discussion=[_TURN | changes]), headers=HEADERS)
    assert response.status_code == 422


def test_discussion_limit():
    assert len(MuseResultsPayload(**_payload(discussion=[_TURN] * 500)).discussion) == 500
    with pytest.raises(ValueError):
        MuseResultsPayload(**_payload(discussion=[_TURN] * 501))


@pytest.mark.parametrize("change", [
    {"picks": [_pick(reason="보유 여부")]},
    {"picks": [_pick(counter="수량 10주")]},
    {"picks": [_pick(group_conclusions={"expert": "찬성 4/6"})]},
    {"picks": [_pick(votes_detail={"expert1": [{"name": "나", "stance": "for", "reason": "평단"}]})]},
    {"discussion": [dict(_TURN, text="5표 찬성")]},
    {"market_summary": "계좌 잔고"},
    {"market_summary": "매수 9명"},
    {"market_summary": "4/6 찬성"},
    {"market_summary": "외국인 보유율 상승, 내 보유 종목"},
    {"market_summary": "찬성은 4명"},
    {"picks": [_pick(code="069500")]},
])
async def test_public_guard(change, results_path):
    async with _client() as client:
        assert (await client.post(URL, json=_payload(**change), headers=HEADERS)).status_code == 422
    assert not results_path.exists()


async def test_close_retry():
    conclusions = {"expert": "외국인 보유율 상승", "masters": "관망", "judges": "추세 개선"}
    payload = _payload(edition="close", picks=[_pick(group_conclusions=conclusions)])
    async with _client() as client:
        for _ in range(2):
            assert (await client.post(URL, json=payload, headers=HEADERS)).json()["history_count"] == 1
        latest = (await client.get(URL)).json()["latest"]
    assert latest["edition"] == "close"
    assert latest["picks"][0]["group_conclusions"] == conclusions


@pytest.mark.parametrize("edition", ["close", "intraday", None])
@pytest.mark.parametrize(("snapshot", "status"), [
    ("2026-12-28T16:12:00+09:00", 201),  # 당일
    ("2026-12-24T16:30:00+09:00", 201),  # 휴장일과 주말을 건너뛴 직전 거래일
    ("2026-12-23T16:30:00+09:00", 503),
    ("2026-12-29T16:12:00+09:00", 503),
    (None, 503),
])
async def test_snapshot_dates(tmp_path, edition, snapshot, status):
    path = tmp_path / "judge_screen.json"
    if snapshot:
        store_write(tmp_path, "judge_screen", {**json.loads(path.read_text()), "generated_at": snapshot})
    else:
        store_delete(tmp_path, "judge_screen")
    payload = _payload(edition=edition, generated_at="2026-12-28T15:45:00+09:00")
    async with _client() as client:
        assert (await client.post(URL, json=payload, headers=HEADERS)).status_code == status


async def test_close_blocks_etf_with_previous_snapshot(tmp_path, results_path):
    path = tmp_path / "judge_screen.json"
    store_write(tmp_path, "judge_screen", {**json.loads(path.read_text()), "generated_at": "2026-12-24T16:30:00+09:00"})
    payload = _payload(edition="close", picks=[_pick(code="069500")])
    async with _client() as client:
        response = await client.post(URL, json=payload, headers=HEADERS)
    assert response.status_code == 422
    assert response.json() == {"error": "outside_stock_universe"}
    assert not results_path.exists()


async def test_summary_views(results_path):
    async with _client() as client:
        assert (await client.post(URL, json=_payload(), headers=HEADERS)).status_code == 201
        full = (await client.get(URL)).json()["latest"]
        home = (await client.get(URL + "?view=home")).json()["latest"]
        stamp = (await client.get(URL + "?view=timestamp")).json()["latest"]
        assert stamp == {"generated_at": full["generated_at"], "picks": []}
        assert home["picks"][0]["code"] == full["picks"][0]["code"]
        assert "discussion" not in home and "reason" not in home["picks"][0]


async def test_expanded_expert_votes(results_path):
    detail = {"expert1": [{"name": f"전문가{i}", "stance": "for", "reason": None} for i in range(8)]}
    payload = _payload(picks=[_pick(expert1_votes=8, votes_detail=detail)])
    async with _client() as client:
        assert (await client.post(URL, json=payload, headers=HEADERS)).status_code == 201
        pick = (await client.get(URL)).json()["latest"]["picks"][0]
    assert "expert1_votes" not in pick
    assert json.loads(results_path.read_text(encoding="utf-8"))["history"][0]["picks"][0]["expert1_votes"] == 8
    assert pick["votes_detail"]["expert1"] == detail["expert1"]


@pytest.mark.parametrize(("count", "expected_status"), [(12, 201), (16, 201), (17, 422)])
async def test_expert1_votes_detail_limit(results_path, count, expected_status):
    experts = [{"name": f"전문가{i}", "stance": "for", "reason": None} for i in range(count)]
    payload = _payload(picks=[_pick(expert1_votes=count, votes_detail={"expert1": experts})])
    async with _client() as client:
        response = await client.post(URL, json=payload, headers=HEADERS)
        assert response.status_code == expected_status
        if expected_status == 201:
            pick = (await client.get(URL)).json()["latest"]["picks"][0]
            assert pick["votes_detail"]["expert1"] == experts
        else:
            assert not results_path.exists()
