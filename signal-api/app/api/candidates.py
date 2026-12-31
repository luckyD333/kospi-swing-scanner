"""후보 단계·AI 통과 필터와 신뢰도 정렬 API (이슈 5)."""
from __future__ import annotations

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from ..services import web_data
from ..services.candidates import (
    STAGE_ALIASES,
    build_candidates,
    filter_candidates,
    signal_tickers,
)

router = APIRouter()
_NO_CACHE = {"Cache-Control": "no-cache"}


@router.get("/candidates")
def get_candidates(
    stage: str | None = None, ai_pass: bool | None = None, sort: str = "score",
) -> JSONResponse:
    if stage is not None and stage not in STAGE_ALIASES:
        return JSONResponse(status_code=422, content={"error": "invalid_stage"}, headers=_NO_CACHE)
    if sort not in ("score", "confidence", "ai"):
        return JSONResponse(status_code=422, content={"error": "invalid_sort"}, headers=_NO_CACHE)
    tickers = signal_tickers(web_data.signals_body())
    built = None
    if tickers is not None:
        confirmed, reached = tickers
        built = build_candidates(web_data.screen_body(), confirmed, reached)
    if built is None:
        return JSONResponse(
            content={"status": "empty", "generated_at": None, "total": 0, "filtered": 0,
                     "counts": None, "stages": {}},
            headers=_NO_CACHE,
        )
    codes = [
        candidate["stock"]["code"]
        for items in built["stages"].values() for candidate in items
    ]
    result = filter_candidates(
        built, stage=stage, ai_pass=ai_pass, sort=sort,
        llm=web_data.llm_summaries(codes),
    )
    return JSONResponse(
        content={
            "status": "ok",
            "generated_at": built["generated_at"],
            "base_dates": built["base_dates"],
            "counts": built["counts"],
            **result,
        },
        headers=_NO_CACHE,
    )
