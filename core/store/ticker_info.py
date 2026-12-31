"""종목 뉴스와 종목 목록 저장. 입력 형식은 호출부가 검사한다."""
from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from datetime import UTC
from pathlib import Path
from typing import Any

from .database import fetch_existing, write_transaction


def save_news(conn: sqlite3.Connection, code: str, items: Iterable[dict[str, Any]]) -> None:
    """한 종목의 뉴스를 한 트랜잭션에 저장한다. 같은 링크는 나중에 보낸 내용으로 바꾼다.

    항목은 title, url, published_at(시간대가 있는 datetime)이 필수이고 publisher, summary 는 없어도 된다.
    """
    rows = [
        (code.upper(), item["url"], item["title"],
         # 문자열로 정렬해도 시각 순서가 되도록 UTC 와 자릿수를 맞춘다
         item["published_at"].astimezone(UTC).isoformat(timespec="microseconds"),
         item.get("publisher"), item.get("summary"))
        for item in items
    ]
    with write_transaction(conn):
        conn.executemany(
            "INSERT INTO ticker_news (code, url, title, published_at, publisher, summary)"
            " VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (code, url) DO UPDATE SET title = excluded.title,"
            " published_at = excluded.published_at, publisher = excluded.publisher, summary = excluded.summary",
            rows,
        )


def read_news(db_path: str | Path, code: str, limit: int = 100) -> list[dict[str, Any]]:
    """발행 시각이 늦은 순서로 준다. published_at 은 UTC ISO 문자열이다."""
    rows = fetch_existing(
        db_path,
        "SELECT title, url, published_at, publisher, summary FROM ticker_news WHERE code = ?"
        " ORDER BY published_at DESC, url LIMIT ?",
        (code.upper(), limit),
    )
    return [dict(row) for row in rows]


def replace_ticker_list(conn: sqlite3.Connection, rows: Iterable[dict[str, Any]]) -> None:
    """종목 목록 전체를 한 번에 바꾼다. 항목은 code, name, market(모르면 None), type(stock 또는 etf)이다."""
    with write_transaction(conn):
        conn.execute("DELETE FROM ticker_list")
        conn.executemany(
            "INSERT INTO ticker_list (code, name, market, type) VALUES (:code, :name, :market, :type)", rows,
        )


def read_ticker_list(db_path: str | Path) -> list[dict[str, Any]]:
    """저장한 순서(주식, ETF)대로 준다."""
    return [dict(row) for row in fetch_existing(
        db_path, "SELECT code, name, market, type FROM ticker_list ORDER BY position",
    )]
