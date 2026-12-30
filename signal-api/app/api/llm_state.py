"""LLM 판정에 넣을 원시 상태 조회. 배치가 저장한 파일만 읽고 외부를 호출하지 않는다."""
from __future__ import annotations

import os
import re
import sys
from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..models.muse import KST
from .muse_results import _auth_error

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from core.llm_state import TIMEFRAMES, build_state

router = APIRouter()
_NO_STORE = {"Cache-Control": "no-store"}


# 파일 I/O 가 event loop 를 막지 않도록 sync 함수로 둔다.
@router.get("/llm-state/{ticker}")
def get_llm_state(ticker: str, request: Request, timeframe: str = "1D") -> JSONResponse:
    error = _auth_error(request)
    if error is not None:
        return error
    if not re.fullmatch(r"[0-9A-Za-z]{6}", ticker):
        return JSONResponse(status_code=422, content={"error": "invalid_ticker"}, headers=_NO_STORE)
    if timeframe not in TIMEFRAMES:
        return JSONResponse(status_code=422, content={"error": "invalid_timeframe"}, headers=_NO_STORE)
    data_dir = Path(os.getenv("SIGNAL_API_DATA_DIR", "data"))
    # 운영과 로컬 모두 data 와 .cache 가 같은 디렉터리에 있다.
    cache_root = Path(os.getenv("SIGNAL_API_CACHE_ROOT") or data_dir.parent / ".cache")
    state = build_state(
        ticker, datetime.now(KST), timeframe=timeframe, data_dir=data_dir, cache_root=cache_root,
    )
    return JSONResponse(content=state, headers=_NO_STORE)
