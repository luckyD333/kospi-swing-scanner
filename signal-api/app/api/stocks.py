"""종목 목록과 상세 조회(공개), 최종 값 수정과 종목 뉴스(토큰 필요)."""
from __future__ import annotations

import json
import logging
import sqlite3
import sys
from collections.abc import Callable
from contextlib import closing
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi import Path as PathParam
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from ..models.muse import KST
from ..models.stocks import PanelAnalysis, StockNewsBatch, ValuesPatch
from ..public_text import forbidden
from ..services import deep_analysis, stocks
from ..services.external_auth import (
    data_dir,
    error,
    require_token,
    token_error,
    validation_error,
)
from .muse_results import _read_limited_body, _with_body

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from core.store import StoreError, StoreMalformedError, connect
from core.store.database import fetch_existing
from core.store.ticker_info import read_news, save_news
from core.store.ticker_values import (
    InvalidValuesError,
    VersionConflictError,
    patch_values,
)

logger = logging.getLogger(__name__)
_MAX_BODY_BYTES = 1024 * 1024  # nginx 의 기본 본문 상한과 같다
_NO_STORE = {"Cache-Control": "no-store"}
Code = Annotated[str, PathParam(pattern=r"^[0-9A-Za-z]{6}$")]


class _StockRoute(APIRoute):
    """본문을 파싱하기 전에 토큰과 크기를 확인하고, 오류를 ``{"error": ...}`` 형식으로 통일한다."""

    def get_route_handler(self) -> Callable:
        original = super().get_route_handler()

        async def handler(request: Request) -> Response:
            try:
                if request.method in ("POST", "PATCH"):
                    if (rejected := token_error(request, "write")) is not None:
                        return rejected
                    body = await _read_limited_body(request, _MAX_BODY_BYTES)
                    if body is None:
                        return error(413, "payload_too_large")
                    request = _with_body(request, body)
                return await original(request)
            except RequestValidationError as exc:
                return validation_error(exc)
            except UnicodeEncodeError:  # 짝이 없는 서로게이트가 든 JSON
                return error(422, "invalid_json")
            except (StoreError, StoreMalformedError, sqlite3.Error):
                logger.exception("종목 자료 조회 또는 저장 실패")
                return error(503, "storage_failed")

        return handler


router = APIRouter(route_class=_StockRoute)


def _ok(content: Any, status: int = 200) -> JSONResponse:
    return JSONResponse(status_code=status, content=content, headers=_NO_STORE)


# 파일 I/O 와 잠금 대기가 event loop 를 막지 않도록 모두 sync 함수로 둔다.
@router.get("/stocks")
def list_stocks(
    type_: Annotated[Literal["stock", "etf"] | None, Query(alias="type")] = None, codes: str | None = None,
    ai_pass: bool | None = None, min_confidence: Annotated[float | None, Query(ge=0, le=100)] = None,
    sort: Literal["confidence"] | None = None, direction: Literal["desc", "asc"] = "desc",
) -> JSONResponse:
    """최신 유니버스의 주식과 ETF. codes 는 쉼표로 구분하고, 유니버스에 없는 코드는 결과에서 빠진다.

    ai_pass=false 는 통과하지 않은 나머지 전부(탈락, 만료, 값 없음)다. 신뢰도가 없는 종목은 정렬하면 항상 뒤에 온다.
    """
    wanted = None if codes is None else {code.strip().upper() for code in codes.split(",")}
    return _ok(stocks.list_stocks(
        type_, wanted, ai_pass=ai_pass, min_confidence=min_confidence, sort=sort, descending=direction == "desc",
    ))


@router.get("/stocks/{code}")
def get_stock(code: Code, view: Literal["detail"] | None = None) -> JSONResponse:
    detail = stocks.stock_detail(code.upper(), view)
    return error(404, "stock_not_found") if detail is None else _ok(detail)


@router.patch("/stocks/{code}")
def patch_stock(code: Code, payload: ValuesPatch) -> JSONResponse:
    """조회한 버전이 그대로일 때만 보낸 요소를 고친다. null 은 비운다."""
    if forbidden(payload.reason):
        return error(422, "forbidden_public_text")
    # 존재 확인이 LLM 판정의 조기 만료를 먼저 저장한다. 그때 버전이 바뀌면 아래에서 409 가 된다.
    # 상세 조립·찬반 선별은 실행하지 않는다.
    if not stocks.stock_exists(code.upper()):
        return error(404, "stock_not_found")
    changes = payload.model_dump(exclude={"version"}, exclude_unset=True)
    try:
        with closing(connect(stocks.values_db())) as conn:
            final = patch_values(conn, code, payload.version, changes, datetime.now(KST))
    except VersionConflictError as exc:
        return _ok({"error": "version_conflict", "final": stocks.public_final(exc.current)}, 409)
    except InvalidValuesError as exc:
        return validation_error(exc)
    return _ok({"code": code.upper(), "final": stocks.public_final(final)})


