"""LLM 필터·가격 판정 수신과 종목별 공개 조회. 판정은 기록과 표시에만 쓰고 주문에는 쓰지 않는다."""
from __future__ import annotations

import json
import logging
import re
import sqlite3
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, replace
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter
from fastapi import Path as PathParam
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from ..models.llm_judgment import (
    LatestJudgmentFile,
    LegacyFilterResponse,
    LegacyPriceResponse,
    LlmJudgmentBatch,
    LlmJudgmentPayload,
    LlmJudgmentsFile,
    StoredLlmJudgment,
    StoredResult,
    UnreviewedDisclosure,
)
from ..models.muse import KST
from ..public_text import forbidden
from ..services.llm_representative import (
    by_judged_at,
    detail_view,
    disclosure_status,
    final_value_view,
    held as judgment_held,
    is_expired,
    is_representative,
    judgment_meta,
    judgment_meta_snake,
    judgment_values,
    representative,
    representative_view,
    retained,
    shown_prices,
    summary_view,
    validity_view,
)
from ..services.source_plans import source_plans
from .muse_results import (
    _MAX_BODY_BYTES,
    _NO_CACHE,
    _exclusive_write,
    _MuseRoute,
    _results_path,
    _screen_path,
)
from .plan_judgments import _error

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from core.dates import _xkrx_calendar
from core.engine.llm_delta import comparable_state, document_key, high_importance_disclosures, state_documents
from core.engine.llm_judgment import validate_judgment
from core.judge_screen_file import load_judge_screen
from core.llm_state import (
    QuoteDocuments,
    cached_disclosures,
    ensure_raw_state,
    fundamentals_injected,
    latest_observations,
    latest_observations_with_status,
    quote_snapshot,
    read_quote_documents,
)
from core.store import Store, StoreMalformedError, StoreNotFoundError
from core.store.ticker_values import apply_judgment, expire_early, load_value_rows, load_values

logger = logging.getLogger(__name__)
MAX_SUMMARY_CODES = 500


class _BatchRoute(_MuseRoute):
    max_body_bytes = 1024 * 1024  # nginx 의 기본 본문 상한과 같다


router = APIRouter(route_class=_MuseRoute)
Ticker = Annotated[str, PathParam(pattern=r"^[0-9A-Za-z]{6}$")]


class LlmJudgmentsMalformedError(Exception):
    """판정 파일을 읽을 수 없거나 구조가 예상과 다르다."""


def _file(code: str) -> Path:
    return _results_path().with_name("llm_judgments") / f"{code}.json"


def _doc_store() -> Store:
    return Store(_results_path().parent)


def _load(code: str) -> list[StoredLlmJudgment]:
    """종목이 받은 판정 전체(수신순). 없으면 빈 리스트. 읽기는 core.store 계약을 거친다."""
    try:
        payload = _doc_store().read("llm_judgments", code, compat_path=_file(code))
        stored = LlmJudgmentsFile.model_validate(payload)
    except StoreNotFoundError:
        return []
    except (StoreMalformedError, OSError, ValueError, RecursionError) as exc:
        raise LlmJudgmentsMalformedError from exc
    if stored.code != code:
        raise LlmJudgmentsMalformedError
    return stored.history


def _version(code: str) -> tuple[int, ...] | None:
    """이력 버전(호환 파일·DB 변경 감지). 이력이 없으면 None."""
    return _doc_store().version("llm_judgments", code, compat_path=_file(code))


def _latest_file(code: str) -> Path:
    path = _file(code)
    return path.parent / "latest" / path.name


