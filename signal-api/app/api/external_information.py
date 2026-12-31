"""종목별 추가 정보 수신·자기 조회 API (이슈 4).

공통 envelope(schema_version, external_id, ticker, kind, as_of, expires_at,
payload)로 단건·일괄 수신한다. 서비스별 external_id 중복은 저장하지 않고,
내용이 바뀐 재전송은 버전 이력으로 남긴다. 임의 필드와 공개 금지 정보
(보유·평단·잔고·수량·투표 수)는 거부한다. 수신 정보는 표시 전용이며
판정·정산에 반영하지 않는다.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from ..models.external import InformationEnvelope
from ..services.external_auth import (
    error,
    external_store,
    read_json_body,
    service_auth,
    validation_error,
)
from ..services.external_information import forbidden_information

router = APIRouter()
_NO_STORE = {"Cache-Control": "no-store"}
_MAX_BATCH = 100


def _validate(service: dict[str, Any], raw: Any) -> tuple[dict[str, Any] | None, JSONResponse | None]:
    if forbidden_information(raw):
        return None, error(422, "forbidden_public_text")
    try:
        envelope = InformationEnvelope.model_validate(raw)
    except ValidationError as exc:
        return None, validation_error(exc)
    if envelope.kind not in service["allowed_kinds"]:
        return None, error(403, "kind_forbidden")
    return envelope.model_dump(exclude_none=True), None


@router.post("/external/information", status_code=201)
async def post_information(request: Request) -> JSONResponse:
    service, err = service_auth(request, scope="write")
    if err is not None:
        return err
    raw, err = await read_json_body(request)
    if err is not None:
        return err
    envelope, err = _validate(service, raw)  # type: ignore[arg-type]
    if err is not None:
        return err
    result = external_store().put_information(service["service_id"], envelope)  # type: ignore[index,arg-type]
    return JSONResponse(status_code=201, content=result, headers=_NO_STORE)


@router.post("/external/information/batch", status_code=201)
async def post_information_batch(request: Request) -> JSONResponse:
    service, err = service_auth(request, scope="write")
    if err is not None:
        return err
    raw, err = await read_json_body(request, limit=1024 * 1024)
    if err is not None:
        return err
    items = raw.get("items") if isinstance(raw, dict) else raw
    if not isinstance(items, list) or not items or len(items) > _MAX_BATCH:
        return error(422, "invalid_batch")
    # 전부 검증한 뒤에 저장한다(부분 저장으로 어긋난 상태 방지).
    envelopes = []
    for index, item in enumerate(items):
        envelope, err = _validate(service, item)  # type: ignore[arg-type]
        if err is not None:
            import json

            detail = json.loads(err.body) if isinstance(err.body, bytes) else {}
            return JSONResponse(
                status_code=err.status_code,
                content={"error": "batch_item_invalid", "index": index, "detail": detail},
                headers=_NO_STORE,
            )
        envelopes.append(envelope)
    store = external_store()
    results = [store.put_information(service["service_id"], env) for env in envelopes]  # type: ignore[index]
    return JSONResponse(
        status_code=201,
        content={
            "results": results,
            "stored": sum(r["status"] == "stored" for r in results),
            "updated": sum(r["status"] == "updated" for r in results),
            "duplicates": sum(r["status"] == "duplicate" for r in results),
        },
        headers=_NO_STORE,
    )


@router.get("/external/information")
def get_information(
    request: Request, ticker: str | None = None, kind: str | None = None,
    history: bool = False, limit: int = 200,
) -> JSONResponse:
    """자기 서비스의 최신본(기본) 또는 전체 이력(history=true)만 조회한다."""
    service, err = service_auth(request, scope="read")
    if err is not None:
        return err
    items = external_store().list_information(
        service_id=service["service_id"], ticker=ticker, kind=kind,  # type: ignore[index]
        latest_only=not history, limit=max(1, min(limit, 500)),
    )
    for item in items:
        item.pop("service_active", None)
    return JSONResponse(content={"items": items, "total": len(items)}, headers=_NO_STORE)
