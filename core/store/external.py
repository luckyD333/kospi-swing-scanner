"""외부 서비스 등록·인증 토큰 해시 저장.

신규 데이터라 호환 파일은 없고 SQLite 가 기준이다. 토큰 원문은 저장하지 않고
SHA-256 해시만 둔다.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from . import paths
from .database import StoreError, connect, connect_existing, transaction

KINDS = ("trade_plan", "price", "recommendation", "news", "market_commentary")
SCOPES = ("read", "write")
# 공용 토큰으로 인증한 요청의 서비스 정보. 토큰은 환경변수에 있고 DB 에는 저장하지 않는다.
SHARED_SERVICE: dict[str, Any] = {
    "service_id": "svc_shared", "name": "공용 토큰", "scopes": list(SCOPES),
    "allowed_kinds": list(KINDS), "active": True,
}


class ExternalStoreError(StoreError):
    """외부 서비스 저장 실패."""


class DuplicateServiceError(ExternalStoreError):
    """같은 이름의 서비스가 이미 있다."""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class ExternalStore:
    """데이터 디렉터리 1개의 외부 서비스 저장소."""

    def __init__(self, data_dir: str | Path | None = None, *, db_path: str | Path | None = None):
        self.data_dir = paths.data_dir(data_dir)
        self.db_path = paths.db_path(db_path, base_dir=self.data_dir)

    def _connect(self) -> sqlite3.Connection:
        return connect(self.db_path)

    # -- 서비스 ---------------------------------------------------------
    @staticmethod
    def _service(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "service_id": row["service_id"],
            "name": row["name"],
            "description": row["description"],
            "scopes": json.loads(row["scopes_json"]),
            "allowed_kinds": json.loads(row["allowed_kinds_json"]),
            "active": bool(row["active"]),
            "has_token": row["token_hash"] is not None,
            "token_issued_at": row["token_issued_at"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def create_service(
        self, *, name: str, description: str | None, scopes: list[str],
        allowed_kinds: list[str], active: bool = True,
    ) -> tuple[dict[str, Any], str]:
        """서비스를 만들고 (서비스 정보, 최초 1회 토큰 원문)을 돌려준다."""
        service_id = "svc_" + secrets.token_hex(6)
        token = secrets.token_urlsafe(32)
        now = _now()
        conn = self._connect()
        try:
            with transaction(conn):
                conn.execute(
                    "INSERT INTO external_services (service_id, name, description, scopes_json,"
                    " allowed_kinds_json, active, token_hash, token_issued_at, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (service_id, name, description, json.dumps(scopes), json.dumps(allowed_kinds),
                     int(active), token_hash(token), now, now, now),
                )
        except sqlite3.IntegrityError as exc:
            raise DuplicateServiceError(f"이미 등록된 서비스 이름: {name}") from exc
        except sqlite3.Error as exc:
            raise ExternalStoreError(f"서비스 등록 실패: {exc}") from exc
        finally:
            conn.close()
        return self.get_service(service_id), token  # type: ignore[return-value]

    def register_service(self, name: str) -> str:
        """이름으로 등록하고 새 토큰 원문을 돌려준다. 이미 있으면 토큰을 바꾸고 다시 활성화한다."""
        token = secrets.token_urlsafe(32)
        now = _now()
        conn = self._connect()
        try:
            with transaction(conn):
                conn.execute(
                    "INSERT INTO external_services (service_id, name, scopes_json,"
                    " allowed_kinds_json, active, token_hash, token_issued_at, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?)"
                    " ON CONFLICT(name) DO UPDATE SET scopes_json = excluded.scopes_json, active = 1,"
                    " token_hash = excluded.token_hash, token_issued_at = excluded.token_issued_at,"
                    " updated_at = excluded.updated_at",
                    ("svc_" + secrets.token_hex(6), name, json.dumps(SCOPES), json.dumps(KINDS),
                     token_hash(token), now, now, now),
                )
        except sqlite3.Error as exc:
            raise ExternalStoreError(f"서비스 등록 실패: {exc}") from exc
        finally:
            conn.close()
        return token

    def list_services(self) -> list[dict[str, Any]]:
        if not self.db_path.exists():
            return []
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM external_services ORDER BY created_at, service_id",
            ).fetchall()
        finally:
            conn.close()
        return [self._service(row) for row in rows]

    def get_service(self, service_id: str) -> dict[str, Any] | None:
        if not self.db_path.exists():
            return None
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM external_services WHERE service_id = ?", (service_id,),
            ).fetchone()
        finally:
            conn.close()
        return self._service(row) if row else None

    def service_by_token(self, token: str) -> dict[str, Any] | None:
        """Bearer 토큰 원문으로 서비스를 찾는다. 비활성·폐기 토큰은 None."""
        if not token or not self.db_path.exists():
            return None
        # 인증은 요청마다 하므로 스키마를 쓰지 않는 연결로 읽는다. 배치가 쓰는 중에도 기다리지 않는다.
        conn = connect_existing(self.db_path)
        try:
            row = conn.execute(
                "SELECT * FROM external_services WHERE token_hash = ? AND active = 1",
                (token_hash(token),),
            ).fetchone()
        except sqlite3.OperationalError as exc:
            if "no such table" in str(exc):  # 등록한 서비스가 아직 없는 DB
                return None
            raise
        finally:
            conn.close()
        return self._service(row) if row else None

    def update_service(self, service_id: str, changes: dict[str, Any]) -> dict[str, Any] | None:
        allowed = {"name", "description", "scopes", "allowed_kinds", "active"}
        changes = {k: v for k, v in changes.items() if k in allowed}
        if self.get_service(service_id) is None:
            return None
        if not changes:
            return self.get_service(service_id)
        columns = {
            "name": "name", "description": "description", "scopes": "scopes_json",
            "allowed_kinds": "allowed_kinds_json", "active": "active",
        }
        sets, values = [], []
        for key, value in changes.items():
            sets.append(f"{columns[key]} = ?")
            values.append(json.dumps(value) if key in ("scopes", "allowed_kinds")
                          else int(value) if key == "active" else value)
        sets.append("updated_at = ?")
        values.extend([_now(), service_id])
        conn = self._connect()
        try:
            with transaction(conn):
                conn.execute(
                    f"UPDATE external_services SET {', '.join(sets)} WHERE service_id = ?", values,
                )
        except sqlite3.IntegrityError as exc:
            raise DuplicateServiceError("이미 등록된 서비스 이름") from exc
        except sqlite3.Error as exc:
            raise ExternalStoreError(f"서비스 수정 실패: {exc}") from exc
        finally:
            conn.close()
        return self.get_service(service_id)

    def rotate_token(self, service_id: str) -> str | None:
        """새 토큰을 발급하고 이전 토큰을 즉시 무효화한다. 원문은 1회만 돌려준다."""
        if self.get_service(service_id) is None:
            return None
        token = secrets.token_urlsafe(32)
        now = _now()
        conn = self._connect()
        try:
            with transaction(conn):
                conn.execute(
                    "UPDATE external_services SET token_hash = ?, token_issued_at = ?,"
                    " updated_at = ? WHERE service_id = ?",
                    (token_hash(token), now, now, service_id),
                )
        finally:
            conn.close()
        return token

    def revoke_token(self, service_id: str) -> bool:
        if self.get_service(service_id) is None:
            return False
        conn = self._connect()
        try:
            with transaction(conn):
                conn.execute(
                    "UPDATE external_services SET token_hash = NULL, token_issued_at = NULL,"
                    " updated_at = ? WHERE service_id = ?",
                    (_now(), service_id),
                )
        finally:
            conn.close()
        return True
