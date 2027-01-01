"""판정 일괄 저장: 항목별 검증, 부분 실패, 재전송과 충돌, 이력 정리."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import prune_llm_judgments
import pytest
from app.api.llm_judgments import LlmJudgmentsMalformedError

from .llm_helpers import CODE, FILTER, NOW, PRICE, PRICE_SKIP, TOKEN, get, judgment, post_batch, set_now


@pytest.fixture(autouse=True)
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv("MUSE_DATA_DIR", raising=False)
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SIG_BORA_INGEST_TOKEN", TOKEN)
    set_now(monkeypatch, NOW)
    return tmp_path


def _stored(root: Path, code: str = CODE) -> list[dict[str, Any]]:
    path = root / "llm_judgments" / f"{code}.json"
    return json.loads(path.read_text(encoding="utf-8"))["history"] if path.exists() else []


async def test_bad_items_do_not_block_others(root: Path) -> None:
    response = await post_batch(
        judgment(),
        judgment("000020", state_summary="평단 아래라 관망"),
        judgment("000030", state={"stock": {"code": "000030", "atr": 3}}),
        judgment("000040", quantity=10),
        "문자열",
        judgment("000050"),
    )
    body = response.json()
    assert (response.status_code, body["status"]) == (200, "partial")
    assert (body["stored_count"], body["duplicate_count"], body["failed_count"]) == (2, 0, 4)
    assert [(r["index"], r["status"], r.get("error")) for r in body["results"]] == [
        (0, "stored", None), (1, "rejected", "forbidden_public_text"), (2, "rejected", "invalid_state"),
        (3, "rejected", "invalid_judgment"), (4, "rejected", "invalid_judgment"), (5, "stored", None),
    ]
    assert body["results"][3]["detail"][0]["loc"] == ["quantity"]
    assert sorted(path.name for path in (root / "llm_judgments").glob("*.json")) == ["000010.json", "000050.json"]


async def test_server_rules_are_applied_to_each_item() -> None:
    body = (await post_batch(
        judgment(),
        judgment("000020", price={**PRICE, "stopPrice": 9000, "targetPrice": 12000}),
        judgment("000030", price={**PRICE, "targetPrice": 10100}),
        judgment("000040", filter={**FILTER, "win_prob": 49}),
        judgment("000050", price={**PRICE, "win_prob": 49}),
    )).json()
    assert body["status"] == "ok"
    assert body["results"][0]["prices"] == {"entry": 10000, "stop": 9600, "target": 10800, "chaseLimit": 10100}
    assert [(r["passed"], r["reject_reasons"]) for r in body["results"]] == [
        (True, []), (False, ["stop_cap_exceeded"]), (False, ["rr_insufficient"]),
        (False, ["filter_win_prob_low"]), (False, ["price_win_prob_low"]),
    ]
    assert [r["prices"]["stop"] for r in body["results"][1:]] == [9000, 9600, 9600, 9600]


async def test_exclusion_and_skip_are_stored(root: Path) -> None:
    excluded = judgment(filter={**FILTER, "passed": False, "win_prob": 20}, price=None)
    body = (await post_batch(excluded, judgment("000020", price=PRICE_SKIP))).json()
    assert [r["status"] for r in body["results"]] == ["stored", "stored"]
    assert _stored(root)[0]["result"]["reasons"] == ["filter_skip"]
    assert _stored(root, "000020")[0]["result"]["reasons"] == ["price_skip"]


async def test_metadata_is_stored(root: Path) -> None:
    await post_batch(judgment(input_hash="a" * 64))
    saved = _stored(root)[0]["judgment"]
    assert (saved["input_hash"], saved["judged_at"], saved["expires_at"]) == (
        "a" * 64, "2026-12-28T16:30:00+09:00", "2026-12-29T16:30:00+09:00",
    )


async def test_resend_is_duplicate_and_changed_body_is_conflict(root: Path) -> None:
    first = (await post_batch(judgment())).json()["results"][0]
    before = _stored(root)
    body = (await post_batch(judgment(), judgment(filter={**FILTER, "win_prob": 90}), judgment("000020"))).json()
    assert [r["status"] for r in body["results"]] == ["duplicate", "conflict", "stored"]
    assert body["results"][0] == {**first, "status": "duplicate"}
    assert (body["results"][1]["error"], body["results"][1]["id"]) == ("judgment_conflict", f"u-{CODE}")
    assert (body["stored_count"], body["duplicate_count"], body["failed_count"]) == (1, 1, 1)
    assert _stored(root) == before


async def test_storage_failures_are_reported_per_item(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (root / "llm_judgments").mkdir()
    (root / "llm_judgments" / f"{CODE}.json").write_text("{", encoding="utf-8")
    body = (await post_batch(judgment(), judgment("000020"))).json()
    assert [(r["status"], r.get("error")) for r in body["results"]] == [
        ("failed", "llm_judgments_malformed"), ("stored", None),
    ]

    def fail(*args: Any) -> None:
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr("os.replace", fail)
        body = (await post_batch(judgment("000030"))).json()
    assert (body["results"][0]["status"], body["results"][0]["error"]) == ("failed", "storage_failed")
    assert (await post_batch(judgment("000030"))).json()["results"][0]["status"] == "stored"


@pytest.mark.parametrize("changes", [
    {"input_hash": None}, {"expires_at": None}, {"timeframe": None}, {"strategy": "strategy_one_d_v2"},
    {"input_hash": "abc"}, {"expires_at": "2026-12-28T16:30:00+09:00"},
], ids=str)
async def test_universe_metadata_is_required(root: Path, changes: dict[str, Any]) -> None:
    body = (await post_batch(judgment(**changes))).json()
    assert body["results"][0]["error"] == "invalid_judgment"
    assert _stored(root) == []


async def test_other_sources_do_not_need_new_metadata() -> None:
    old = judgment(source="final", timeframe=None)
    del old["input_hash"], old["expires_at"]
    assert (await post_batch(old)).json()["results"][0]["status"] == "stored"


async def test_unencodable_text_rejects_only_that_item() -> None:
    """짝 없는 surrogate 는 JSON 으로는 읽히지만 UTF-8 로 저장하거나 응답할 수 없다."""
    broken = judgment("000020", state={"stock": {"code": "000020", "news": [{"title": "\ud800"}]}})
    response = await post_batch(broken, judgment("000030", **{"\ud800": 1}), judgment())
    assert response.status_code == 200
    assert [r.get("error") for r in response.json()["results"]] == ["invalid_state", "invalid_judgment", None]


async def test_body_limits() -> None:
    """요청 전체는 1MB, 항목 하나는 단건 전송과 같은 256KB 다."""
    def sized(code: str, size: int) -> dict[str, Any]:
        return judgment(code, state={"stock": {"code": code, "news": [{"title": "a", "body": "a" * size}]}})

    body = (await post_batch(sized("000010", 200_000), sized("000020", 200_000), sized("000030", 270_000))).json()
    assert [r.get("error") for r in body["results"]] == [None, None, "payload_too_large"]
    assert (await post_batch(*(sized(f"{i:06}", 200_000) for i in range(6)))).status_code == 413


async def test_envelope_and_auth(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert (await post_batch()).status_code == 422
    assert (await post_batch(*[judgment()] * 101)).status_code == 422
    for token in (None, "wrong"):
        assert (await post_batch(judgment(), token=token)).status_code == 401
    monkeypatch.delenv("SIG_BORA_INGEST_TOKEN")
    assert (await post_batch(judgment())).status_code == 503
    assert _stored(root) == []


# ---- 30거래일 정리 ----


def _aged(day: str, **changes: Any) -> dict[str, Any]:
    return judgment(id=f"{changes.get('source', 'universe')}-{day}", judged_at=f"{day}T16:30:00+09:00",
                    expires_at=f"{day}T18:00:00+09:00", **changes)


async def test_prune_keeps_recent_latest_and_other_sources(root: Path) -> None:
    await post_batch(
        _aged("2026-10-01"), _aged("2026-10-02", source="final"), _aged("2026-10-05", source="strategy", strategy="s"),
        _aged("2026-11-12"), _aged("2026-11-13"), _aged("2026-12-24"),  # 31거래일 전, 30거래일 전, 직전 거래일
        _aged("2026-09-01", timeframe="10m", style="day"),
        judgment("000020", judged_at="2026-10-01T16:30:00+09:00"),
    )
    today = date(2026, 12, 28)
    files = {path: path.read_bytes() for path in (root / "llm_judgments").glob("*.json")}
    assert prune_llm_judgments.run(today) == 2
    assert {path: path.read_bytes() for path in files} == files, "dry-run 은 파일을 바꾸지 않는다"

    assert prune_llm_judgments.run(today, apply=True) == 2
    assert [row["judgment"]["id"] for row in _stored(root)] == [
        "final-2026-10-02", "strategy-2026-10-05", "universe-2026-11-13", "universe-2026-12-24", "universe-2026-09-01",
    ]
    assert len(_stored(root, "000020")) == 1, "오래돼도 최신본은 남긴다"
    assert prune_llm_judgments.run(today, apply=True) == 0
    assert (await get(f"llm-judgments/{CODE}")).json()["representative"]["judged_at"].startswith("2026-12-24")


async def test_prune_reports_corrupt_file_and_continues(root: Path) -> None:
    await post_batch(_aged("2026-10-01"), _aged("2026-12-24"))
    broken = root / "llm_judgments" / "000005.json"
    broken.write_text("{", encoding="utf-8")
    with pytest.raises(LlmJudgmentsMalformedError):
        prune_llm_judgments.run(date(2026, 12, 28), apply=True)
    assert broken.read_text(encoding="utf-8") == "{"
    assert len(_stored(root)) == 1
