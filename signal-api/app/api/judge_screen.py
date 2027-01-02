from __future__ import annotations

import hashlib
import logging
import os
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Header
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict

from ..services import web_data
from ..services.judge_screen import PRESETS, SORT_KEYS, filter_stocks, list_row

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from core.store import Store, StoreNotFoundError

logger = logging.getLogger(__name__)
router = APIRouter()

_NO_CACHE = {"Cache-Control": "no-cache"}


class _ScreenFile(BaseModel):
    """화면이 기대는 최상위 구조만 확인한다. 종목 내부는 배치(scripts/build_judge.py)가 책임진다."""

    model_config = ConfigDict(strict=True, extra="allow")

    generated_at: str
    universe: dict[str, Any]
    algorithms: list[dict[str, Any]]
    stocks: list[dict[str, Any]]
    failed: list[dict[str, Any]]


# 배치가 교체하면 즉시 새 응답을 만든다. 캐시 키는 store 버전(파일·DB 변경 감지)이다.
@lru_cache(maxsize=1)
def _snapshot(data_dir: Path, version: tuple[int, ...], signals_version: tuple[int, ...] | None) -> tuple[bytes, str]:
    body = Store(data_dir, api=True).read("judge_screen")
    _ScreenFile.model_validate(body)
    # ETag 도 공개본으로 계산해야 가격이 든 예전 응답이 304 로 계속 쓰이지 않는다
    payload = JSONResponse(content=web_data.screen_with_scan(body)).body
    return payload, f'W/"{hashlib.sha256(payload).hexdigest()}"'


# 1MB 안팎의 파일을 읽는 동안 event loop 를 막지 않도록 sync 함수로 둔다.
@router.get("/judge-screen")
def get_judge_screen(
    if_none_match: str | None = Header(None),
    a: str | None = None, mode: str = "and", preset: str | None = None,
    min_score: float | None = None, sort: str | None = None,
    direction: str = "desc", ai_pass: bool | None = None,
    limit: int | None = None, offset: int = 0, view: str = "full",
    qualified: bool = False,
) -> Response:
    """판정단 스크리너 결과. 배치가 아직 돌지 않았으면 status=empty 를 반환한다.

    필터·정렬 파라미터가 없으면 기존 응답 계약(전체 목록, 파일 순서)을
    그대로 유지한다. 파라미터가 있으면 조건식 AND/OR·프리셋·최소 점수·
    AI 통과 필터와 정렬을 서버에서 적용하고 조건별 ETag 를 준다.
    qualified=true 이면 유효한 검색 조건이 없을 때만 기본 목록으로 제한한다.
    view=list 는 목록 행에 필요한 항목과 LLM 요약만 준다.
    """
    filtered_request = any(
        value is not None for value in (a, preset, min_score, sort, ai_pass, limit)
    ) or mode != "and" or direction != "desc" or offset != 0 or view != "full" or qualified
    if mode not in ("and", "or") or direction not in ("desc", "asc") \
            or (preset is not None and preset not in PRESETS) \
            or (sort is not None and sort not in SORT_KEYS) or view not in ("full", "list"):
        return JSONResponse(
            status_code=422, content={"error": "invalid_filter"}, headers=_NO_CACHE,
        )
    data_dir = Path(os.getenv("SIGNAL_API_DATA_DIR", "data"))
    try:
        store = Store(data_dir, api=True)
        version = store.version("judge_screen")
        if version is None:
            raise StoreNotFoundError("judge_screen 없음")
        payload, tag = _snapshot(data_dir, version, store.version("signals"))
        if filtered_request:
            import json

            body = json.loads(payload)
            valid_ids = {row["id"] for row in body["algorithms"]}
            ids = [i for i in dict.fromkeys((a or "").split(",")) if i in valid_ids]
            has_filter = bool(ids) or preset is not None or min_score is not None or ai_pass is not None
            apply_qualified = qualified and not has_filter
            llm = {}
            if ai_pass is not None or sort == "ai" or view == "list":
                try:
                    llm = web_data.llm_summaries([s["code"] for s in body["stocks"]])
                # 요약 계산이 어떤 오류로 실패해도 목록은 보여 준다.
                except Exception:
                    if view != "list":
                        raise
                    logger.exception("스크리너 목록의 LLM 요약 조회 실패")
            result = filter_stocks(
                body["stocks"], ids=ids, mode=mode, preset=preset,
                min_score=min_score, ai_pass=ai_pass, llm=llm,
                sort=sort or "score", descending=direction == "desc",
                qualified=apply_qualified,
            )
            stocks = result.pop("stocks")
            page = stocks[offset:offset + limit] if limit is not None else stocks[offset:]
            if view == "list":
                page = [list_row(stock, llm) for stock in page]
                result["llm_available"] = bool(llm) or not body["stocks"]
            payload = JSONResponse(content={**body, **result, "stocks": page}).body
            tag = f'W/"{hashlib.sha256(payload).hexdigest()}"'
        headers = {**_NO_CACHE, "ETag": tag}
        if if_none_match == tag:
            return Response(status_code=304, headers=headers)
        return Response(payload, media_type="application/json", headers=headers)
    except FileNotFoundError:
        return JSONResponse(
            content={
                "status": "empty", "generated_at": None, "universe": None,
                "algorithms": [], "stocks": [], "failed": [],
            },
            headers=_NO_CACHE,
        )
    # ValueError 는 JSONDecodeError, UnicodeDecodeError, pydantic ValidationError, 직렬화 오류를 포함한다.
    except (OSError, ValueError, RecursionError):
        return JSONResponse(
            status_code=503, content={"error": "judge_screen_malformed"}, headers=_NO_CACHE,
        )