def _save_latest(code: str, row: StoredLlmJudgment | None, version: tuple[int, ...]) -> StoredLlmJudgment | None:
    """대표 판정 색인을 쓰고 돌려준다. 색인은 이력에서 다시 만들 수 있으므로 쓰지 못해도 넘어간다."""
    if row is not None and row.judgment.state is not None:
        # state 를 줄이기 전에 재무 반영 사실을 확정해 색인에 남긴다.
        injected = row.fundamentals_injected or fundamentals_injected(row.judgment.state)
        slim = row.judgment.model_copy(update={"state": comparable_state(row.judgment.state)})
        row = row.model_copy(update={"judgment": slim, "fundamentals_injected": injected})
    try:
        _doc_store().write(
            "llm_latest",
            LatestJudgmentFile(code=code, history_version=list(version), judgment=row).model_dump(),
            code, compat_path=_latest_file(code), indent=2, fsync=True, tmp_style="mkstemp",
        )
    except OSError:
        logger.warning("대표 판정 색인 저장 실패: %s", code, exc_info=True)
    return row


def save_history(
    code: str, history: list[StoredLlmJudgment], also: Callable[[sqlite3.Connection], None] | None = None,
) -> None:
    """이력과 색인을 함께 쓴다. also 는 이력과 한 트랜잭션에 저장할 최종 값 변경이다. 이력 잠금 안에서 부른다."""
    _doc_store().write(
        "llm_judgments", LlmJudgmentsFile(code=code, history=history).model_dump(), code,
        compat_path=_file(code), indent=2, fsync=True, tmp_style="mkstemp", also=also,
    )
    version = _version(code)
    _save_latest(code, representative(history), version or ())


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
        json.dumps(state, allow_nan=False, ensure_ascii=False).encode("utf-8")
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


def _outcome(row: StoredLlmJudgment) -> dict[str, Any]:
    """탈락한 판정의 가격도 준다. 통과 여부는 passed 로 구분한다."""
    return {"passed": row.result.passed, "reject_reasons": row.result.reasons, "prices": shown_prices(row)}


def _public(row: StoredLlmJudgment, now: datetime | None = None) -> dict[str, Any]:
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
    reason, state_summary = judgment.reason or result.reason, judgment.state_summary
    return {
        "source": judgment.source,
        "strategy": judgment.strategy,
        "timeframe": judgment.timeframe,
        "style": judgment.style,
        **_outcome(row),
        "win_prob": result.win_prob,
        "action": result.action,
        "excludeCode": result.excludeCode,
        "reason": None if forbidden(reason) else reason,
        "state_summary": None if forbidden(state_summary) else state_summary,
        "judged_at": judgment.judged_at,
        **judgment_meta_snake(row, now or datetime.now(KST)),
    }


def _public_detail(row: StoredLlmJudgment, now: datetime) -> dict[str, Any]:
    """상세 계약용 판정 원본(camelCase 메타데이터 포함)."""
    public = _public(row, now)
    return {
        "source": public["source"], "strategy": public["strategy"],
        "timeframe": public["timeframe"], "style": public["style"],
        "passed": public["passed"], "rejectReasons": public["reject_reasons"],
        "prices": public["prices"], "winProb": public["win_prob"],
        "action": public["action"], "excludeCode": public["excludeCode"],
        "reason": public["reason"], "stateSummary": public["state_summary"],
        **judgment_meta(row, now),
    }


@lru_cache(maxsize=1024)
def _representative(path: Path, version: tuple[int, ...]) -> StoredLlmJudgment | None:
    code = path.stem
    if not _latest_file(code).exists():
        # 색인 호환 파일이 없으면 DB 색인만으로 대신하지 않고 다시 만들어 둔다.
        return _save_latest(code, representative(_load(code)), version)
    try:
        payload = _doc_store().read("llm_latest", code, compat_path=_latest_file(code))
        saved = LatestJudgmentFile.model_validate(payload)
        if saved.code == code and tuple(saved.history_version) == version:
            return saved.judgment
    except (StoreNotFoundError, StoreMalformedError, OSError, ValueError, RecursionError):
        pass  # 색인이 없거나 손상됐다
    return _save_latest(code, representative(_load(code)), version)


