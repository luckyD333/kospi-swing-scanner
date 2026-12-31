"""SQLite 연결과 트랜잭션. WAL 로 배치 쓰기와 API 읽기가 서로 막지 않게 한다."""
from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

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


@contextmanager
def write_transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """이미 연 트랜잭션이 있으면 그 안에서 쓰고, 없으면 새로 연다. SQLite 오류는 StoreError 로 바꾼다."""
    try:
        if conn.in_transaction:
            yield conn
        else:
            with transaction(conn):
                yield conn
    except sqlite3.Error as exc:
        raise StoreError(f"SQLite 저장 실패: {exc}") from exc


def fetch_existing(path: str | Path, sql: str, params: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
    """조회만 한다. DB 나 표가 아직 없으면 만들지 않고 빈 목록을 준다."""
    if not Path(path).exists():
        return []
    try:
        with closing(connect_existing(path)) as conn:
            return conn.execute(sql, params).fetchall()
    except sqlite3.Error as exc:
        if isinstance(exc, sqlite3.OperationalError) and "no such table" in str(exc):
            return []
        raise StoreError(f"SQLite 조회 실패: {path} ({exc})") from exc
