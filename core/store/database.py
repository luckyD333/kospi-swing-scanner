"""SQLite 연결과 트랜잭션. WAL 로 배치 쓰기와 API 읽기가 서로 막지 않게 한다."""
from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

_BUSY_TIMEOUT_MS = 5000


class StoreError(OSError):
    """저장 실패. 기존 호출부의 OSError 처리(배치 실패 알림 등)를 그대로 탄다."""


def connect(path: str | Path) -> sqlite3.Connection:
    """DB 연결을 열고 스키마를 보장한다. 부모 디렉터리는 만든다."""
    target = Path(path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(target, timeout=_BUSY_TIMEOUT_MS / 1000, isolation_level=None)
    except (OSError, sqlite3.Error) as exc:
        raise StoreError(f"SQLite 연결 실패: {target} ({exc})") from exc
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute(f"PRAGMA busy_timeout={_BUSY_TIMEOUT_MS}")
        conn.execute("PRAGMA synchronous=FULL")
        conn.execute("PRAGMA foreign_keys=ON")
        from .schema import ensure_schema

        ensure_schema(conn)
    except sqlite3.Error as exc:
        conn.close()
        raise StoreError(f"SQLite 초기화 실패: {target} ({exc})") from exc
    return conn


def connect_existing(path: str | Path) -> sqlite3.Connection:
    """이미 있는 DB를 조회용으로 연다. 스키마를 만들지 않아 빈 DB가 그대로 남는다.

    조회 전용 연결(``mode=ro``)은 WAL DB의 ``-shm`` 을 못 만들면 실패하므로 쓰지 않는다.
    """
    conn = sqlite3.connect(path, timeout=_BUSY_TIMEOUT_MS / 1000)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """BEGIN IMMEDIATE 트랜잭션. 예외면 rollback 한다."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")