def load_representative(code: str) -> StoredLlmJudgment | None:
    """종목의 대표 판정. state 에는 비교에 쓰는 값만 있다. 이력 전체는 색인이 이력보다 오래됐을 때만 읽는다."""
    try:
        version = _version(code)
    except OSError as exc:
        raise LlmJudgmentsMalformedError from exc
    if version is None:
        return None
    return _representative(_file(code), version)


def has_history(code: str) -> bool:
    return _doc_store().exists("llm_judgments", code, compat_path=_file(code))


def _payload_error(payload: LlmJudgmentPayload) -> str | None:
    # 상태에는 뉴스 원문이 있어 공개 문장 검사를 하지 않는다. 대신 허용한 필드만 받고 공개하지 않는다.
    if forbidden(payload.model_dump(exclude={"state"})):
        return "forbidden_public_text"
    if payload.state is not None and (error := _state_error(payload.state, payload.code)):
        return error
    if payload.state_summary is None:
        return "state_summary_required"
    if _lacks_reason(payload):
        return "reason_required"
    judged_at = datetime.fromisoformat(payload.judged_at)
    if judged_at > datetime.now(KST) + timedelta(minutes=5):
        return "judged_at_in_future"
    if judged_at.date() < _xkrx_calendar().first_session.date():
        return "invalid_judgment"
    return None


def _same_json(a: LlmJudgmentPayload, b: LlmJudgmentPayload) -> bool:
    """파이썬은 1 과 true 를 같다고 보므로 JSON 문자열로 비교한다."""
    return json.dumps(a.model_dump(), sort_keys=True) == json.dumps(b.model_dump(), sort_keys=True)



def _unreviewed(row: StoredLlmJudgment) -> set[tuple[str, str]]:
    return {document_key(item.title, item.published_at) for item in row.unreviewed_disclosures}


def _with_unreviewed(
    row: StoredLlmJudgment, documents: set[tuple[str, str]], held_at: str | None,
) -> StoredLlmJudgment:
    items = [
        UnreviewedDisclosure(title=title, published_at=at)
        for title, at in sorted(documents, key=lambda item: (item[1], item[0]))
    ]
    return row.model_copy(update={
        "unreviewed_disclosures": items,
        "held_at": held_at if items else None,
    })


def _current_high_disclosures(code: str, now: datetime) -> set[tuple[str, str]]:
    """지금 확인 가능한 고중요 공시. 캐시가 없으면 빈 집합이며 기존 보류는 따로 승계한다."""
    documents, status = cached_disclosures(code, now, data_dir=_screen_path().parent)
    if status == "unavailable":
        return set()
    return high_importance_disclosures({
        document_key(doc.get("title"), doc.get("published_at")) for doc in documents
    })


def _inherit_hold(
    row: StoredLlmJudgment, previous: StoredLlmJudgment | None, now: datetime,
) -> StoredLlmJudgment:
    """새 대표 판정 확정 시점의 보류 승계.

    기존 미검토 집합과 현재 확인 가능한 고중요 공시의 합집합에서 새 판정 입력에 실제로
    포함된 공시만 뺀다. 입력 공시를 검증할 수 없으면 기존 보류를 그대로 유지한다.
    """
    before = _unreviewed(previous) if previous is not None else set()
    held_at = previous.held_at if previous is not None else None
    inputs = state_documents(row.judgment.state, "disclosures")
    if inputs is None:
        return _with_unreviewed(row, before, held_at or now.isoformat())
    remaining = (before | _current_high_disclosures(row.judgment.code, now)) - inputs
    return _with_unreviewed(row, remaining, held_at or now.isoformat())


def _own_hold(row: StoredLlmJudgment, now: datetime) -> StoredLlmJudgment:
    """대표가 아닌 판정도 자기 입력에 없는 현재 고중요 공시는 미검토로 남긴다."""
    inputs = state_documents(row.judgment.state, "disclosures")
    if inputs is None:
        return row
    remaining = _current_high_disclosures(row.judgment.code, now) - inputs
    return _with_unreviewed(row, remaining, now.isoformat())