@router.get("/stocks/{code}/news", dependencies=[Depends(require_token("read"))])
def get_news(code: Code, limit: Annotated[int, Query(ge=1, le=100)] = 100) -> JSONResponse:
    if not stocks.stock_exists(code.upper()):
        return error(404, "stock_not_found")
    return _ok({"code": code.upper(), "items": read_news(stocks.values_db(), code, limit)})


@router.post("/stocks/{code}/news", status_code=201)
def post_news(code: Code, payload: StockNewsBatch) -> JSONResponse:
    """한 건이라도 형식이 틀리면 아무것도 저장하지 않는다. 같은 링크는 나중에 보낸 내용으로 바꾼다."""
    if not stocks.stock_exists(code.upper()):
        return error(404, "stock_not_found")
    with closing(connect(stocks.values_db())) as conn:
        save_news(conn, code, [item.model_dump() for item in payload.items])
    return _ok({"status": "stored", "code": code.upper(), "received_count": len(payload.items)}, 201)


@router.get("/stocks/{code}/analysis")
def get_analysis(code: Code) -> JSONResponse:
    rows = fetch_existing(stocks.values_db(), "SELECT payload_json FROM ticker_analysis WHERE code=?", (code.upper(),))
    if not rows:
        return _ok(None)
    payload = json.loads(rows[0][0])
    if isinstance(payload, dict):
        # 구형 저장본에는 플래그가 없다. 재무 미반영으로 정규화한다.
        if not isinstance(payload.get("fundamentalsInjected"), bool):
            payload["fundamentalsInjected"] = False
    return _ok(payload)


@router.post("/stocks/{code}/analysis")
def post_analysis(code: Code, payload: PanelAnalysis) -> JSONResponse:
    """Muse가 확정한 24명 분석 한 건을 원자적으로 교체한다."""
    members = payload.masters + payload.experts
    if len({member.name.strip() for member in members}) != 24 or forbidden(payload.model_dump()):
        return error(422, "invalid_analysis")
    if any(item.published_at > payload.generated_at for item in payload.evidence):
        return error(422, "future_evidence")
    if payload.generated_at > datetime.now(KST):
        return error(422, "future_analysis")
    with closing(connect(stocks.values_db())) as conn:
        result = conn.execute(
            "INSERT INTO ticker_analysis(code, generated_at, payload_json) VALUES (?, ?, ?) "
            "ON CONFLICT(code) DO UPDATE SET generated_at=excluded.generated_at, payload_json=excluded.payload_json "
            "WHERE excluded.generated_at >= ticker_analysis.generated_at",
            (code.upper(), payload.generated_at.isoformat(timespec="microseconds"), payload.model_dump_json(exclude_unset=True)),
        )
        if not result.rowcount:
            return error(409, "older_analysis")
    return _ok({"status": "stored", "code": code.upper()}, 201)


@router.get("/stocks/{code}/snapshot")
def get_stock_snapshot(code: Code) -> JSONResponse:
    return _ok(deep_analysis.snapshot(code.upper(), data_dir()))


@router.get("/stocks/{code}/analysis/{section}")
def get_analysis_section(
    code: Code, section: Literal["quote", "flow", "chart", "disclosure", "news"],
) -> JSONResponse:
    if section == "disclosure":
        return _disclosure_section(code.upper())
    result = deep_analysis.collect(code.upper(), section)
    if result is None:
        return error(503, "source_unavailable")
    return JSONResponse(content=result, headers={"Cache-Control": "public, max-age=60"})


def _disclosure_section(code: str) -> JSONResponse:
    """실시간 공시를 관측·저장한 뒤 문서와 보류 상태를 함께 준다. 공유 캐시를 쓰지 않는다."""
    from .llm_judgments import (
        LlmJudgmentsMalformedError,
        load_representative,
        observation_view,
        observe_expiry_detailed,
    )

    now = datetime.now(KST)
    result = deep_analysis.collect_disclosure(code)
    try:
        main = load_representative(code)
    except LlmJudgmentsMalformedError:
        return error(503, "llm_judgments_malformed")
    if result is None:
        return JSONResponse(
            status_code=503,
            content={
                "error": "source_unavailable", "fetched_at": now.isoformat(timespec="seconds"),
                "data": None, "observation": observation_view(main, now, "unavailable"),
            },
            headers=_NO_STORE,
        )
    documents, status = result.pop("_documents"), result.pop("_status")
    latest = {"stock": {"disclosures": documents}}
    try:
        observed, status = observe_expiry_detailed(
            code, [main] if main else [], now, latest=latest, observation_status=status,
        )
    except LlmJudgmentsMalformedError:
        return error(503, "llm_judgments_malformed")
    result["observation"] = observation_view(observed[0] if observed else None, now, status)
    return JSONResponse(content=result, headers=_NO_STORE)
