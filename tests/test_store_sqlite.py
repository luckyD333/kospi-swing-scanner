"""core.store SQLite 저장·이중 기록·읽기 계약 테스트."""
from __future__ import annotations

import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from core.store import (
    Store,
    StoreMalformedError,
    StoreNotFoundError,
    connect,
    transaction,
)

SCREEN = {
    "schema_version": "1.0",
    "generated_at": "2026-12-31T15:30:00+09:00",
    "universe": {"count": 3},
    "algorithms": [],
    "stocks": [{"code": "005930", "score": 80}, {"code": "000660", "score": 70}],
    "failed": [{"code": "035420", "reason": "조회 실패"}],
}


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "data")


def _rows(store: Store, sql: str) -> list[sqlite3.Row]:
    conn = connect(store.db_path)
    try:
        return conn.execute(sql).fetchall()
    finally:
        conn.close()


def test_기본_DB_경로와_환경변수(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SIGBORA_DB_PATH", raising=False)
    assert Store(Path("data")).db_path == Path("data/sigbora.sqlite3")
    assert Store(tmp_path).db_path == tmp_path / "sigbora.sqlite3"
    monkeypatch.setenv("SIGBORA_DB_PATH", str(tmp_path / "custom.db"))
    assert Store(tmp_path / "elsewhere").db_path == tmp_path / "custom.db"
    with pytest.raises(ValueError, match="SIGBORA_STORE_MODE"):
        Store(tmp_path, mode="없는모드")


def test_WAL_연결과_스키마_반복_초기화(store: Store) -> None:
    conn = connect(store.db_path)
    try:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
    finally:
        conn.close()
    conn = connect(store.db_path)  # 두 번째 연결도 스키마 초기화가 안전하다
    try:
        version = conn.execute(
            "SELECT value FROM store_meta WHERE key = 'schema_version'",
        ).fetchone()[0]
        assert version == "1"
    finally:
        conn.close()


def test_트랜잭션_rollback(store: Store) -> None:
    conn = connect(store.db_path)
    try:
        with pytest.raises(RuntimeError), transaction(conn):
            conn.execute(
                "INSERT INTO documents (kind, doc_key, payload_json, updated_at) "
                "VALUES ('signals', 'current', '{}', 'now')",
            )
            raise RuntimeError("실패")
        assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 0
    finally:
        conn.close()


def test_판정_이중_기록과_종목_순서_색인(store: Store) -> None:
    path = store.write("judge_screen", SCREEN, indent=None, allow_nan=False)
    assert json.loads(path.read_text(encoding="utf-8")) == SCREEN
    assert "\n" not in path.read_text(encoding="utf-8")  # compact 표기 유지
    items = _rows(
        store,
        "SELECT section, position, code FROM snapshot_items "
        "WHERE kind = 'judge_screen' ORDER BY section DESC, position",
    )
    assert [(r["section"], r["position"], r["code"]) for r in items] == [
        ("stocks", 0, "005930"), ("stocks", 1, "000660"), ("failed", 0, "035420"),
    ]
    # 호환 파일이 없어도 DB에서 같은 응답을 재현한다.
    path.unlink()
    assert store.read("judge_screen") == SCREEN
    assert store.exists("judge_screen")


def test_대상별_색인_테이블(store: Store) -> None:
    store.write("signals", {"generated_at": "g", "signals": [{"ticker": "005930"}]})
    store.write("signals_archive", {"signals": [{"ticker": "000660"}]}, "2026-12-31")
    store.write("market_snapshot", {"generated_at": "g", "tickers": {"005930": {"current_price": 1}}})
    store.write("judge_history", {**SCREEN, "date": "2026-12-31"}, "2026-12-31", indent=None)
    store.write("muse_results", {"history": [
        {"source": "muse", "generated_at": "g1", "received_at": "r1", "picks": []},
    ]})
    store.write("muse_market", {"history": [
        {"id": "a", "generated_at": "g1", "received_at": "r1"},
    ]})
    store.write("llm_judgments", {"code": "005930", "history": [
        {"judgment": {"id": "j1", "judged_at": "t1"}, "result": {}, "received_at": "r1"},
    ]}, "005930")
    store.write("llm_latest", {"code": "005930", "history_version": [1], "judgment": None}, "005930")
    store.write("plan_judgments", {"date": "2026-12-31", "history": [
        {"code": "005930", "input_hash": "h", "judged_at": "t"},
    ]}, "2026-12-31")
    store.write("paper_trading", {"last_run_date": "2026-12-31", "accounts": {}}, indent=None)
    store.write("plan_ledger", {"last_run_date": "2026-12-31"}, indent=None)
    store.write("fear_greed_peers", {"checked_at": "t", "items": []})
    store.write("holding_recommendations", {"schema_version": "2.0"})

    counts = {
        table: _rows(store, f"SELECT COUNT(*) AS n FROM {table}")[0]["n"]
        for table in (
            "documents", "snapshots", "snapshot_items", "judge_history", "muse_results",
            "muse_market", "llm_judgments", "llm_latest", "plan_judgments",
            "account_states", "aux_state",
        )
    }
    assert counts == {
        "documents": 13, "snapshots": 4, "snapshot_items": 6, "judge_history": 1,
        "muse_results": 1, "muse_market": 1, "llm_judgments": 1, "llm_latest": 1,
        "plan_judgments": 1, "account_states": 2, "aux_state": 2,
    }
    assert store.list_keys("judge_history") == ["2026-12-31"]
    assert store.list_keys("llm_judgments") == ["005930"]


def test_외부에서_바뀐_파일이_읽기에서_우선(store: Store) -> None:
    store.write("market_snapshot", {"generated_at": "g1", "tickers": {}})
    compat = store.compat_path("market_snapshot")
    compat.write_text(json.dumps({"generated_at": "g2", "tickers": {}}), encoding="utf-8")
    # 읽기는 파일 값을 쓰고 DB를 바꾸지 않는다.
    assert store.read("market_snapshot")["generated_at"] == "g2"
    row = _rows(store, "SELECT generated_at FROM documents WHERE kind = 'market_snapshot'")[0]
    assert row["generated_at"] == "g1"
    # 다음 쓰기가 DB를 다시 맞춘다.
    store.write("market_snapshot", {"generated_at": "g3", "tickers": {}})
    assert store.read("market_snapshot")["generated_at"] == "g3"


def test_모드별_읽기_쓰기(tmp_path: Path) -> None:
    file_store = Store(tmp_path / "data", mode="file")
    file_store.write("signals", {"signals": []})
    assert not file_store.db_path.exists()
    assert file_store.read("signals") == {"signals": []}

    dual = Store(tmp_path / "data", mode="dual")
    dual.write("signals", {"signals": [{"ticker": "005930"}]})
    assert dual.db_path.exists()
    dual.compat_path("signals").write_text('{"signals": []}', encoding="utf-8")
    assert dual.read("signals") == {"signals": []}  # dual 은 파일 기준
    dual.compat_path("signals").unlink()
    assert dual.read("signals")["signals"][0]["ticker"] == "005930"  # 없으면 DB


def test_없음과_손상_구분_읽기는_DB를_만들지_않음(store: Store) -> None:
    with pytest.raises(StoreNotFoundError):
        store.read("signals")
    assert store.read_optional("signals") is None
    assert store.version("signals") is None
    assert not store.db_path.exists()

    store.write("signals", {"signals": []})
    store.compat_path("signals").write_text("{깨짐", encoding="utf-8")
    with pytest.raises(StoreMalformedError):
        store.read("signals")


def test_부분_갱신_병합과_없으면_쓰지_않음(store: Store) -> None:
    assert store.update("market_snapshot", lambda current: None) is None
    assert not store.exists("market_snapshot")

    store.write("market_snapshot", {
        "generated_at": "g", "tickers": {"005930": {"current_price": 1}, "000660": {"current_price": 2}},
    })

    def merge(snapshot: dict) -> dict:
        snapshot["tickers"]["005930"].update(current_price=10, quoted_at="t")
        return snapshot

    merged = store.update("market_snapshot", merge)
    assert merged["tickers"]["005930"]["current_price"] == 10
    assert merged["tickers"]["000660"]["current_price"] == 2  # 기존 필드 보존
    store.compat_path("market_snapshot").unlink()
    assert store.read("market_snapshot")["tickers"]["005930"]["quoted_at"] == "t"


def test_동시_갱신_유실_없음(store: Store) -> None:
    store.write("fear_greed_peers", {"checked_at": "t", "items": [], "n": 0})

    def bump(_: int) -> None:
        Store(store.data_dir).update(
            "fear_greed_peers",
            lambda current: {**current, "n": current["n"] + 1},
        )

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(bump, range(40)))
    assert store.read("fear_greed_peers")["n"] == 40


def test_버전은_쓰기마다_달라짐(store: Store) -> None:
    store.write("signals", {"signals": []})
    first = store.version("signals")
    store.write("signals", {"signals": [{"ticker": "005930"}]})
    assert store.version("signals") != first


def test_여러_문서의_버전은_하나씩_구한_버전과_같음(store: Store) -> None:
    assert store.versions("llm_judgments", ["000010"]) == {}
    for code in ("000010", "000020"):
        store.write("llm_judgments", {"code": code, "history": ["한글"]}, code)
    store.compat_path("llm_judgments", "000020").unlink()  # DB 에만 있다
    store.compat_path("llm_judgments", "000030").write_text("{}", encoding="utf-8")  # 파일에만 있다

    codes = ["000010", "000020", "000030", "000040"]
    versions = store.versions("llm_judgments", codes)
    assert list(versions) == codes[:3]
    assert versions == {code: store.version("llm_judgments", code) for code in codes[:3]}