def _store(payload: LlmJudgmentPayload, accepted: set[tuple[str, str]] | None = None) -> tuple[int, dict[str, Any]]:
    """판정 1건을 검증해 이력에 추가한다. (HTTP 상태, 본문). 단건과 일괄 전송이 함께 쓴다.

    accepted 는 같은 일괄 전송에서 받은 (코드, id)다. 주면 그 종목의 오래된 이력을 정리하고, 방금 받은 판정은 남긴다.
    """
    if error := _payload_error(payload):
        return 422, {"error": error}

    payload = payload.model_copy(update={"code": payload.code.upper()})
    path = _file(payload.code)
    path.parent.mkdir(parents=True, exist_ok=True)
    with _exclusive_write(path.parent, "llm_judgments"):
        try:
            history = _load(payload.code)
        except LlmJudgmentsMalformedError:
            return 503, {"error": "llm_judgments_malformed"}
        row = next((row for row in history if row.judgment.id == payload.id), None)
        duplicate = row is not None
        if row is None:
            now = datetime.now(KST)
            previous = representative(history)
            row = StoredLlmJudgment(
                judgment=payload, result=_receive(payload), received_at=now.isoformat(),
                fundamentals_injected=fundamentals_injected(payload.state),
            )
            history.append(row)
            if accepted is not None:
                keep_ids = {payload.id, *(id_ for code, id_ in accepted if code == payload.code)}
                history = retained(history, now.date(), keep_ids)
            # 보류 해제는 새 판정이 대표로 확정되는 이 시점에만 판단한다.
            if representative(history) is row:
                row = _inherit_hold(row, previous, now)
            else:
                row = _own_hold(row, now)
            history = [row if item.judgment.id == row.judgment.id else item for item in history]
            # 새로 대표가 된 판정만 최종 값이 된다. 다시 받은 판정은 여기 오지 않아 그 뒤의 수정을 되돌리지 않는다.
            values = judgment_values(row) if representative(history) is row else None
            if values is not None and judgment_held(row):
                # 미검토 공시가 남은 판정은 실행 가능한 최종 값으로 활성화하지 않는다.
                values = replace(values, expires_at=min(values.expires_at, now))
            # SQLite INTEGER는 부호 있는 64비트 정수다.
            if values and any(price is not None and price >= 2**63 for price in values.prices):
                return 422, {"error": "invalid_judgment"}
            save_history(
                payload.code, history, values and (lambda conn: apply_judgment(conn, payload.code, values)),
            )
        elif not _same_json(row.judgment, payload):
            return 409, {"error": "judgment_conflict"}
    if accepted is not None:
        accepted.add((payload.code, payload.id))
    return 201, {
        "status": "stored", "id": payload.id, "code": payload.code, "duplicate": duplicate,
        "received_at": row.received_at, "history_count": len(history), **_outcome(row),
    }


# 파일 I/O 와 잠금 대기가 event loop 를 막지 않도록 모두 sync 함수로 둔다.
@router.post("/llm-judgments", status_code=201)
def post_llm_judgment(payload: LlmJudgmentPayload) -> JSONResponse:
    """판정 1건을 저장한다. 탈락도 저장하고 사유를 돌려준다."""
    status, body = _store(payload)
    return _error(status, body["error"]) if "error" in body else JSONResponse(status_code=status, content=body)


def _schema_errors(exc: ValidationError) -> list[dict[str, Any]]:
    """입력값은 돌려주지 않는다. 필드 이름에는 응답으로 보낼 수 없는 문자가 있을 수 있다."""
    return [
        {
            "type": error["type"], "msg": error["msg"],
            "loc": [part if isinstance(part, int) else part.encode("utf-8", "replace").decode() for part in error["loc"]],
        }
        for error in exc.errors(include_url=False, include_context=False, include_input=False)
    ]


