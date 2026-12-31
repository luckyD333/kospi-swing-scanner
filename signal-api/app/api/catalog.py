"""홈 카탈로그 필터·정렬 API (이슈 5).

출처·자산군·AI 통과·점수·차단·만료·목표 도달 필터와 기존 6종 정렬을
서버에서 수행한다. 파라미터가 없으면 기존 홈 기본 목록·순서와 같다.
"""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from ..services import web_data
from ..services.catalog import SORT_KEYS, SOURCE_KEYS, build_catalog, filter_catalog

router = APIRouter()
_NO_CACHE = {"Cache-Control": "no-cache"}


@router.get("/catalog")
def get_catalog(
    source: str | None = None, asset: str | None = None, ai_pass: bool | None = None,
    min_score: float | None = None, blocked: bool | None = None,
    expired: bool | None = None, target_reached: bool | None = None,
    sort: str = "composite", limit: int | None = None, offset: int = 0,
) -> JSONResponse:
    if source is not None and source not in SOURCE_KEYS and source != "ALL":
        return JSONResponse(status_code=422, content={"error": "invalid_source"}, headers=_NO_CACHE)
    if sort not in SORT_KEYS:
        return JSONResponse(status_code=422, content={"error": "invalid_sort"}, headers=_NO_CACHE)
    signals = web_data.signals_body()
    muse = web_data.muse_body()
    screen = web_data.screen_body()
    unavailable = signals is None or bool(signals.get("scan_freshness_warning"))
    # LLM 요약은 병합 대상 종목만 읽는다(먼저 요약 없이 병합해 코드 목록을 얻는다).
    draft = build_catalog(signals, muse, screen, signals_unavailable=unavailable)
    codes = [item["ticker"] for item in draft["items"] + draft["hidden_items"]]
    catalog = build_catalog(
        signals, muse, screen, web_data.llm_summaries(codes),
        signals_unavailable=unavailable,
    )
    result = filter_catalog(
        catalog, source=None if source == "ALL" else source, asset=asset, ai_pass=ai_pass,
        min_score=min_score, blocked=blocked, expired=expired,
        target_reached=target_reached, sort=sort,
    )
    items = result.pop("items")
    page = items[offset:offset + limit] if limit is not None else items[offset:]
    return JSONResponse(
        content={
            "generated_at": catalog["generated_at"],
            "signals_unavailable": unavailable,
            **result,
            "items": page,
        },
        headers=_NO_CACHE,
    )
