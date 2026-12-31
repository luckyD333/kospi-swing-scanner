"""외부 서비스 인증: 관리자 토큰과 서비스별 Bearer 토큰.

- 관리자: ``SIGNAL_API_ADMIN_TOKEN`` (없으면 기존 ``MUSE_INGEST_TOKEN``)을
  ``X-Admin-Token`` 또는 ``Authorization: Bearer`` 로 받는다. 서비스 등록·
  토큰 교체·폐기·권한 변경은 관리자만 한다.
- 서비스: 등록 때 1회 발급한 Bearer 토큰. 해시만 저장하므로 원문은 다시
  조회할 수 없고, 교체하면 이전 토큰은 즉시 무효다.
- 기존 전용 API와 봉·종목 API: 공용 토큰(``MUSE_INGEST_TOKEN``)과 서비스 토큰을
  모두 받는다. 헤더는 ``X-Muse-Token`` 과 ``Authorization: Bearer`` 둘 다 된다.
"""
from __future__ import annotations

import hmac
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from core.store.external import ExternalStore

_NO_STORE = {"Cache-Control": "no-store"}


def data_dir() -> Path:
    return Path(os.getenv("SIGNAL_API_DATA_DIR", "data"))


def external_store() -> ExternalStore:
    return ExternalStore(data_dir())


def error(status: int, code: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": code}, headers=_NO_STORE)


def _admin_token() -> str:
    return os.getenv("SIGNAL_API_ADMIN_TOKEN") or os.getenv("MUSE_INGEST_TOKEN") or ""


def _bearer(request: Request) -> str:
    header = request.headers.get("Authorization", "")
    return header[7:].strip() if header.lower().startswith("bearer ") else ""


def admin_error(request: Request) -> JSONResponse | None:
    token = _admin_token()
    if not token:
        return error(503, "admin_not_configured")
    supplied = request.headers.get("X-Admin-Token", "") or _bearer(request)
    # 비ASCII 헤더는 latin-1 로 복원해 bytes 로 비교한다(기존 _auth_error 와 동일).
    if not hmac.compare_digest(supplied.encode("latin-1"), token.encode("utf-8")):
        return error(401, "unauthorized")
    return None


def is_admin(request: Request) -> bool:
    return admin_error(request) is None


def service_auth(
    request: Request, *, scope: str | None = None,
) -> tuple[dict[str, Any] | None, JSONResponse | None]:
    """Bearer 토큰으로 서비스를 인증한다. (서비스, 오류) 중 하나만 채워진다."""
    token = _bearer(request)
    if not token:
        return None, error(401, "unauthorized")
    service = external_store().service_by_token(token)
    if service is None:
        return None, error(401, "unauthorized")
    if scope and scope not in service["scopes"]:
        return None, error(403, "scope_forbidden")
    return service, None


def shared_token() -> str:
    return os.getenv("MUSE_INGEST_TOKEN", "").strip()


def token_error(request: Request, scope: str) -> JSONResponse | None:
    """공용 토큰이나 scope 가 있는 서비스 토큰이면 None, 아니면 401·403 응답."""
    supplied = request.headers.get("X-Muse-Token", "") or _bearer(request)
    shared = shared_token()
    # 비ASCII str 은 compare_digest 가 TypeError 를 내므로 bytes 로 비교한다.
    # Starlette 은 헤더를 latin-1 로 디코딩하므로 같은 방식으로 원래 bytes 를 복원한다.
    if shared and hmac.compare_digest(supplied.encode("latin-1"), shared.encode("utf-8")):
        return None
    service = external_store().service_by_token(supplied)
    if service is None:
        return error(401, "unauthorized")
    if scope not in service["scopes"]:
        return error(403, "scope_forbidden")
    return None


class TokenRejected(Exception):
    """require_token 이 거부한 요청. main 의 예외 처리기가 response 를 그대로 돌려준다."""

    def __init__(self, response: JSONResponse):
        self.response = response


def require_token(scope: str) -> Callable[[Request], None]:
    """``Depends(require_token("read"))`` 로 쓰는 의존성. scope 는 read 또는 write."""

    def check(request: Request) -> None:
        rejected = token_error(request, scope)
        if rejected is not None:
            raise TokenRejected(rejected)

    return check


async def read_json_body(
    request: Request, limit: int = 256 * 1024,
) -> tuple[Any, JSONResponse | None]:
    """인증 뒤에 호출한다. 크기 상한을 넘으면 읽기를 멈추고 413 을 돌려준다."""
    import json

    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            return None, error(413, "payload_too_large")
    try:
        return json.loads(bytes(body) or b"null"), None
    except (ValueError, RecursionError):
        return None, error(422, "invalid_json")


def validation_error(exc: Exception) -> JSONResponse:
    """입력값을 되돌려주지 않는 422 (NaN 등 직렬화 실패 방지, 기존 방식과 동일)."""
    errors = getattr(exc, "errors", None)
    detail = (
        [{k: v for k, v in err.items() if k not in ("input", "ctx", "url")} for err in errors()]
        if callable(errors) else [{"msg": str(exc)}]
    )
    return JSONResponse(status_code=422, content={"error": "validation_error", "detail": detail},
                        headers=_NO_STORE)
