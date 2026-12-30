"""LLM 필터·가격 판정 수신과 종목별 공개 조회. 판정은 기록과 표시에만 쓰고 주문에는 쓰지 않는다."""
from __future__ import annotations

import json
import sys
from dataclasses import asdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter
from fastapi import Path as PathParam
from fastapi.responses import JSONResponse

from ..models.llm_judgment import (
    LegacyFilterResponse,
    LegacyPriceResponse,
    LlmJudgmentPayload,
    LlmJudgmentsFile,
    StoredLlmJudgment,
    StoredResult,
)
from ..models.muse import KST
from ..public_text import forbidden
from .muse_results import (
    _NO_CACHE,
    _exclusive_write,
    _MuseRoute,
    _results_path,
    _write_atomic,
)
from .plan_judgments import _error

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from core.llm_judgment import validate_judgment
from core.llm_state import ensure_raw_state

router = APIRouter(route_class=_MuseRoute)
Ticker = Annotated[str, PathParam(pattern=r"^[0-9A-Za-z]{6}$")]


class LlmJudgmentsMalformedError(Exception):
    """판정 파일을 읽을 수 없거나 구조가 예상과 다르다."""


def _file(code: str) -> Path:
    return _results_path().with_name("llm_judgments") / f"{code}.json"


def _load(code: str) -> list[StoredLlmJudgment]:
    """종목이 받은 판정 전체(수신순). 파일이 없으면 빈 리스트."""
    try:
        stored = LlmJudgmentsFile.model_validate(json.loads(_file(code).read_text(encoding="utf-8")))
    except FileNotFoundError:
        return []
    except (OSError, ValueError, RecursionError) as exc:
        raise LlmJudgmentsMalformedError from exc
    if stored.code != code:
        raise LlmJudgmentsMalformedError
    return stored.history


def _validate(payload: LlmJudgmentPayload) -> StoredResult:
    raw = payload.model_dump(include={"filter", "price"})
    result = asdict(validate_judgment(raw["filter"], raw["price"], payload.style))
    return StoredResult.model_validate({**result, "reasons": list(result["reasons"])})


def _receive(payload: LlmJudgmentPayload) -> StoredResult:
    """무엇을 보고 판정했는지 알 수 없으면 두 응답이 모두 맞아도 탈락이다."""
    result = _validate(payload)
    if payload.state is None and result.passed:
        return result.model_copy(update={"passed": False, "reasons": ["state_missing"]})
    return result


def _state_error(state: dict[str, Any], code: str) -> str | None:
    """허용한 원시 필드만 있고 JSON 으로 저장할 수 있으며 같은 종목의 상태인지.

    보유 정보와 파생 판단은 이력에도 남기지 않는다.
    """
    try:
        ensure_raw_state(state)
        json.dumps(state, allow_nan=False)
    except (ValueError, RecursionError):
        return "invalid_state"
    if not state:
        return "invalid_state"
    stock = state.get("stock")
    state_code = stock.get("code") if isinstance(stock, dict) else None
    if not isinstance(state_code, str) or state_code.upper() != code.upper():
        return "state_code_mismatch"
    return None


def _lacks_reason(payload: LlmJudgmentPayload) -> bool:
    """이전 형식에는 근거 필드가 없으므로 최상위 reason 이 있어야 한다. 승인 계약의 근거는 core 가 검사한다."""
    legacy = isinstance(payload.filter, LegacyFilterResponse) or isinstance(payload.price, LegacyPriceResponse)
    return legacy and payload.reason is None


def _outcome(result: StoredResult) -> dict[str, Any]:
    """탈락한 판정의 가격은 기록용이므로 응답에 넣지 않는다."""
    prices = result.prices.model_dump() if result.passed and result.prices else None
    return {"passed": result.passed, "reject_reasons": result.reasons, "prices": prices}


