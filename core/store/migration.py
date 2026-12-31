"""기존 파일 → SQLite 이관, 대조, SQLite → 호환 파일 복구(롤백).

이관은 반복 실행해도 중복이 생기지 않는다(같은 kind/key 를 덮어쓴다).
기존 파일과 DB는 어느 단계에서도 지우지 않는다.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from .database import StoreError, connect, transaction
from .documents import KINDS, Store, compat_relpath
from .files import dumps_json, file_version, read_json_file, write_text_atomic

GROUPS: dict[str, tuple[str, ...]] = {
    "snapshots": ("judge_screen", "judge_history", "signals", "signals_archive", "market_snapshot"),
    "judgments": ("muse_results", "muse_market", "llm_judgments", "llm_latest", "plan_judgments"),
    "accounts": ("paper_trading", "plan_ledger", "fear_greed_peers", "holding_recommendations"),
}
GROUPS["all"] = KINDS

_KEYED_KINDS = ("judge_history", "signals_archive", "llm_judgments", "llm_latest", "plan_judgments")


def discover_files(store: Store, kinds: tuple[str, ...]) -> list[tuple[str, str, Path]]:
    """이관 대상 호환 파일 (kind, key, path) 목록."""
    found: list[tuple[str, str, Path]] = []
    for kind in kinds:
        if kind in _KEYED_KINDS:
            for key in store.list_keys(kind):
                path = store.compat_path(kind, key)
                if path.exists():
                    found.append((kind, key, path))
        else:
            path = store.compat_path(kind)
            if path.exists():
                found.append((kind, "current", path))
    return found


def import_files(store: Store, group: str = "all") -> dict[str, Any]:
    """호환 파일을 SQLite로 이관한다. 손상 파일은 건너뛰고 errors 에 남긴다."""
    kinds = GROUPS[group]
    imported, unchanged, errors = [], [], []
    conn = connect(store.db_path)
    try:
        for kind, key, path in discover_files(store, kinds):
            try:
                payload = read_json_file(path)
            except (OSError, ValueError, RecursionError) as exc:
                errors.append({"kind": kind, "key": key, "path": str(path), "error": str(exc)})
                continue
            row = conn.execute(
                "SELECT payload_json, source_ino, source_size, source_mtime_ns, source_ctime_ns "
                "FROM documents WHERE kind = ? AND doc_key = ?", (kind, key),
            ).fetchone()
            version = file_version(path)
            if (
                row is not None
                and json.loads(row["payload_json"]) == payload
                and (row["source_ino"], row["source_size"],
                     row["source_mtime_ns"], row["source_ctime_ns"]) == version
            ):
                unchanged.append(f"{kind}/{key}")
                continue
            with transaction(conn):
                store._upsert(conn, kind, key, payload, path, version)
            imported.append(f"{kind}/{key}")
    except sqlite3.Error as exc:
        raise StoreError(f"이관 실패 ({exc})") from exc
    finally:
        conn.close()
    return {"imported": imported, "unchanged": unchanged, "errors": errors}


def verify(store: Store, group: str = "all") -> dict[str, Any]:
    """호환 파일과 DB 내용·건수를 대조한다. 차이가 있으면 mismatches 에 남긴다."""
    kinds = GROUPS[group]
    mismatches, checked = [], 0
    db_docs: dict[tuple[str, str], Any] = {}
    if store.db_path.exists():
        conn = connect(store.db_path)
        try:
            for row in conn.execute("SELECT kind, doc_key, payload_json FROM documents"):
                if row["kind"] in kinds:
                    db_docs[(row["kind"], row["doc_key"])] = json.loads(row["payload_json"])
        finally:
            conn.close()
    file_keys = set()
    for kind, key, path in discover_files(store, kinds):
        file_keys.add((kind, key))
        checked += 1
        try:
            payload = read_json_file(path)
        except (OSError, ValueError, RecursionError) as exc:
            mismatches.append({"kind": kind, "key": key, "reason": f"파일 손상: {exc}"})
            continue
        if (kind, key) not in db_docs:
            mismatches.append({"kind": kind, "key": key, "reason": "DB에 없음"})
        elif db_docs[(kind, key)] != payload:
            mismatches.append({"kind": kind, "key": key, "reason": "내용 다름"})
    db_only = sorted(f"{kind}/{key}" for kind, key in db_docs if (kind, key) not in file_keys)
    return {"checked": checked, "mismatches": mismatches, "db_only": db_only}


def export_files(store: Store, group: str = "all") -> dict[str, Any]:
    """DB의 최신 문서를 호환 파일로 내보낸다(롤백 전 동기화). 파일은 지우지 않는다."""
    kinds = GROUPS[group]
    exported = []
    if not store.db_path.exists():
        return {"exported": exported}
    conn = connect(store.db_path)
    try:
        rows = conn.execute(
            "SELECT kind, doc_key, payload_json FROM documents ORDER BY kind, doc_key",
        ).fetchall()
        for row in rows:
            if row["kind"] not in kinds:
                continue
            path = store.data_dir / compat_relpath(row["kind"], row["doc_key"])
            payload = json.loads(row["payload_json"])
            # 기존 생산자 표기: 판정·정산 문서는 compact, 나머지는 indent=2 였다.
            indent = None if row["kind"] in (
                "judge_screen", "judge_history", "paper_trading", "plan_ledger",
            ) else 2
            write_text_atomic(path, dumps_json(payload, indent=indent))
            with transaction(conn):
                store._upsert(conn, row["kind"], row["doc_key"], payload, path, file_version(path))
            exported.append(f"{row['kind']}/{row['doc_key']}")
    except sqlite3.Error as exc:
        raise StoreError(f"파일 복구 실패 ({exc})") from exc
    finally:
        conn.close()
    return {"exported": exported}
