"""공개 시황·뉴스 브리핑 수신 및 조회. 오늘(KST) 것만 보관한다."""

import logging
import sys
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from ..models.muse import KST
from ..models.muse_market import (
    MuseMarketFile,
    MuseMarketPayload,
    NewsItem,
    StoredMuseMarket,
)
from .muse_results import (
    _NO_CACHE,
    _exclusive_write,
    _MuseRoute,
    _results_path,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from core.store import Store  # noqa: E402

logger = logging.getLogger(__name__)
router = APIRouter(route_class=_MuseRoute)
_DUPLICATE_WINDOW = 20


def _load_history(path: Path) -> list[StoredMuseMarket] | None:
    try:
        payload = Store(path.parent).read("muse_market", compat_path=path)
        return MuseMarketFile.model_validate(payload).history
    except FileNotFoundError:
        return []
    except (OSError, ValueError, RecursionError):
        return None


def _today() -> str:
    return datetime.now(KST).date().isoformat()


def _drop_past(history: list[StoredMuseMarket], today: str) -> list[StoredMuseMarket]:
    """어제 이전 항목을 뺀다. generated_at 은 항상 +09:00 이라 앞 10자가 KST 날짜다.

    자정 직전에는 허용 오차(5분) 안의 내일 날짜가 올 수 있어 보관 대상에 둔다.
    """
    return [row for row in history if row.generated_at[:10] >= today]


def _write_history(path: Path, history: list[StoredMuseMarket]) -> None:
    Store(path.parent).write(
        "muse_market", MuseMarketFile(history=history).model_dump(), compat_path=path,
        indent=2, fsync=True, tmp_style="mkstemp",
    )


def _purge_past(path: Path) -> None:
    """지난 시황을 파일에서도 지운다. 실패해도 응답은 따로 거르므로 조회를 막지 않는다."""
    try:
        with _exclusive_write(path.parent, path.stem):
            # 잠금을 기다리는 동안 새 항목이 저장됐을 수 있어 다시 읽는다.
            stored = _load_history(path)
            if stored is None:
                return
            kept = _drop_past(stored, _today())
            if len(kept) < len(stored):
                _write_history(path, kept)
    except OSError:
        logger.warning("지난 시황 정리 실패", exc_info=True)


def _malformed_response() -> JSONResponse:
    return JSONResponse(
        status_code=503,
        content={"error": "muse_market_malformed"},
        headers=_NO_CACHE,
    )


def _duplicates(
    items: list[NewsItem], history: list[StoredMuseMarket]
) -> list[NewsItem]:
    urls, titles = set(), set()
    for entry in history[:_DUPLICATE_WINDOW]:
        for item in entry.news_items:
            urls.add(item.url.strip())
            titles.add(item.title.strip())
    return [
        item
        for item in items
        if item.url.strip() in urls or item.title.strip() in titles
    ]


@router.post("/muse-market")
def post_muse_market(payload: MuseMarketPayload) -> JSONResponse:
    generated = datetime.fromisoformat(payload.generated_at)
    if generated > datetime.now(KST) + timedelta(minutes=5):
        return JSONResponse(
            status_code=422, content={"error": "generated_at_in_future"}
        )
    path = _results_path().with_name("muse_market.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    with _exclusive_write(path.parent, path.stem):
        stored = _load_history(path)
        if stored is None:
            return _malformed_response()
        # 잠금을 기다리는 동안 자정이 지날 수 있어 잠금 안에서 오늘 날짜를 정한다.
        today = _today()
        history = _drop_past(stored, today)
        entry = StoredMuseMarket(
            **payload.model_dump(),
            id=uuid4().hex,
            received_at=datetime.now(KST).isoformat(),
            duplicate_news=_duplicates(payload.news_items, history),
        )
        # 지난 날짜는 기존 계약(200 + outside_history)대로 저장하지 않고 무시한다.
        accepted = payload.generated_at[:10] >= today
        if accepted:
            history.insert(0, entry)
            history.sort(
                key=lambda row: datetime.fromisoformat(row.generated_at), reverse=True
            )
        if accepted or len(history) < len(stored):
            _write_history(path, history)

    return JSONResponse(
        content={
            "status": "stored" if accepted else "outside_history",
            "history_count": len(history),
            **entry.model_dump(
                include={"id", "generated_at", "received_at", "duplicate_news"}
            ),
        }
    )


@router.get("/muse-market")
def get_muse_market(id: str | None = None, date: str | None = None) -> JSONResponse:
    """오늘(KST) 시황만 반환한다. 오늘 것이 없으면 지난 것으로 대신하지 않고 empty 다."""
    path = _results_path().with_name("muse_market.json")
    stored = _load_history(path)
    if stored is None:
        return _malformed_response()
    today = _today()
    if len(_drop_past(stored, today)) < len(stored):
        _purge_past(path)
    history = [row for row in stored if row.generated_at[:10] == today]
    content = {
        "status": "ok" if history else "empty",
        "latest": history[0].model_dump() if history else None,
        "history": [
            row.model_dump(exclude={"body_markdown", "news_items", "duplicate_news"})
            for row in history
        ],
    }
    if date is not None:
        content["briefings"] = [
            row.model_dump() for row in history if date in ("latest", today)
        ]
    if id is not None:
        content["selected"] = next(
            (row.model_dump() for row in history if row.id == id), None
        )
    return JSONResponse(content=content, headers=_NO_CACHE)
