from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict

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


# 1MB 안팎의 파일을 읽는 동안 event loop 를 막지 않도록 sync 함수로 둔다.
@router.get("/judge-screen")
def get_judge_screen() -> JSONResponse:
    """판정단 스크리너 결과. 배치가 아직 돌지 않았으면 status=empty 를 반환한다."""
    path = Path(os.getenv("SIGNAL_API_DATA_DIR", "data")) / "judge_screen.json"
    try:
        body = json.loads(path.read_text(encoding="utf-8"))
        _ScreenFile.model_validate(body)
        # NaN 과 1e400(파싱하면 inf)은 응답 직렬화에서 ValueError 가 나므로 응답도 try 안에서 만든다
        return JSONResponse(content={**body, "status": "ok"}, headers=_NO_CACHE)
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
