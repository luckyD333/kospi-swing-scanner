"""외부 서비스 종목 조회 API (이슈 3): 목록·상세·시계열·추가 입력.

저장 데이터만 사용하고 보유·투표 수·수식 계획 가격은 제외한다.
"""
from __future__ import annotations

import re

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..services import external_data
from ..services.external_auth import error, service_auth

router = APIRouter()
_NO_STORE = {"Cache-Control": "no-store"}
_TICKER = re.compile(r"^[0-9A-Za-z]{6}$")


def _auth(request: Request) -> JSONResponse | None:
    _service, err = service_auth(request, scope="read")
    return err


@router.get("/external/stocks")
def list_stocks(
    request: Request, market: str | None = None, q: str | None = None,
    limit: int = 100, offset: int = 0,
) -> JSONResponse:
    if (err := _auth(request)) is not None:
        return err
    body = external_data.list_stocks(
        market=market, q=q, limit=max(1, min(limit, 500)), offset=max(0, offset),
    )
    return JSONResponse(content=body, headers=_NO_STORE)


@router.get("/external/stocks/{ticker}")
def stock_detail(ticker: str, request: Request) -> JSONResponse:
    if (err := _auth(request)) is not None:
        return err
    if not _TICKER.match(ticker):
        return error(422, "invalid_ticker")
    detail = external_data.stock_detail(ticker)
    if detail is None:
        return error(404, "stock_not_found")
    return JSONResponse(content=detail, headers=_NO_STORE)


@router.get("/external/stocks/{ticker}/candles")
def stock_candles(
    ticker: str, request: Request, timeframe: str = "1D", limit: int = 120,
    start: str | None = None, end: str | None = None,
) -> JSONResponse:
    if (err := _auth(request)) is not None:
        return err
    if not _TICKER.match(ticker):
        return error(422, "invalid_ticker")
    if timeframe not in ("1D", "1m"):
        return error(422, "invalid_timeframe")
    body = external_data.candles(
        ticker, timeframe=timeframe, limit=max(1, min(limit, 1000)), start=start, end=end,
    )
    return JSONResponse(content=body, headers=_NO_STORE)


@router.get("/external/stocks/{ticker}/inputs")
def stock_inputs(ticker: str, request: Request) -> JSONResponse:
    if (err := _auth(request)) is not None:
        return err
    if not _TICKER.match(ticker):
        return error(422, "invalid_ticker")
    return JSONResponse(content=external_data.stock_inputs(ticker), headers=_NO_STORE)