def _batch_result(raw: Any, accepted: set[tuple[str, str]]) -> dict[str, Any]:
    """항목 하나의 결과. 다른 항목의 저장을 막지 않도록 실패도 값으로 돌려준다."""
    try:
        if len(json.dumps(raw, ensure_ascii=False).encode("utf-8", "surrogatepass")) > _MAX_BODY_BYTES:
            return {"status": "rejected", "error": "payload_too_large"}
        payload = LlmJudgmentPayload.model_validate(raw)
    except ValidationError as exc:
        return {"status": "rejected", "error": "invalid_judgment", "detail": _schema_errors(exc)}
    except (RecursionError, ValueError):  # 지나치게 깊은 값, UTF-8 로 바꿀 수 없는 필드 이름
        return {"status": "rejected", "error": "invalid_judgment"}
    try:
        status, body = _store(payload, accepted)
    except OSError:
        logger.exception("판정 저장 실패: %s", payload.code)
        status, body = 503, {"error": "storage_failed"}
    if "error" in body:
        outcome = {422: "rejected", 409: "conflict"}.get(status, "failed")
        return {"id": payload.id, "code": payload.code.upper(), **body, "status": outcome}
    duplicate = body.pop("duplicate")
    return {**body, "status": "duplicate" if duplicate else "stored"}


def post_llm_judgment_batch(payload: LlmJudgmentBatch) -> JSONResponse:
    """여러 종목의 판정을 순서대로 저장한다. 항목마다 결과가 다르므로 처리했으면 200 이다."""
    accepted: set[tuple[str, str]] = set()
    results = [{"index": index, **_batch_result(raw, accepted)} for index, raw in enumerate(payload.judgments)]
    counts = Counter(result["status"] for result in results)
    done = counts["stored"] + counts["duplicate"]
    return JSONResponse(content={
        "status": "ok" if done == len(results) else "partial",
        "stored_count": counts["stored"], "duplicate_count": counts["duplicate"],
        "failed_count": len(results) - done, "results": results,
    }, headers=_NO_CACHE)


router.add_api_route(
    "/llm-judgments/batch", post_llm_judgment_batch, methods=["POST"], route_class_override=_BatchRoute,
)


def _apply_observation(
    rows: list[StoredLlmJudgment], latest: dict[str, Any], now: datetime,
) -> tuple[list[StoredLlmJudgment], set[str]]:
    """관측 결과를 행에 적용한다. (갱신된 행, 이번에 조기 만료된 판정 id)

    미검토 공시는 합집합으로만 늘어난다. 캐시에서 사라졌거나 조회에 실패해도 해제되지 않고,
    이미 만료된 판정에도 새 고중요 공시가 추가된다.
    """
    latest_docs = state_documents(latest, "disclosures")
    updated, newly_expired = [], set()
    for row in rows:
        documents = _unreviewed(row)
        if latest_docs is not None:
            judged_docs = state_documents(row.judgment.state, "disclosures")
            if judged_docs is not None:
                documents |= high_importance_disclosures(latest_docs - judged_docs)
            else:
                judged_at = datetime.fromisoformat(row.judgment.judged_at)
                documents |= {
                    item for item in high_importance_disclosures(latest_docs)
                    if datetime.fromisoformat(item[1]) > judged_at
                }
        changed = _with_unreviewed(row, documents, row.held_at or now.isoformat())
        if not is_expired(row, now) and is_expired(row, now, latest):
            changed = changed.model_copy(update={"early_expired_at": now.isoformat()})
            newly_expired.add(row.judgment.id)
        updated.append(changed)
    return updated, newly_expired


