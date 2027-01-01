"""외부 서비스 등록·조회·토큰 교체·폐기 API (이슈 3).

등록·목록·수정·토큰 관리는 관리자, 자기 정보 조회는 공용 토큰이나 서비스 토큰으로 한다.
토큰 원문은 발급 응답에서 1회만 보여 주고 저장하지 않는다(해시만 저장).
"""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from ..models.external import ServiceCreate, ServicePatch
from ..services.external_auth import (
    admin_error,
    error,
    external_store,
    is_admin,
    read_json_body,
    service_auth,
    validation_error,
)

router = APIRouter()
_NO_STORE = {"Cache-Control": "no-store"}


@router.post("/external/services", status_code=201)
async def create_service(request: Request) -> JSONResponse:
    if (err := admin_error(request)) is not None:
        return err
    raw, err = await read_json_body(request)
    if err is not None:
        return err
    try:
        payload = ServiceCreate.model_validate(raw)
    except ValidationError as exc:
        return validation_error(exc)
    from core.store.external import DuplicateServiceError

    try:
        service, token = external_store().create_service(
            name=payload.name, description=payload.description,
            scopes=list(payload.scopes), allowed_kinds=list(payload.allowed_kinds),
            active=payload.active,
        )
    except DuplicateServiceError:
        return error(409, "service_name_exists")
    return JSONResponse(status_code=201, content={**service, "token": token}, headers=_NO_STORE)


@router.get("/external/services")
def list_services(request: Request) -> JSONResponse:
    if (err := admin_error(request)) is not None:
        return err
    return JSONResponse(content={"services": external_store().list_services()}, headers=_NO_STORE)


@router.get("/external/services/{service_id}")
def get_service(service_id: str, request: Request) -> JSONResponse:
    if service_id == "me":  # 자기 정보 조회. 공용 토큰은 관리자 토큰을 겸할 수 있어 먼저 확인한다
        service, err = service_auth(request)
        return err if err is not None else JSONResponse(content=service, headers=_NO_STORE)
    if not is_admin(request):
        service, err = service_auth(request)
        if err is not None:
            return err
        if service["service_id"] != service_id:  # type: ignore[index]
            return error(403, "forbidden")
    found = external_store().get_service(service_id)
    if found is None:
        return error(404, "service_not_found")
    return JSONResponse(content=found, headers=_NO_STORE)


@router.patch("/external/services/{service_id}")
async def patch_service(service_id: str, request: Request) -> JSONResponse:
    if (err := admin_error(request)) is not None:
        return err
    raw, err = await read_json_body(request)
    if err is not None:
        return err
    try:
        payload = ServicePatch.model_validate(raw)
    except ValidationError as exc:
        return validation_error(exc)
    from core.store.external import DuplicateServiceError

    try:
        found = external_store().update_service(
            service_id, payload.model_dump(exclude_unset=True),
        )
    except DuplicateServiceError:
        return error(409, "service_name_exists")
    if found is None:
        return error(404, "service_not_found")
    return JSONResponse(content=found, headers=_NO_STORE)


@router.post("/external/services/{service_id}/token")
def rotate_token(service_id: str, request: Request) -> JSONResponse:
    """토큰 교체: 새 토큰을 1회 발급하고 이전 토큰은 즉시 무효화한다."""
    if (err := admin_error(request)) is not None:
        return err
    token = external_store().rotate_token(service_id)
    if token is None:
        return error(404, "service_not_found")
    return JSONResponse(
        content={"service_id": service_id, "token": token}, headers=_NO_STORE,
    )


@router.delete("/external/services/{service_id}/token")
def revoke_token(service_id: str, request: Request) -> JSONResponse:
    """토큰 폐기: 이후 이 서비스의 Bearer 인증은 거부된다(재발급은 교체로)."""
    if (err := admin_error(request)) is not None:
        return err
    if not external_store().revoke_token(service_id):
        return error(404, "service_not_found")
    return JSONResponse(
        content={"service_id": service_id, "token_revoked": True}, headers=_NO_STORE,
    )
