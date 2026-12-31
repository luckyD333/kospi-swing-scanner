from __future__ import annotations

import fcntl
import logging
import os
import sqlite3
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from ..models.muse import KST, MuseResultsFile, MuseResultsPayload

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from core.store import Store  # noqa: E402
from core.store.files import write_json_atomic  # noqa: E402
from core.store.ticker_values import (  # noqa: E402
    PRICES,
    Recommendation,
    apply_recommendation,
    load_values,
)
from ..public_prices import public_muse
from ..public_text import forbidden
from ..services.external_auth import shared_token, token_error
from ..services.web_data import llm_summaries

logger = logging.getLogger(__name__)
_MAX_BODY_BYTES = 256 * 1024
_NO_CACHE = {"Cache-Control": "no-cache"}
_write_lock = threading.Lock()


class MuseResultsMalformedError(Exception):
    """저장 파일을 읽을 수 없거나 구조가 예상과 다르다."""


def _auth_error(request: Request) -> JSONResponse | None:
    if not shared_token():
        return JSONResponse(status_code=503, content={"error": "muse_ingest_not_configured"})
    return token_error(request, "read" if request.method == "GET" else "write")


async def _read_limited_body(request: Request, limit: int) -> bytes | None:
    """본문을 읽는다. 상한을 넘으면 나머지를 읽지 않고 None 을 반환한다."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > limit:
            return None
    return bytes(body)


def _with_body(request: Request, body: bytes) -> Request:
    """이미 읽은 본문을 다시 읽을 수 있는 Request 를 만든다."""

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": body, "more_body": False}

    return Request(request.scope, receive)


class _MuseRoute(APIRoute):
    """POST 본문을 파싱하기 전에 토큰과 본문 크기를 확인하는 route.

    Depends 는 JSON 파싱 뒤에 실행되어, 미인증 요청도 깨진 JSON 이면 422 를 받는다.
    """

    max_body_bytes = _MAX_BODY_BYTES

    def get_route_handler(self) -> Callable:
        original = super().get_route_handler()

        async def handler(request: Request) -> Response:
            if request.method == "POST":
                error = _auth_error(request)
                if error is not None:
                    return error
                body = await _read_limited_body(request, self.max_body_bytes)
                if body is None:
                    return JSONResponse(status_code=413, content={"error": "payload_too_large"})
                request = _with_body(request, body)
            try:
                return await original(request)
            except RequestValidationError as exc:
                # 기본 422 는 입력값을 되돌려주는데, NaN/Infinity 는 JSON 직렬화에 실패해
                # 500 이 된다. 입력값을 빼고 같은 형식으로 넘긴다.
                raise RequestValidationError(
                    [
                        {k: v for k, v in err.items() if k not in ("input", "ctx")}
                        for err in exc.errors()
                    ]
                ) from exc

        return handler


router = APIRouter(route_class=_MuseRoute)


def _results_path() -> Path:
    return Path(os.getenv("MUSE_DATA_DIR") or os.getenv("SIGNAL_API_DATA_DIR", "data")) / "muse_results.json"


def _dump_result(result: MuseResultsPayload) -> dict[str, Any]:
    # 대화가 없는 기존 전송의 저장·응답 형식을 유지한다.
    return result.model_dump(exclude={"discussion"} if not result.discussion else None)


def _load_history(path: Path) -> list[dict[str, Any]]:
    """저장된 이력(최신순)을 스키마 전체로 검증해 읽는다. 없으면 빈 리스트.

    읽기는 core.store 계약을 거친다(SQLite 기준, 호환 파일 변경 시 반영).
    """
    try:
        payload = Store(path.parent).read("muse_results", compat_path=path)
        stored = MuseResultsFile.model_validate(payload)
    except FileNotFoundError:
        return []
    # ValueError 는 JSONDecodeError, UnicodeDecodeError, pydantic ValidationError 를 포함한다.
    except (OSError, ValueError, RecursionError) as exc:
        raise MuseResultsMalformedError from exc
    return [_dump_result(entry) for entry in stored.history]


@contextmanager
def _exclusive_write(directory: Path, stem: str = "muse_results") -> Iterator[None]:
    """읽기-수정-쓰기 구간을 보호한다.

    운영은 uvicorn worker 가 2개라 threading.Lock 만으로는 이력이 유실될 수 있어
    프로세스 간 파일 잠금을 함께 건다.
    """
    with _write_lock, open(directory / f".{stem}.lock", "a") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        yield  # 파일을 닫을 때 잠금이 풀린다.


def _write_atomic(path: Path, body: dict[str, Any]) -> None:
    """호환 파일 원자 쓰기(indent=2, fsync). 실제 구현은 core.store.files 다."""
    write_json_atomic(path, body, indent=2, fsync=True, tmp_style="mkstemp")


def recommendations(result: dict[str, Any]) -> dict[str, Recommendation]:
    """추천 1건에서 종목별로 최종 값에 반영할 항목."""
    judged_at = datetime.fromisoformat(result["generated_at"])
    return {
        pick["code"].upper(): Recommendation(
            judged_at=judged_at, passed=pick["filter_passed"], confidence=pick["win_prob"], score=pick["score"],
            **{name: pick[name] for name in PRICES},
        )
        for pick in result["picks"]
    }


def _write_history(
    path: Path, history: list[dict[str, Any]], also: Callable[[sqlite3.Connection], None] | None = None,
) -> None:
    """추천 이력을 SQLite와 호환 파일에 함께 쓴다. also 는 한 트랜잭션에 저장할 최종 값 변경이다."""
    Store(path.parent).write(
        "muse_results", {"history": history}, compat_path=path,
        indent=2, fsync=True, tmp_style="mkstemp", also=also,
    )


def _retain(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """최신순 이력에서 최신본과 최신 마감본만 남긴다(같은 건이면 1건).

    마감본은 scripts/paper_trade.py 가 이 파일에서 직접 읽어 당일 주문을 만들므로,
    이후 장중본이 도착해도 남겨야 한다.
    """
    close = next((i for i, row in enumerate(history) if row.get("edition") == "close"), 0)
    return [row for i, row in enumerate(history) if i in (0, close)]


def _purge_past(path: Path) -> None:
    """지난 추천을 파일에서도 지운다. 실패해도 응답에는 최신본만 나가므로 조회를 막지 않는다."""
    try:
        with _exclusive_write(path.parent):
            # 잠금을 기다리는 동안 새 추천이 저장됐을 수 있어 다시 읽는다.
            history = _load_history(path)
            kept = _retain(history)
            if len(kept) < len(history):
                _write_history(path, kept)
    except (OSError, MuseResultsMalformedError):
        logger.warning("지난 추천 정리 실패", exc_info=True)


def _malformed_response() -> JSONResponse:
    return JSONResponse(
        status_code=503, content={"error": "muse_results_malformed"}, headers=_NO_CACHE,
    )


def _screen_path() -> Path:
    return Path(os.getenv("SIGNAL_API_DATA_DIR", "data")) / "judge_screen.json"


def _stock_codes(payload: MuseResultsPayload) -> set[str] | None:
    """당일 또는 직전 거래일 판정 목록. 마감본(15:45)도 당일 판정(16:10)보다 먼저 도착한다."""
    from exchange_calendars import get_calendar

    path = _screen_path()
    try:
        screen = Store(path.parent, api=True).read("judge_screen", compat_path=path)
        raw = screen["generated_at"]
        stamp = datetime.fromisoformat(raw[:-1] + "+00:00" if raw.endswith("Z") else raw)
        if stamp.tzinfo is None:
            return None
        day = datetime.fromisoformat(payload.generated_at).date()
        snapshot = stamp.astimezone(KST).date()
        if snapshot != day and (
            snapshot > day
            or get_calendar("XKRX").date_to_session(day - timedelta(days=1), direction="previous").date() != snapshot
        ):
            return None
        return {row["code"].upper() for key in ("stocks", "failed") for row in screen[key]} or None
    except (KeyError, AttributeError, OSError, ValueError, TypeError, OverflowError):
        return None


# 파일 I/O 와 잠금 대기가 event loop 를 막지 않도록 sync 함수로 두어 threadpool 에서 실행한다.
@router.post("/muse-results", status_code=201)
def post_muse_results(payload: MuseResultsPayload) -> JSONResponse:
    """Muse 최종 추천 리스트를 검증해 최신본과 최신 마감본만 저장한다."""
    if datetime.fromisoformat(payload.generated_at) > datetime.now(KST) + timedelta(minutes=5):
        return JSONResponse(status_code=422, content={"error": "generated_at_in_future"})
    if forbidden(payload.model_dump()):
        return JSONResponse(status_code=422, content={"error": "forbidden_public_text"})
    path = _results_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with _exclusive_write(path.parent):
        try:
            stored = _load_history(path)
        except MuseResultsMalformedError:
            return _malformed_response()
        history = _retain(stored)
        if len(history) < len(stored):
            # 아래에서 중복이나 검증 실패로 끝나도 지난 추천은 정리한다.
            _write_history(path, history)
        existing = next((row for row in history if row["source"] == payload.source
                         and row["generated_at"] == payload.generated_at), None)
        if existing:
            return JSONResponse(status_code=201, content={
                "status": "stored", "generated_at": payload.generated_at,
                "received_at": existing["received_at"], "history_count": len(history),
            })
        codes = _stock_codes(payload)
        if codes is None:
            return JSONResponse(status_code=503, content={"error": "stock_universe_unavailable"})
        if any(p.code.upper() not in codes for p in payload.picks):
            return JSONResponse(status_code=422, content={"error": "outside_stock_universe"})
        received_at = datetime.now(KST).isoformat()
        entry = {**_dump_result(payload), "received_at": received_at}
        history.insert(0, entry)
        history.sort(key=lambda row: datetime.fromisoformat(row["generated_at"]), reverse=True)
        history = _retain(history)
        # 늦게 도착한 지난 추천은 저장하지 않고 시황 API 와 같은 상태값으로 알린다.
        accepted = any(row is entry for row in history)
        if accepted:
            def apply(conn: sqlite3.Connection) -> None:
                for code, rec in recommendations(entry).items():
                    apply_recommendation(conn, code, rec, datetime.now(KST))

            # 최신 추천만 최종 값이 된다. 최신본보다 이른 마감본은 가상 계좌용으로 보관만 한다.
            _write_history(path, history, apply if history[0] is entry else None)

    return JSONResponse(
        status_code=201,
        content={
            "status": "stored" if accepted else "outside_history",
            "generated_at": payload.generated_at,
            "received_at": received_at,
            "history_count": len(history),
        },
    )


def _with_final_values(latest: dict[str, Any], db_path: Path) -> dict[str, Any]:
    """만료 전에는 최종 통과 여부, 점수, 승률을 반영하고 유효한 가격만 공개한다."""
    codes = [pick["code"] for pick in latest["picks"]]
    llm_summaries(codes)  # LLM 판정의 조기 만료를 확인해 저장한다. 최종 값과 지금 시각은 그 뒤에 구한다
    values, now = load_values(db_path, codes), datetime.now(KST)
    for pick in latest["picks"]:
        final = values.get(pick["code"].upper())
        if final and not final.expired(now):
            pick.update(filter_passed=final.passed, score=final.score, win_prob=final.confidence)
        if final and final.prices_valid(now):
            pick.update({name: getattr(final, name) for name in PRICES})
    return latest


@router.get("/muse-results")
def get_muse_results(view: str = "full") -> JSONResponse:
    """최신 추천 리스트만 반환한다. history 는 하위호환용 빈 배열이다."""
    path = _results_path()
    try:
        history = _load_history(path)
        latest = _with_final_values(public_muse(history[0]), Store(path.parent).db_path) if history else None
    except (MuseResultsMalformedError, OSError):
        return _malformed_response()
    if len(_retain(history)) < len(history):
        _purge_past(path)
    if latest and view in ("home", "timestamp"):
        # 홈 카드와 스크리너 시각 비교에는 회의 전문·투표 내역이 필요 없다.
        fields = ("code", "name", "price", "pct_change", "entry", "stop", "target", "score", "stage", "rank")
        picks = latest["picks"] if view == "home" else []
        latest = {
            "generated_at": latest["generated_at"],
            "picks": [{key: pick[key] for key in fields if key in pick} for pick in picks],
        }
    return JSONResponse(
        content={
            "status": "ok" if history else "empty",
            "latest": latest,
            "history": [],
        },
        headers=_NO_CACHE,
    )
