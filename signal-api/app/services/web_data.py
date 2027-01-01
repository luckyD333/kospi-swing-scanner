"""web 필터·정렬 API가 읽는 저장 문서와 LLM 요약 로더."""
from __future__ import annotations

import logging
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from core.store import Store, StoreNotFoundError

from ..models.muse import KST
from ..public_prices import public_muse, public_screen
from .external_auth import data_dir
from .join import compute_scan_freshness_warning, overlay_signals_list

logger = logging.getLogger(__name__)


def read_doc(kind: str) -> dict[str, Any] | None:
    try:
        body = Store(data_dir(), api=True).read(kind)
    except (StoreNotFoundError, OSError, ValueError):
        return None
    return body if isinstance(body, dict) else None


def signals_body() -> dict[str, Any] | None:
    """홈이 받는 /api/signals 와 같은 overlay·신선도 경고를 적용한 본문."""
    raw = read_doc("signals")
    if raw is None:
        return None
    market = read_doc("market_snapshot") or {}
    tickers = market.get("tickers") if isinstance(market.get("tickers"), dict) else {}
    body = overlay_signals_list(raw, tickers) if tickers else dict(raw)
    body["scan_freshness_warning"] = compute_scan_freshness_warning(raw.get("generated_at"))
    return body


def muse_body() -> dict[str, Any] | None:
    """최신 AI 추천. 배치 문서와 폴더가 다를 수 있어 /api/muse-results 와 같은 경로에서 읽는다."""
    from ..api.muse_results import _results_path

    path = _results_path()
    try:
        history = Store(path.parent).read("muse_results", compat_path=path).get("history") or []
    except (StoreNotFoundError, OSError, ValueError):
        return {"latest": None}
    return {"latest": public_muse(history[0]) if history else None}


def screen_body() -> dict[str, Any] | None:
    raw = read_doc("judge_screen")
    if raw is None:
        return None
    try:
        return {**public_screen(raw), "status": "ok"}
    except (KeyError, TypeError, ValueError):
        return None


def llm_summaries(codes: list[str]) -> dict[str, dict[str, Any]]:
    """최종 값 요약. /api/llm-judgments/summary 와 같은 함수를 쓴다."""
    from ..api.llm_judgments import summaries

    judgments, _ = summaries(list(dict.fromkeys(c.upper() for c in codes)), datetime.now(KST))
    return {row["code"]: row for row in judgments}
