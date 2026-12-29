"""공개 시황·뉴스 브리핑 수신 및 조회."""

import json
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
    _write_atomic,
)

router = APIRouter(route_class=_MuseRoute)
_DUPLICATE_WINDOW = 20


def _load_history(path: Path) -> list[StoredMuseMarket] | None:
    try:
        return MuseMarketFile.model_validate(
            json.loads(path.read_text(encoding="utf-8"))
        ).history
    except FileNotFoundError:
        return []
    except (OSError, ValueError, RecursionError):
        return None


def _recent(history: list[StoredMuseMarket], cutoff: datetime) -> list[StoredMuseMarket]:
    return [row for row in history if datetime.fromisoformat(row.generated_at) >= cutoff]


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
    now = datetime.now(KST)
    generated = datetime.fromisoformat(payload.generated_at)
    if generated > now + timedelta(minutes=5):
        return JSONResponse(
            status_code=422, content={"error": "generated_at_in_future"}
        )
    path = _results_path().with_name("muse_market.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    with _exclusive_write(path.parent, path.stem):
        history = _load_history(path)
        if history is None:
            return _malformed_response()
        cutoff = now - timedelta(days=30)
        history = _recent(history, cutoff)
        entry = StoredMuseMarket(
            **payload.model_dump(),
            id=uuid4().hex,
            received_at=datetime.now(KST).isoformat(),
            duplicate_news=_duplicates(payload.news_items, history),
        )
        if generated >= cutoff:
            history.insert(0, entry)
            history.sort(
                key=lambda row: datetime.fromisoformat(row.generated_at), reverse=True
            )
            _write_atomic(path, MuseMarketFile(history=history).model_dump())

    return JSONResponse(
        content={
            "status": "stored" if generated >= cutoff else "outside_history",
            "history_count": len(history),
            **entry.model_dump(
                include={"id", "generated_at", "received_at", "duplicate_news"}
            ),
        }
    )


@router.get("/muse-market")
def get_muse_market(id: str | None = None, date: str | None = None) -> JSONResponse:
    history = _load_history(_results_path().with_name("muse_market.json"))
    if history is None:
        return _malformed_response()
    history = _recent(history, datetime.now(KST) - timedelta(days=30))
    content = {
        "status": "ok" if history else "empty",
        "latest": history[0].model_dump() if history else None,
        "history": [
            row.model_dump(exclude={"body_markdown", "news_items", "duplicate_news"})
            for row in history
        ],
    }
    if date is not None:
        if date == "latest" and history:
            date = history[0].generated_at[:10]
        content["briefings"] = [
            row.model_dump() for row in history if row.generated_at[:10] == date
        ]
    if id is not None:
        content["selected"] = next(
            (row.model_dump() for row in history if row.id == id), None
        )
    return JSONResponse(content=content, headers=_NO_CACHE)
