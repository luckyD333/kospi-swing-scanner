"""SQLite 테이블 정의.

``documents`` 가 기존 JSON payload 전체를 보존하는 기준 저장소이고, 나머지 테이블은
종목별·날짜별 조회와 이력 확인을 위한 색인(projection)이다. 두 벌은 같은
트랜잭션에서 함께 갱신되므로 어긋나지 않는다. 기존 응답 재현은 documents 로 한다.
"""
from __future__ import annotations

import sqlite3

SCHEMA_VERSION = 1

_DDL = """
CREATE TABLE IF NOT EXISTS store_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS documents (
    kind TEXT NOT NULL,
    doc_key TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    generated_at TEXT,
    updated_at TEXT NOT NULL,
    source_path TEXT,
    source_ino INTEGER,
    source_size INTEGER,
    source_mtime_ns INTEGER,
    source_ctime_ns INTEGER,
    PRIMARY KEY (kind, doc_key)
);
CREATE TABLE IF NOT EXISTS snapshots (
    kind TEXT NOT NULL,
    doc_key TEXT NOT NULL,
    generated_at TEXT,
    item_count INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (kind, doc_key)
);
CREATE TABLE IF NOT EXISTS snapshot_items (
    kind TEXT NOT NULL,
    doc_key TEXT NOT NULL,
    section TEXT NOT NULL,
    position INTEGER NOT NULL,
    code TEXT,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (kind, doc_key, section, position)
);
CREATE INDEX IF NOT EXISTS idx_snapshot_items_code ON snapshot_items (kind, code);
CREATE TABLE IF NOT EXISTS judge_history (
    date TEXT PRIMARY KEY,
    generated_at TEXT,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS muse_results (
    position INTEGER PRIMARY KEY,
    source TEXT,
    generated_at TEXT,
    received_at TEXT,
    payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS muse_market (
    position INTEGER PRIMARY KEY,
    entry_id TEXT,
    generated_at TEXT,
    received_at TEXT,
    payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS llm_judgments (
    code TEXT NOT NULL,
    position INTEGER NOT NULL,
    judgment_id TEXT,
    judged_at TEXT,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (code, position)
);
CREATE INDEX IF NOT EXISTS idx_llm_judgments_id ON llm_judgments (code, judgment_id);
CREATE TABLE IF NOT EXISTS llm_latest (
    code TEXT PRIMARY KEY,
    payload_json TEXT,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plan_judgments (
    date TEXT NOT NULL,
    position INTEGER NOT NULL,
    code TEXT,
    input_hash TEXT,
    judged_at TEXT,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (date, position)
);
CREATE INDEX IF NOT EXISTS idx_plan_judgments_code ON plan_judgments (date, code);
CREATE TABLE IF NOT EXISTS account_states (
    kind TEXT PRIMARY KEY,
    last_run_date TEXT,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS aux_state (
    kind TEXT PRIMARY KEY,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS external_services (
    service_id TEXT PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    description TEXT,
    scopes_json TEXT NOT NULL,
    allowed_kinds_json TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1,
    token_hash TEXT,
    token_issued_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_external_services_token ON external_services (token_hash);
CREATE TABLE IF NOT EXISTS external_information (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    service_id TEXT NOT NULL REFERENCES external_services (service_id),
    external_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    ticker TEXT,
    kind TEXT NOT NULL,
    as_of TEXT NOT NULL,
    expires_at TEXT,
    payload_json TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    received_at TEXT NOT NULL,
    UNIQUE (service_id, external_id, version)
);
CREATE INDEX IF NOT EXISTS idx_external_information_latest
    ON external_information (service_id, external_id, version DESC);
CREATE INDEX IF NOT EXISTS idx_external_information_ticker
    ON external_information (ticker, kind, as_of DESC);
CREATE TABLE IF NOT EXISTS ticker_values (
    code TEXT PRIMARY KEY,
    version INTEGER NOT NULL,
    passed INTEGER NOT NULL,
    confidence REAL,
    score REAL,
    entry INTEGER,
    stop INTEGER,
    target INTEGER,
    reason TEXT,
    judged_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ticker_news (
    code TEXT NOT NULL,
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    published_at TEXT NOT NULL,
    publisher TEXT,
    summary TEXT,
    PRIMARY KEY (code, url)
);
CREATE INDEX IF NOT EXISTS idx_ticker_news_latest ON ticker_news (code, published_at DESC);
CREATE TABLE IF NOT EXISTS ticker_list (
    position INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    market TEXT,
    type TEXT NOT NULL
);
"""


def ensure_schema(conn: sqlite3.Connection) -> None:
    """테이블을 만든다. 반복 호출해도 안전하다."""
    conn.executescript(_DDL)
    conn.execute(
        "INSERT INTO store_meta (key, value) VALUES ('schema_version', ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (str(SCHEMA_VERSION),),
    )
