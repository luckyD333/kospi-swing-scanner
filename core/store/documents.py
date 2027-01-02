"""판정·신호·수신·정산 문서의 SQLite 저장과 호환 파일 이중 기록.

저장 단위는 기존 JSON 파일 1개 = 문서 1건(kind + key)이다. payload 전체를
``documents`` 에 보존해 기존 API 응답을 그대로 재현하고, 종목·이력 단위 조회용
색인 테이블을 같은 트랜잭션에서 함께 갱신한다.

쓰기 순서: 호환 파일 원자 교체 → SQLite 트랜잭션. 중간에 실패하면 파일이 더
새것으로 남고, 읽기는 그 파일 값을 쓰므로 결과가 누락되지 않는다. DB 반영은
다음 쓰기나 이관(scripts/migrate_store.py import)이 한다.
읽기(sqlite 모드): DB 기준. 호환 파일이 DB 기록 당시와 다르면(외부에서 바뀐
파일) 그 파일 값을 돌려준다(읽기는 파일을 만들거나 바꾸지 않는다).
파일이 없으면 DB에서 읽는다. API의 신호·판정·시장 스냅샷은 DB에서만 읽는다.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from collections.abc import Callable, Iterable
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import paths
from .database import StoreError, connect, connect_existing, transaction, write_transaction
from .files import dumps_json, file_version, read_json_file, read_text_file, write_text_atomic

logger = logging.getLogger(__name__)

__all__ = [
    "KINDS",
    "Store",
    "StoreError",
    "StoreMalformedError",
    "StoreNotFoundError",
    "compat_relpath",
    "get_store",
]


class StoreNotFoundError(FileNotFoundError):
    """문서가 파일에도 DB에도 없다. 기존 FileNotFoundError 처리와 호환된다."""


class StoreMalformedError(ValueError):
    """문서를 읽을 수 없거나 JSON 구조가 깨졌다. 기존 ValueError 처리와 호환된다."""


# kind -> 호환 파일 상대 경로. {key} 는 날짜·종목코드다.
_COMPAT_PATHS: dict[str, str] = {
    "judge_screen": "judge_screen.json",
    "judge_history": "judge_history/{key}.json",
    "signals": "signals.json",
    "signals_archive": "archive/signals_{key}.json",
    "market_snapshot": "market_snapshot.json",
    "muse_results": "muse_results.json",
    "muse_market": "muse_market.json",
    "llm_judgments": "llm_judgments/{key}.json",
    "llm_latest": "llm_judgments/latest/{key}.json",
    "plan_judgments": "plan_judgments/{key}.json",
    "paper_trading": "paper_trading.json",
    "plan_ledger": "plan_ledger.json",
    "fear_greed_peers": "fear_greed_peers.json",
    "holding_recommendations": "holding_recommendations.json",
}
KINDS = tuple(_COMPAT_PATHS)

# list_keys 용 호환 디렉터리 glob. kind -> (상대 디렉터리, 패턴, key 추출 접두/접미)
_LIST_PATTERNS: dict[str, tuple[str, str, str, str]] = {
    "judge_history": ("judge_history", "????-??-??.json", "", ".json"),
    "signals_archive": ("archive", "signals_????-??-??.json", "signals_", ".json"),
    "llm_judgments": ("llm_judgments", "*.json", "", ".json"),
    "llm_latest": ("llm_judgments/latest", "*.json", "", ".json"),
    "plan_judgments": ("plan_judgments", "????-??-??.json", "", ".json"),
}

_SNAPSHOT_KINDS = {"judge_screen", "judge_history", "signals", "signals_archive", "market_snapshot"}

# API(Store(api=True))가 DB 에서만 읽는 종류. 나머지 종류는 기존 읽기 규칙 그대로다.
_API_DB_ONLY_KINDS = frozenset({"signals", "market_snapshot", "judge_screen"})


def compat_relpath(kind: str, key: str = "current") -> Path:
    try:
        template = _COMPAT_PATHS[kind]
    except KeyError:
        raise ValueError(f"알 수 없는 저장 종류: {kind!r}") from None
    return Path(template.format(key=key))


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def _generated_at(payload: Any) -> str | None:
    if isinstance(payload, dict):
        value = payload.get("generated_at")
        if isinstance(value, str):
            return value
    return None


def _snapshot_items(kind: str, payload: Any) -> list[tuple[str, int, str | None, Any]]:
    """(section, position, code, item) 목록. 기존 순서를 그대로 보존한다."""
    items: list[tuple[str, int, str | None, Any]] = []
    if not isinstance(payload, dict):
        return items
    if kind in ("judge_screen", "judge_history"):
        for section in ("stocks", "failed"):
            rows = payload.get(section)
            if isinstance(rows, list):
                items.extend(
                    (section, i, row.get("code") if isinstance(row, dict) else None, row)
                    for i, row in enumerate(rows)
                )
    elif kind in ("signals", "signals_archive"):
        rows = payload.get("signals")
        if isinstance(rows, list):
            items.extend(
                ("signals", i, row.get("ticker") if isinstance(row, dict) else None, row)
                for i, row in enumerate(rows)
            )
    elif kind == "market_snapshot":
        tickers = payload.get("tickers")
        if isinstance(tickers, dict):
            items.extend(("tickers", i, code, row) for i, (code, row) in enumerate(tickers.items()))
    return items


def _history_rows(payload: Any) -> list[Any]:
    if isinstance(payload, dict) and isinstance(payload.get("history"), list):
        return payload["history"]
    return []


class Store:
    """데이터 디렉터리 1개에 묶인 저장소. DB 경로는 paths.db_path 규칙을 따른다.

    ``batch=True``: DB 장애에도 배치가 멈추지 않도록 조회·기록 실패를 기록하고 파일을 쓴다.
    ``api=True``: 신호·시장 스냅샷·판정을 DB 에서만 읽고, 스키마를 만들지 않는다(sqlite 모드 한정).
    """

    def __init__(
        self,
        data_dir: str | Path | None = None,
        *,
        db_path: str | Path | None = None,
        mode: str | None = None,
        batch: bool = False,
        api: bool = False,
    ) -> None:
        self.data_dir = paths.data_dir(data_dir)
        self.db_path = paths.db_path(db_path, base_dir=self.data_dir)
        self.mode = paths.store_mode(mode)
        self.batch = batch
        self.api = api and self.mode == "sqlite"

    def _db_only(self, kind: str) -> bool:
        """API 가 DB 만 보는 종류. 호환 파일이 남아 있어도 읽지 않는다."""
        return self.api and kind in _API_DB_ONLY_KINDS

    # -- 경로 -------------------------------------------------------------
    def compat_path(self, kind: str, key: str = "current", override: str | Path | None = None) -> Path:
        return Path(override) if override is not None else self.data_dir / compat_relpath(kind, key)

    # -- DB 내부 ----------------------------------------------------------
    def _connect(self) -> sqlite3.Connection:
        return connect(self.db_path)

    def _db_row(self, kind: str, key: str, *, strict: bool = False) -> sqlite3.Row | None:
        rows = self._db_rows(
            "SELECT * FROM documents WHERE kind = ? AND doc_key = ?", (kind, key), f"{kind}/{key}", strict=strict,
        )
        return rows[0] if rows else None

    def _db_rows(self, sql: str, params: tuple[str, ...], label: str, *, strict: bool = False) -> list[sqlite3.Row]:
        """DB가 아직 없으면 만들지 않고 빈 목록. 읽기만으로 DB 파일을 만들지 않는다.

        ``strict=True`` 면 배치에서도 조회 실패를 자료 없음으로 바꾸지 않고 StoreError 를 낸다.
        """
        if self.mode == "file" or not self.db_path.exists():
            return []
        try:
            with closing(connect_existing(self.db_path) if self.api else self._connect()) as conn:
                return conn.execute(sql, params).fetchall()
        except (OSError, sqlite3.Error) as exc:
            if self.api:
                # 빈 DB 에는 documents 테이블이 없다. 자료가 아직 없는 것과 같게 본다.
                if isinstance(exc, sqlite3.OperationalError) and "no such table" in str(exc):
                    return []
                raise StoreMalformedError(f"SQLite 조회 실패: {label} ({exc})") from exc
            if not self.batch or strict:
                raise StoreError(f"SQLite 조회 실패: {label} ({exc})") from exc
            logger.error("SQLite 조회 실패, 배치에서 파일 사용: %s (%s)", label, exc)
            return []

    def _upsert(self, conn: sqlite3.Connection, kind: str, key: str, payload: Any,
                compat: Path, version: tuple[int, int, int, int] | None) -> None:
        """documents 와 색인 테이블을 함께 갱신한다. 호출부가 트랜잭션을 연다."""
        payload_json = dumps_json(payload, indent=None)
        updated_at = _now_iso()
        ino, size, mtime_ns, ctime_ns = version or (None, None, None, None)
        conn.execute(
            """
            INSERT INTO documents (kind, doc_key, payload_json, generated_at, updated_at,
                                   source_path, source_ino, source_size,
                                   source_mtime_ns, source_ctime_ns)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(kind, doc_key) DO UPDATE SET
                payload_json = excluded.payload_json,
                generated_at = excluded.generated_at,
                updated_at = excluded.updated_at,
                source_path = excluded.source_path,
                source_ino = excluded.source_ino,
                source_size = excluded.source_size,
                source_mtime_ns = excluded.source_mtime_ns,
                source_ctime_ns = excluded.source_ctime_ns
            """,
            (kind, key, payload_json, _generated_at(payload), updated_at,
             str(compat), ino, size, mtime_ns, ctime_ns),
        )
        self._project(conn, kind, key, payload, payload_json, updated_at)

    def _project(self, conn: sqlite3.Connection, kind: str, key: str, payload: Any,
                 payload_json: str, updated_at: str) -> None:
        if kind in _SNAPSHOT_KINDS:
            items = _snapshot_items(kind, payload)
            conn.execute(
                "INSERT INTO snapshots (kind, doc_key, generated_at, item_count, updated_at) "
                "VALUES (?, ?, ?, ?, ?) ON CONFLICT(kind, doc_key) DO UPDATE SET "
                "generated_at = excluded.generated_at, item_count = excluded.item_count, "
                "updated_at = excluded.updated_at",
                (kind, key, _generated_at(payload), len(items), updated_at),
            )
            conn.execute(
                "DELETE FROM snapshot_items WHERE kind = ? AND doc_key = ?", (kind, key),
            )
            conn.executemany(
                "INSERT INTO snapshot_items (kind, doc_key, section, position, code, payload_json) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                [(kind, key, section, pos, code, dumps_json(item, indent=None))
                 for section, pos, code, item in items],
            )
        if kind == "judge_history":
            conn.execute(
                "INSERT INTO judge_history (date, generated_at, payload_json, updated_at) "
                "VALUES (?, ?, ?, ?) ON CONFLICT(date) DO UPDATE SET "
                "generated_at = excluded.generated_at, payload_json = excluded.payload_json, "
                "updated_at = excluded.updated_at",
                (key, _generated_at(payload), payload_json, updated_at),
            )
        elif kind == "muse_results":
            conn.execute("DELETE FROM muse_results")
            conn.executemany(
                "INSERT INTO muse_results (position, source, generated_at, received_at, payload_json) "
                "VALUES (?, ?, ?, ?, ?)",
                [(i, row.get("source"), row.get("generated_at"), row.get("received_at"),
                  dumps_json(row, indent=None))
                 for i, row in enumerate(_history_rows(payload)) if isinstance(row, dict)],
            )
        elif kind == "muse_market":
            conn.execute("DELETE FROM muse_market")
            conn.executemany(
                "INSERT INTO muse_market (position, entry_id, generated_at, received_at, payload_json) "
                "VALUES (?, ?, ?, ?, ?)",
                [(i, row.get("id"), row.get("generated_at"), row.get("received_at"),
                  dumps_json(row, indent=None))
                 for i, row in enumerate(_history_rows(payload)) if isinstance(row, dict)],
            )
        elif kind == "llm_judgments":
            conn.execute("DELETE FROM llm_judgments WHERE code = ?", (key,))
            rows = []
            for i, row in enumerate(_history_rows(payload)):
                judgment = row.get("judgment") if isinstance(row, dict) else None
                judgment = judgment if isinstance(judgment, dict) else {}
                rows.append((key, i, judgment.get("id"), judgment.get("judged_at"),
                             dumps_json(row, indent=None)))
            conn.executemany(
                "INSERT INTO llm_judgments (code, position, judgment_id, judged_at, payload_json) "
                "VALUES (?, ?, ?, ?, ?)", rows,
            )
        elif kind == "llm_latest":
            judgment = payload.get("judgment") if isinstance(payload, dict) else None
            conn.execute(
                "INSERT INTO llm_latest (code, payload_json, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(code) DO UPDATE SET payload_json = excluded.payload_json, "
                "updated_at = excluded.updated_at",
                (key, None if judgment is None else dumps_json(judgment, indent=None), updated_at),
            )
        elif kind == "plan_judgments":
            conn.execute("DELETE FROM plan_judgments WHERE date = ?", (key,))
            conn.executemany(
                "INSERT INTO plan_judgments (date, position, code, input_hash, judged_at, payload_json) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                [(key, i, row.get("code"), row.get("input_hash"), row.get("judged_at"),
                  dumps_json(row, indent=None))
                 for i, row in enumerate(_history_rows(payload)) if isinstance(row, dict)],
            )
        elif kind in ("paper_trading", "plan_ledger"):
            last = payload.get("last_run_date") if isinstance(payload, dict) else None
            conn.execute(
                "INSERT INTO account_states (kind, last_run_date, payload_json, updated_at) "
                "VALUES (?, ?, ?, ?) ON CONFLICT(kind) DO UPDATE SET "
                "last_run_date = excluded.last_run_date, payload_json = excluded.payload_json, "
                "updated_at = excluded.updated_at",
                (kind, last if isinstance(last, str) else None, payload_json, updated_at),
            )
        elif kind in ("fear_greed_peers", "holding_recommendations"):
            conn.execute(
                "INSERT INTO aux_state (kind, payload_json, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(kind) DO UPDATE SET payload_json = excluded.payload_json, "
                "updated_at = excluded.updated_at",
                (kind, payload_json, updated_at),
            )

    def _write_db(self, kind: str, key: str, payload: Any, compat: Path) -> None:
        conn = self._connect()
        try:
            with transaction(conn):
                self._upsert(conn, kind, key, payload, compat, file_version(compat))
        except sqlite3.Error as exc:
            raise StoreError(f"SQLite 기록 실패: {kind}/{key} ({exc})") from exc
        finally:
            conn.close()

    # -- 읽기 -------------------------------------------------------------
    def _read_file(self, kind: str, key: str, compat: Path) -> Any:
        try:
            return read_json_file(compat)
        except FileNotFoundError:
            raise StoreNotFoundError(f"{kind}/{key} 없음: {compat}") from None
        except (OSError, ValueError, RecursionError) as exc:
            raise StoreMalformedError(f"{kind}/{key} 손상: {compat} ({exc})") from exc

    @staticmethod
    def _row_payload(row: sqlite3.Row, kind: str, key: str) -> Any:
        try:
            return json.loads(row["payload_json"])
        except (ValueError, RecursionError) as exc:
            raise StoreMalformedError(f"{kind}/{key} DB payload 손상 ({exc})") from exc

    @staticmethod
    def _row_matches_file(row: sqlite3.Row, version: tuple[int, int, int, int] | None) -> bool:
        if version is None:
            return False
        recorded = (row["source_ino"], row["source_size"],
                    row["source_mtime_ns"], row["source_ctime_ns"])
        return recorded == version

    def read(
        self, kind: str, key: str = "current", *, compat_path: str | Path | None = None,
    ) -> Any:
        """문서를 읽는다. 없으면 StoreNotFoundError, 손상이면 StoreMalformedError."""
        compat = self.compat_path(kind, key, compat_path)
        if self.mode == "file":
            return self._read_file(kind, key, compat)
        try:
            row = self._db_row(kind, key, strict=True)
        except StoreError:
            # 호환 파일까지 없으면 자료 없음과 구분할 수 없다. 배치가 기존 자료를 덮어쓰지 않게 알린다.
            if not self.batch or not compat.exists():
                raise
            logger.error("SQLite 조회 실패, 배치에서 호환 파일 사용: %s/%s", kind, key)
            return self._read_file(kind, key, compat)
        if self._db_only(kind):
            if row is None:
                raise StoreNotFoundError(f"{kind}/{key} 없음")
            return self._row_payload(row, kind, key)
        version = file_version(compat)
        if self.mode == "dual":
            if version is not None:
                return self._read_file(kind, key, compat)
            if row is not None:
                return self._row_payload(row, kind, key)
            raise StoreNotFoundError(f"{kind}/{key} 없음: {compat}")
        # sqlite 모드: DB 기준. 파일이 DB 기록 이후 바뀌었으면 파일 값을 쓴다.
        if version is not None and (row is None or not self._row_matches_file(row, version)):
            return self._read_file(kind, key, compat)
        if row is not None:
            return self._row_payload(row, kind, key)
        raise StoreNotFoundError(f"{kind}/{key} 없음: {compat}")

    def read_optional(
        self, kind: str, key: str = "current", *, compat_path: str | Path | None = None,
    ) -> Any | None:
        """없으면 None. 손상은 그대로 StoreMalformedError 다."""
        try:
            return self.read(kind, key, compat_path=compat_path)
        except StoreNotFoundError:
            return None

    def exists(self, kind: str, key: str = "current", *, compat_path: str | Path | None = None) -> bool:
        compat = self.compat_path(kind, key, compat_path)
        if not self._db_only(kind) and compat.exists():
            return True
        return self._db_row(kind, key) is not None

    def version(
        self, kind: str, key: str = "current", *, compat_path: str | Path | None = None,
    ) -> tuple[int, ...] | None:
        """캐시 키용 버전. 파일·DB 어느 쪽이 바뀌어도 달라지고, 둘 다 없으면 None."""
        return self._versions(kind, {key: self.compat_path(kind, key, compat_path)}).get(key)

    def versions(self, kind: str, keys: Iterable[str]) -> dict[str, tuple[int, ...]]:
        """여러 문서의 version 을 조회 한 번으로 구한다. 파일에도 DB 에도 없는 key 는 뺀다."""
        return self._versions(kind, {key: self.compat_path(kind, key) for key in keys})

    def _versions(self, kind: str, compat: dict[str, Path]) -> dict[str, tuple[int, ...]]:
        rows = self._db_rows(
            "SELECT doc_key, updated_at, length(payload_json) AS size FROM documents "
            "WHERE kind = ? AND doc_key IN (SELECT value FROM json_each(?))",
            (kind, json.dumps(list(compat))), f"{kind} 버전",
        )
        db_versions = {
            row["doc_key"]: (int(datetime.fromisoformat(row["updated_at"]).timestamp() * 1_000_000_000), row["size"])
            for row in rows
        }
        if self._db_only(kind):
            return db_versions
        versions = {}
        for key, path in compat.items():
            db_v, file_v = db_versions.get(key), file_version(path)
            if db_v is not None or file_v is not None:
                versions[key] = (*(db_v or (0, 0)), *(file_v or (0, 0, 0, 0)))
        return versions

    def list_keys(self, kind: str) -> list[str]:
        """날짜·종목코드 key 목록(최신순). 호환 파일과 DB의 합집합이다."""
        keys: set[str] = set()
        pattern = _LIST_PATTERNS.get(kind)
        if pattern is not None:
            directory, glob, prefix, suffix = pattern
            for path in (self.data_dir / directory).glob(glob):
                name = path.name
                if name.startswith(prefix) and name.endswith(suffix):
                    keys.add(name[len(prefix):-len(suffix)] if suffix else name[len(prefix):])
        if self.mode != "file" and self.db_path.exists():
            conn = self._connect()
            try:
                rows = conn.execute(
                    "SELECT doc_key FROM documents WHERE kind = ?", (kind,),
                ).fetchall()
                keys.update(row["doc_key"] for row in rows)
            except sqlite3.Error as exc:
                raise StoreError(f"SQLite 조회 실패: {kind} 목록 ({exc})") from exc
            finally:
                conn.close()
        return sorted(keys, reverse=True)

    # -- 쓰기 -------------------------------------------------------------
    def write(
        self,
        kind: str,
        payload: Any,
        key: str = "current",
        *,
        compat_path: str | Path | None = None,
        indent: int | None = 2,
        fsync: bool = False,
        allow_nan: bool = True,
        default: Callable[[Any], Any] | None = None,
        tmp_style: str = "pid",
        also: Callable[[sqlite3.Connection], None] | None = None,
    ) -> Path:
        """호환 파일과 SQLite에 함께 쓴다(file 모드는 파일만). 호환 파일 경로를 돌려준다.

        파일 표기(indent 등)는 기존 생산자 형식을 그대로 받는다. DB에는 파일에
        쓴 것과 같은 내용을 파싱해 보관하므로 default=str 같은 변환도 일치한다.
        ``also`` 는 같은 트랜잭션에서 함께 저장할 변경이다. 하나라도 실패하면 문서도 저장하지 않는다.
        """
        compat = self.compat_path(kind, key, compat_path)
        text = dumps_json(payload, indent=indent, allow_nan=allow_nan, default=default)
        if also is not None:
            self._write_with(also, kind, key, text, compat, fsync=fsync, tmp_style=tmp_style)
            return compat
        write_text_atomic(compat, text, fsync=fsync, tmp_style=tmp_style)
        if self.mode != "file":
            try:
                self._write_db(kind, key, json.loads(text), compat)
            except OSError as exc:
                if not self.batch:
                    raise
                logger.error("SQLite 기록 실패, 파일 저장 완료: %s/%s (%s)", kind, key, exc)
        return compat

    def _write_with(self, also: Callable[[sqlite3.Connection], None], kind: str, key: str, text: str,
                    compat: Path, **file_options: Any) -> None:
        """also 의 변경과 문서를 한 트랜잭션에 저장한다. 실패하면 호환 파일도 이전 내용으로 되돌린다."""
        previous = read_text_file(compat) if compat.exists() else None
        replaced = False
        with closing(self._connect()) as conn:
            try:
                with write_transaction(conn):
                    also(conn)
                    write_text_atomic(compat, text, **file_options)
                    replaced = True
                    if self.mode != "file":
                        self._upsert(conn, kind, key, json.loads(text), compat, file_version(compat))
            except BaseException:
                if replaced and previous is None:
                    compat.unlink()
                elif replaced:
                    write_text_atomic(compat, previous, **file_options)
                raise

    def save_market(
        self, incoming: dict, received_at: str, *, full: bool, compat_path: Path | None = None,
    ) -> dict | None:
        """전체 수집의 재무 정보에 종목과 지수별로 나중에 받은 시세를 합친다."""
        def merge(current: dict | None, conn: sqlite3.Connection | None) -> dict | None:
            if not current and not full:
                return None
            current = current or {}
            # 전체 수집의 봉 시작 시각은 응답의 quoted_at과 다르다.
            times = {}
            if conn is not None:
                row = conn.execute("SELECT value FROM store_meta WHERE key='market_times'").fetchone()
                if row:
                    try:
                        times = json.loads(row[0])
                        for stamps in times.values():
                            for stamp in stamps.values():
                                datetime.fromisoformat(stamp)
                    except (AttributeError, TypeError, ValueError, RecursionError) as exc:
                        raise StoreMalformedError("market_times 수신 시각 손상") from exc
            result = incoming if full else current
            for section in ("tickers", "market_indices"):
                previous = current.get(section, {})
                target = result.setdefault(section, {})
                stamps = times.setdefault(section, {})
                if full:
                    times[section] = {}
                    if section == "market_indices":
                        for code in previous.keys() - target.keys():
                            prior = stamps.get(code) or previous[code].get("quoted_at")
                            if prior and received_at <= prior:
                                target[code] = previous[code]
                                times[section][code] = prior
                elif section == "market_indices":
                    for item in previous.values():
                        item.setdefault("quoted_at", current.get("generated_at"))
                for code, item in incoming.get(section, {}).items():
                    old = previous.get(code)
                    if not full and section == "tickers" and old is None:
                        continue
                    # 전체 수집의 현재가는 봉 수집 시작 시각으로, 지수는 응답의 받은 시각으로 비교한다.
                    stamp = (received_at if full and section == "tickers"
                             else item.get("quoted_at") or received_at)
                    prior = stamps.get(code) or (old or {}).get("quoted_at")
                    if old is not None and prior and stamp <= prior:
                        times[section][code] = prior
                        if full and section == "tickers":
                            for field in ("current_price", "change_pct", "quoted_at", "quote_source"):
                                if field in old:
                                    item[field] = old[field]
                        elif full:
                            target[code] = old
                        continue
                    times[section][code] = stamp
                    if not full:
                        if section == "tickers":
                            target[code].update(item, quoted_at=stamp)
                        else:
                            target[code] = {**item, "quoted_at": stamp}
            if not full:
                source = result.setdefault("source", {})
                source["collected_at"] = max(received_at, source.get("collected_at") or "")
            if conn is not None:
                conn.execute("INSERT OR REPLACE INTO store_meta VALUES ('market_times', ?)", (json.dumps(times),))
            return result

        compat = self.compat_path("market_snapshot", override=compat_path)
        try:
            return self._update("market_snapshot", merge, "current", compat, 2, False)
        except (StoreError, StoreMalformedError) as exc:
            if not self.batch or self.mode == "file":
                raise
            logger.error("SQLite 시세 저장 실패, 파일만 저장: %s", exc)
            files = Store(self.data_dir, mode="file")
            if full:
                files.write("market_snapshot", incoming, compat_path=compat)
                return incoming
            return files.save_market(incoming, received_at, full=False, compat_path=compat)

    def update(
        self,
        kind: str,
        mutator: Callable[[Any | None], Any],
        key: str = "current",
        *,
        compat_path: str | Path | None = None,
        indent: int | None = 2,
        fsync: bool = False,
    ) -> Any:
        """읽기-수정-쓰기를 DB 쓰기 트랜잭션 안에서 수행한다(실시간 부분 갱신 병합용).

        현재 문서가 없으면 mutator(None) 을 부르고, mutator 가 None 을 돌려주면
        쓰지 않고 None 을 돌려준다.
        """
        compat = self.compat_path(kind, key, compat_path)
        return self._update(kind, lambda current, conn: mutator(current), key, compat, indent, fsync)

    def _update(self, kind: str, mutator: Callable, key: str, compat: Path,
                indent: int | None, fsync: bool) -> Any:
        if self.mode == "file":
            current = self.read_optional(kind, key, compat_path=compat)
            payload = mutator(current, None)
            if payload is not None:
                self.write(kind, payload, key, compat_path=compat, indent=indent, fsync=fsync)
            return payload
        conn = self._connect()
        try:
            with transaction(conn):
                row = conn.execute(
                    "SELECT * FROM documents WHERE kind = ? AND doc_key = ?", (kind, key),
                ).fetchone()
                version = file_version(compat)
                if version is not None and (row is None or not self._row_matches_file(row, version)):
                    current = self._read_file(kind, key, compat)
                elif row is not None:
                    current = self._row_payload(row, kind, key)
                else:
                    current = None
                payload = mutator(current, conn)
                if payload is None:
                    return None
                text = dumps_json(payload, indent=indent)
                write_text_atomic(compat, text, fsync=fsync)
                self._upsert(conn, kind, key, json.loads(text), compat, file_version(compat))
                return payload
        except sqlite3.Error as exc:
            raise StoreError(f"SQLite 갱신 실패: {kind}/{key} ({exc})") from exc
        finally:
            conn.close()


def get_store(data_dir: str | Path | None = None, **kwargs: Any) -> Store:
    return Store(data_dir, **kwargs)
