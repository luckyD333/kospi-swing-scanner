from __future__ import annotations

import hashlib
import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Header
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict

from ..public_prices import public_screen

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


# 배치 파일이 교체되면 즉시 새 응답을 만든다. 요청별 헤더는 캐시하지 않는다.
@lru_cache(maxsize=1)
def _snapshot(path: Path, version: tuple[int, ...]) -> tuple[bytes, str]:
    body = json.loads(path.read_text(encoding="utf-8"))
    _ScreenFile.model_validate(body)
    # ETag 도 공개본으로 계산해야 가격이 든 예전 응답이 304 로 계속 쓰이지 않는다
    payload = JSONResponse(content={**public_screen(body), "status": "ok"}).body
    return payload, f'W/"{hashlib.sha256(payload).hexdigest()}"'


# 1MB 안팎의 파일을 읽는 동안 event loop 를 막지 않도록 sync 함수로 둔다.
@router.get("/judge-screen")
def get_judge_screen(if_none_match: str | None = Header(None)) -> Response:
    """판정단 스크리너 결과. 배치가 아직 돌지 않았으면 status=empty 를 반환한다."""
    path = Path(os.getenv("SIGNAL_API_DATA_DIR", "data")) / "judge_screen.json"
    try:
        stat = path.stat()
        payload, tag = _snapshot(path, (stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns))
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
