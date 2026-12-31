"""여러 종목의 봉을 한 번에 조회하는 API."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated, Literal

import pandas as pd
from fastapi import APIRouter, Depends, Query
from fastapi.responses import JSONResponse

from ..models.muse import KST
from ..services.bars import bars_by_code
from ..services.external_auth import error, require_token

router = APIRouter()
_MAX_CODES = 50
_CODE = re.compile(r"[0-9A-Za-z]{6}")


def _parse_end(value: str) -> pd.Timestamp:
    """저장된 봉의 시각과 비교할 KST 시각. 형식이 틀리거나 표현할 수 없는 시각이면 ValueError."""
    at = datetime.fromisoformat(re.sub(r"[zZ]$", "+00:00", value))
    try:
        # 저장된 봉의 시각은 나노초 단위라 1677년~2262년만 비교할 수 있다. 벗어나면 ValueError 의 하위 예외가 난다
        return pd.Timestamp(at.astimezone(KST).replace(tzinfo=None) if at.tzinfo else at).as_unit("ns")
    except OverflowError as exc:
        raise ValueError(str(exc)) from None


@router.get("/bars", dependencies=[Depends(require_token("read"))])
def get_bars(
    codes: str,
    timeframe: Literal["1m", "10m", "1h", "1D", "1W"],
    limit: Annotated[int, Query(ge=1, le=500)] = 120,
    end: str | None = None,
) -> JSONResponse:
    """시작 시각이 end 보다 이른 최근 봉. 가장 오래된 봉의 start(일봉과 주봉은 date)를 다음 end 로 쓰면 이어진다."""
    unique = list(dict.fromkeys(codes.upper().split(",")))
    if len(unique) > _MAX_CODES or not all(_CODE.fullmatch(code) for code in unique):
        return error(422, "invalid_codes")
    try:
        before = _parse_end(end) if end is not None else None
    except ValueError:
        return error(422, "invalid_end")
    return JSONResponse(
        content={"timeframe": timeframe, "bars": bars_by_code(unique, timeframe=timeframe, limit=limit, end=before)},
        headers={"Cache-Control": "no-store"},
    )