def _public(row: StoredLlmJudgment) -> dict[str, Any]:
    """공개 필드. 원문과 입력 상태는 넣지 않는다.

    표시 값을 저장하지 않던 이전 이력은 원문에서 복원한다. 통과 여부와 사유, 가격은 수신 시점의 결과를 유지한다.
    """
    judgment, result = row.judgment, row.result
    if result.win_prob is None or result.action is None:
        restored = _validate(judgment)
        result = result.model_copy(update={
            key: getattr(restored, key)
            for key in ("win_prob", "action", "excludeCode", "reason") if getattr(result, key) is None
        })
    return {
        "source": judgment.source,
        "strategy": judgment.strategy,
        "timeframe": judgment.timeframe,
        "style": judgment.style,
        **_outcome(result),
        "win_prob": result.win_prob,
        "action": result.action,
        "excludeCode": result.excludeCode,
        "reason": judgment.reason or result.reason,
        "state_summary": judgment.state_summary,
        "judged_at": judgment.judged_at,
    }


# 파일 I/O 와 잠금 대기가 event loop 를 막지 않도록 sync 함수로 둔다.
@router.post("/llm-judgments", status_code=201)
def post_llm_judgment(payload: LlmJudgmentPayload) -> JSONResponse:
    """판정 1건을 검증해 이력에 추가한다. 탈락도 저장하고 사유를 돌려준다."""
    # 상태에는 뉴스 원문이 있어 공개 문장 검사를 하지 않는다. 대신 허용한 필드만 받고 공개하지 않는다.
    if forbidden(payload.model_dump(exclude={"state"})):
        return _error(422, "forbidden_public_text")
    if payload.state is not None and (error := _state_error(payload.state, payload.code)):
        return _error(422, error)
    if payload.state_summary is None:
        return _error(422, "state_summary_required")
    if _lacks_reason(payload):
        return _error(422, "reason_required")
    if datetime.fromisoformat(payload.judged_at) > datetime.now(KST) + timedelta(minutes=5):
        return _error(422, "judged_at_in_future")

    payload = payload.model_copy(update={"code": payload.code.upper()})
    path = _file(payload.code)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _exclusive_write(path.parent, "llm_judgments"):
        try:
            history = _load(payload.code)
        except LlmJudgmentsMalformedError:
            return _error(503, "llm_judgments_malformed")
        row = next((row for row in history if row.judgment.id == payload.id), None)
        duplicate = row is not None
        if row is None:
            row = StoredLlmJudgment(
                judgment=payload, result=_receive(payload), received_at=datetime.now(KST).isoformat(),
            )
            history.append(row)
            _write_atomic(path, LlmJudgmentsFile(code=payload.code, history=history).model_dump())
        elif row.judgment.model_dump() != payload.model_dump():
            return _error(409, "judgment_conflict")
    return JSONResponse(status_code=201, content={
        "status": "stored", "id": payload.id, "code": payload.code, "duplicate": duplicate,
        "received_at": row.received_at, "history_count": len(history), **_outcome(row.result),
    })


@router.get("/llm-judgments/{ticker}")
def get_llm_judgments(ticker: Ticker) -> JSONResponse:
    """출처·전략·시간봉·매매 유형별 마지막 판정. 최종 추천이 먼저, 나머지는 최신순이다."""
    code = ticker.upper()
    try:
        history = _load(code)
    except LlmJudgmentsMalformedError:
        return _error(503, "llm_judgments_malformed")
    # 판정 시각이 같으면 나중에 받은 판정이 뒤에 온다.
    history.sort(key=lambda row: datetime.fromisoformat(row.judgment.judged_at))
    latest: dict[tuple[str | None, ...], StoredLlmJudgment] = {}
    for row in history:
        judgment = row.judgment
        key = (judgment.source, judgment.strategy, judgment.timeframe, judgment.style)
        latest.pop(key, None)  # 다시 넣어 순서도 마지막 판정 시각을 따르게 한다
        latest[key] = row
    rows = sorted(reversed(latest.values()), key=lambda row: row.judgment.source != "final")
    return JSONResponse(content={
        "status": "ok" if rows else "empty",
        "code": code,
        "name": next((row.judgment.name for row in reversed(history) if row.judgment.name), None),
        "judgments": [_public(row) for row in rows],
    }, headers=_NO_CACHE)
