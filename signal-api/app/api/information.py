"""공개 추가 정보 조회 (web): 종목 상세·시황 표시용 최신본.

출처(서비스 이름)와 기준 시각을 함께 준다. 만료된 정보와 비활성 서비스의
정보는 내보내지 않는다. 표시 전용이며 판정·정산에 반영하지 않는다.
"""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from ..services.external_auth import external_store
from ..services.external_information import public_items

router = APIRouter()
_NO_CACHE = {"Cache-Control": "no-cache"}


@router.get("/information")
def get_information(ticker: str | None = None, kind: str | None = None) -> JSONResponse:
    items = external_store().list_information(ticker=ticker, kind=kind, latest_only=True)
    if ticker is None:
        # 종목 지정이 없으면 시장 전체 시황만 준다(시황 화면용).
        items = [item for item in items if not item.get("ticker")]
    public = public_items(items)
    return JSONResponse(content={"items": public, "total": len(public)}, headers=_NO_CACHE)