def observe_expiry_detailed(
    code: str, rows: list[StoredLlmJudgment], now: datetime, latest: dict[str, Any] | None = None,
    documents: QuoteDocuments | None = None, observation_status: str | None = None,
) -> tuple[list[StoredLlmJudgment], str]:
    """조기 만료와 공시 보류를 관측해 저장한다. (갱신된 행, 공시 관측 상태)

    색인의 캐시 객체는 바꾸지 않는다. 잠금 뒤에는 최신 이력을 다시 읽어 적용하므로
    관측과 재판정 저장이 겹쳐도 공시가 유실되지 않는다.
    """
    if latest is None:
        latest, status = latest_observations_with_status(
            code, now, data_dir=_screen_path().parent, documents=documents,
        )
    else:
        status = observation_status or (
            "unavailable" if state_documents(latest, "disclosures") is None
            else "ok" if state_documents(latest, "disclosures") else "empty"
        )
    observed, _ = _apply_observation(rows, latest, now)
    if observed == rows:
        return rows, status
    try:
        with _exclusive_write(_file(code).parent, "llm_judgments"):
            history = _load(code)
            updated, newly_expired = _apply_observation(history, latest, now)
            if updated != history:
                main = representative(updated)
                # 최종 값이 이 판정에서 온 것일 때만 함께 만료된다(출처 연결로 확인).
                early = (
                    datetime.fromisoformat(main.judgment.judged_at)
                    if main and main.judgment.id in newly_expired else None
                )
                main_id = main.judgment.id if early and main else None
                save_history(
                    code, updated,
                    early and (lambda conn: expire_early(conn, code, early, now, judgment_id=main_id)),
                )
    except OSError as exc:
        raise LlmJudgmentsMalformedError from exc
    return observed, status


def observe_expiry(
    code: str, rows: list[StoredLlmJudgment], now: datetime, latest: dict[str, Any] | None = None,
    documents: QuoteDocuments | None = None,
) -> list[StoredLlmJudgment]:
    return observe_expiry_detailed(code, rows, now, latest, documents)[0]


def observation_view(
    row: StoredLlmJudgment | None, now: datetime, status: str,
) -> dict[str, Any]:
    """실시간·상세 응답의 공시 관측 결과."""
    meta = judgment_meta(row, now) if row else None
    return {
        "status": status,
        "observedAt": now.isoformat(timespec="seconds"),
        "held": bool(meta and meta["held"]),
        "heldAt": meta["heldAt"] if meta else None,
        "expired": bool(meta and (meta["expired"] or meta["delayed"])),
        "hasDataError": bool(meta and meta["hasDataError"]) or status in ("partial", "unavailable"),
        "disclosureStatus": disclosure_status(row),
    }

def summaries(codes: list[str], now: datetime) -> tuple[list[dict[str, Any]], list[str]]:
    """(요청한 순서의 최종 값 요약, 읽지 못한 종목)."""
    rows: dict[str, StoredLlmJudgment | None] = {}
    try:
        versions = _doc_store().versions("llm_judgments", codes)
    except OSError:
        logger.exception("판정 이력 조회 실패")
        return [], codes
    documents = read_quote_documents(_screen_path().parent)
    for code in codes:
        try:
            row = _representative(_file(code), versions[code]) if code in versions else None
            if row is not None:
                row, = observe_expiry(code, [row], now, documents=documents)
        except LlmJudgmentsMalformedError:
            logger.warning("판정 이력 손상: %s", code)
            continue
        rows[code] = row
    try:
        values = load_values(_doc_store().db_path, rows)  # 조기 만료를 저장한 뒤에 읽는다
    except OSError:
        logger.exception("최종 값 조회 실패")
        return [], codes
    judgments = [summary_view(code, row, values.get(code), now) for code, row in rows.items()]
    if any(row["entry"] is None for row in judgments):
        plans = source_plans()
        judgments = [{**row, **plans.get(row["code"], {})} if row["entry"] is None else row for row in judgments]
    return judgments, [code for code in codes if code not in rows]


@router.get("/llm-judgments/summary")
def get_llm_summary(codes: str = "") -> JSONResponse:
    """종목별 최종 값의 상태, 신뢰도, 세 가격. 요청한 순서로 주고, 판정도 최종 값도 없는 종목은 pending 이다."""
    wanted = list(dict.fromkeys(code.strip().upper() for code in codes.split(",")))
    if len(wanted) > MAX_SUMMARY_CODES or not all(re.fullmatch(r"[0-9A-Z]{6}", code) for code in wanted):
        return _error(422, "invalid_codes")
    judgments, unavailable = summaries(wanted, datetime.now(KST))
    return JSONResponse(content={"judgments": judgments, "unavailable": unavailable}, headers=_NO_CACHE)


