"""매매 계획 후보 조회와 LLM shadow 판정 수신·조회. 판정은 기록만 하고 주문에는 쓰지 않는다."""
from __future__ import annotations

import os
import sys
from datetime import date as Date
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..models.muse import KST
from ..models.plan_judgment import (
    DateStr,
    PlanJudgmentsFile,
    PlanJudgmentsPayload,
    StoredPlanJudgment,
)
from ..public_prices import strip_price_text
from ..public_text import forbidden
from .muse_results import (
    _NO_CACHE,
    _auth_error,
    _exclusive_write,
    _MuseRoute,
    _results_path,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from core.engine.plan_judgments import build_candidate, judgment_deadline, plan_stocks
from core.store import Store, StoreMalformedError, StoreNotFoundError

router = APIRouter(route_class=_MuseRoute)


class PlanJudgmentsMalformedError(Exception):
    """판정 파일을 읽을 수 없거나 구조가 예상과 다르다."""


class JudgeHistoryMalformedError(Exception):
    """마감 판정 이력을 읽을 수 없거나 구조가 예상과 다르다."""


def _history_dir() -> Path:
    return Path(os.getenv("SIGNAL_API_DATA_DIR", "data")) / "judge_history"


def _judgments_dir() -> Path:
    return _results_path().with_name("plan_judgments")


def _dates(directory: Path) -> list[str]:
    """날짜별 문서의 날짜. 최신순. 호환 파일과 DB의 합집합이다."""
    kind = "judge_history" if directory.name == "judge_history" else "plan_judgments"
    return Store(directory.parent).list_keys(kind)


def _error(status: int, error: str, **detail: Any) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": error, **detail}, headers=_NO_CACHE)


def _load_candidates(day: str) -> tuple[str, list[dict[str, Any]]] | None:
    """(마감본 생성 시각, 후보). 원장과 같은 파일·같은 조건으로 고른다. 마감본이 없으면 None."""
    try:
        screen = Store(_history_dir().parent).read("judge_history", day)
        if screen["date"] != day:
            raise ValueError("판정 이력 날짜 불일치")
        return screen["generated_at"], [build_candidate(stock) for stock in plan_stocks(screen, day)]
    except StoreNotFoundError:
        return None
    except (StoreMalformedError, OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
        raise JudgeHistoryMalformedError from exc


def _load_judgments(day: str) -> list[StoredPlanJudgment]:
    """그날 받은 판정 전체(수신순). 파일이 없으면 빈 리스트."""
    try:
        payload = Store(_judgments_dir().parent).read("plan_judgments", day)
        stored = PlanJudgmentsFile.model_validate(payload)
    except StoreNotFoundError:
        return []
    except (StoreMalformedError, OSError, ValueError, RecursionError) as exc:
        raise PlanJudgmentsMalformedError from exc
    if stored.date != day:
        raise PlanJudgmentsMalformedError
    return stored.history


def _by_judged_at(history: list[StoredPlanJudgment]) -> list[StoredPlanJudgment]:
    """판정 시각순. 시각이 같으면 나중에 받은 판정이 뒤에 온다."""
    return sorted(history, key=lambda row: datetime.fromisoformat(row.judged_at))


@lru_cache(maxsize=2048)
def _decisions(directory: str, day: str, _version: tuple[int, ...]) -> dict[tuple[str, str], str]:
    return {(row.code, row.input_hash): row.decision for row in _by_judged_at(_load_judgments(day))}


def load_decisions(day: str) -> dict[tuple[str, str], str]:
    """(종목 코드, input_hash) 별 마지막 판정. 원장 요약이 신호일마다 부르므로 문서가 바뀔 때만 다시 읽는다."""
    directory = _judgments_dir()
    try:
        version = Store(directory.parent).version("plan_judgments", day)
    except OSError as exc:
        raise PlanJudgmentsMalformedError from exc
    if version is None:
        return {}
    return _decisions(str(directory), day, version)


# 파일 I/O 와 잠금 대기가 event loop 를 막지 않도록 모두 sync 함수로 둔다.
@router.get("/plan-candidates")
def get_plan_candidates(request: Request, date: DateStr | None = None) -> JSONResponse:
    """마감본에서 계획이 있는 종목(매매 차단 포함). date 를 생략하면 가장 최근 마감본.

    수식으로 계산한 가격을 그대로 주므로 토큰이 있어야 한다.
    """
    error = _auth_error(request)
    if error is not None:
        return error
    day = date or next(iter(_dates(_history_dir())), None)
    try:
        loaded = _load_candidates(day) if day else None
        if day is None or loaded is None:
            return JSONResponse(content={
                "status": "empty", "date": day, "generated_at": None, "deadline": None, "candidates": [],
            }, headers=_NO_CACHE)
        generated_at, candidates = loaded
        return JSONResponse(content={
            "status": "ok", "date": day, "generated_at": generated_at,
            "deadline": judgment_deadline(Date.fromisoformat(day)).isoformat(),
            "candidates": candidates,
        }, headers=_NO_CACHE)
    except (JudgeHistoryMalformedError, ValueError):
        return _error(503, "judge_history_malformed")


@router.post("/plan-judgments", status_code=201)
def post_plan_judgments(payload: PlanJudgmentsPayload) -> JSONResponse:
    """판정을 검증해 날짜별 이력에 추가한다. 한 건이라도 어긋나면 요청 전체를 저장하지 않는다."""
    rows, now = payload.judgments, datetime.now(KST)
    blocked = [row.code for row in rows if forbidden(row.model_dump())]
    if blocked:
        return _error(422, "forbidden_public_text", codes=blocked)
    future = [row.code for row in rows if datetime.fromisoformat(row.judged_at) > now + timedelta(minutes=5)]
    if future:
        return _error(422, "judged_at_in_future", codes=future)
    try:
        loaded = _load_candidates(payload.date)
    except JudgeHistoryMalformedError:
        return _error(503, "judge_history_malformed")
    if loaded is None:
        return _error(422, "candidates_not_found")
    if now >= judgment_deadline(Date.fromisoformat(payload.date)):
        return _error(422, "judgment_window_closed")
    hashes = {candidate["code"]: candidate["input_hash"] for candidate in loaded[1]}
    unknown = [row.code for row in rows if row.code not in hashes]
    if unknown:
        return _error(422, "outside_plan_candidates", codes=unknown)
    mismatched = [row.code for row in rows if row.input_hash != hashes[row.code]]
    if mismatched:
        return _error(422, "input_hash_mismatch", codes=mismatched)

    directory = _judgments_dir()
    directory.mkdir(parents=True, exist_ok=True)
    with _exclusive_write(directory, "plan_judgments"):
        try:
            history = _load_judgments(payload.date)
        except PlanJudgmentsMalformedError:
            return _error(503, "plan_judgments_malformed")

        def key(row: Any) -> tuple[str, ...]:
            return row.code, row.judged_at, row.model, row.prompt_version, row.input_hash

        # 판정 키가 같은데 내용이 다르면 어느 쪽이 맞는지 알 수 없다. 조용히 버리지 않고 요청 전체를 거부한다
        seen = {key(row): (row.decision, row.reason) for row in history}
        conflicts = [row.code for row in rows if key(row) in seen and seen[key(row)] != (row.decision, row.reason)]
        if conflicts:
            return _error(409, "judgment_conflict", codes=conflicts)
        received_at = datetime.now(KST).isoformat()
        added = [
            StoredPlanJudgment(**row.model_dump(), received_at=received_at) for row in rows if key(row) not in seen
        ]
        if added:
            history.extend(added)
            Store(directory.parent).write(
                "plan_judgments",
                PlanJudgmentsFile(date=payload.date, history=history).model_dump(),
                payload.date, indent=2, fsync=True, tmp_style="mkstemp",
            )
    return JSONResponse(status_code=201, content={
        "status": "stored", "date": payload.date, "received_at": received_at,
        "stored_count": len(added), "duplicate_count": len(rows) - len(added), "history_count": len(history),
    })


@router.get("/plan-judgments")
def get_plan_judgments(date: DateStr | None = None) -> JSONResponse:
    """종목별 마지막 판정. date 를 지정하면 그날 받은 판정 전체를 history 로 함께 준다."""
    dates = _dates(_judgments_dir())
    day = date or next(iter(dates), None)
    try:
        history = _load_judgments(day) if day else []
    except PlanJudgmentsMalformedError:
        return _error(503, "plan_judgments_malformed")

    def public(row: StoredPlanJudgment) -> dict[str, Any]:
        reason = strip_price_text(row.reason)
        # 검사 규칙을 추가하기 전에 저장한 판정에는 2차 목표가 등 금지 문구가 남아 있다.
        return {**row.model_dump(), "reason": "" if forbidden(reason) else reason}

    latest = {row.code: public(row) for row in _by_judged_at(history)}
    return JSONResponse(content={
        "status": "ok" if history else "empty",
        "shadow": True,
        "date": day,
        "dates": dates,
        "judgments": list(latest.values()),
        **({"history": [public(row) for row in history]} if date else {}),
    }, headers=_NO_CACHE)