def _blocked(code: str) -> bool:
    """기술 분석의 거래 차단 여부. 기술 판정이 없는 것은 차단이 아니다."""
    screen = load_judge_screen(_screen_path(), api=True)
    for stock in (screen or {}).get("stocks") or []:
        if isinstance(stock, dict) and str(stock.get("code", "")).upper() == code:
            plan = stock.get("plan")
            return isinstance(plan, dict) and plan.get("trade_allowed") is False
    return False


@router.get("/llm-judgments/{ticker}")
def get_llm_judgments(ticker: Ticker, view: str | None = None) -> JSONResponse:
    """최종 값(representative)과 출처·전략·시간봉·매매 유형별 마지막 판정. 최종 추천이 먼저, 나머지는 최신순이다.

    view=detail 이면 대표 판정 원본·최종 값·참고 가격을 분리한 상세 계약을 준다.
    """
    code, now = ticker.upper(), datetime.now(KST)
    try:
        history = _load(code)
    except LlmJudgmentsMalformedError:
        return _error(503, "llm_judgments_malformed")
    history = by_judged_at(history)
    main = representative(history)
    latest: dict[tuple[str | None, ...], StoredLlmJudgment] = {}
    for row in history:
        if is_representative(row):
            continue
        judgment = row.judgment
        key = (judgment.source, judgment.strategy, judgment.timeframe, judgment.style)
        latest.pop(key, None)  # 다시 넣어 순서도 마지막 판정 시각을 따르게 한다
        latest[key] = row
    rows = sorted(reversed(latest.values()), key=lambda row: row.judgment.source != "final")
    try:
        observed, observation_status = observe_expiry_detailed(
            code, [main, *rows] if main else rows, now,
        )
        version, values = load_value_rows(_doc_store().db_path, [code]).get(code, (0, None))
    except (LlmJudgmentsMalformedError, OSError):
        return _error(503, "llm_judgments_malformed")
    if main:
        main, *rows = observed
    else:
        rows = observed
    name = next((row.judgment.name for row in reversed(history) if row.judgment.name), None)
    if view == "detail":
        plan = source_plans().get(code)
        snapshot = quote_snapshot(code, now, data_dir=_screen_path().parent)
        return JSONResponse(content={
            "status": "ok" if history or values else "empty",
            "code": code,
            "name": name,
            "representativeJudgment": representative_view(main, now) if main else None,
            "finalValue": final_value_view(main, version, values, now),
            "referencePlan": (
                {"prices": {**{k: plan[k] for k in ("entry", "stop", "target")}, "chaseLimit": None},
                 "priceSource": plan["price_source"]}
                if plan else None
            ),
            "judgments": [_public_detail(row, now) for row in rows],
            "disclosureObservation": observation_view(main, now, observation_status),
            "quoteSnapshot": snapshot,
            "validity": validity_view(
                main, values, now, blocked=_blocked(code),
                observation_status=observation_status,
                snapshot_valid=snapshot["price"] is not None,
            ),
        }, headers=_NO_CACHE)
    final = detail_view(main, values, now)
    status = "ok" if history or final else "empty"
    if (final is None or final["prices"] is None) and (plan := source_plans().get(code)):
        source = plan.pop("price_source")
        final = {
            **(final or {"status": "pending", **dict.fromkeys(
                ("confidence", "price_confidence", "reason", "judged_at", "expires_at"))}),
            "prices": {**plan, "chaseLimit": plan["entry"]}, "price_source": source,
        }
    return JSONResponse(content={
        "status": status,
        "code": code,
        "name": name,
        **({"representative": final} if final else {}),
        "judgments": [_public(row, now) for row in rows],
    }, headers=_NO_CACHE)
