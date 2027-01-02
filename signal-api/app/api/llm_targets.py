"""판정할 종목 목록. 유니버스와 화면에 나오는 종목을 합치고, delta 는 다시 판정할 종목만 사유와 함께 준다."""
from __future__ import annotations

import logging
import os
import re
import sys
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..models.llm_judgment import StoredLlmJudgment
from ..models.muse import KST
from ..services.llm_representative import result_status, status_of
from .llm_judgments import LlmJudgmentsMalformedError, has_history, load_representative, observe_expiry
from .muse_results import (
    MuseResultsMalformedError,
    _auth_error,
    _load_history,
    _results_path,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from core.judge_screen_file import load_judge_screen
from core.engine.llm_delta import HASH_BARS, change_reasons, input_hash
from core.llm_state import build_state
from core.store import Store

logger = logging.getLogger(__name__)
router = APIRouter()
_NO_STORE = {"Cache-Control": "no-store"}


def _exposed(data_dir: Path, screen: dict[str, Any], unavailable: list[str]) -> Iterator[tuple[str, str | None, str]]:
    """(코드, 종목명, 출처). 유니버스, 추천, 보유, 전략 신호를 합친다."""
    for row in (*screen["stocks"], *screen["failed"]):
        yield row["code"], row.get("name"), "universe"
    try:
        for result in _load_history(_results_path())[:1]:  # 화면에는 최신본만 나온다
            for pick in result["picks"]:
                yield pick["code"], pick["name"], "final"
    except MuseResultsMalformedError:
        unavailable.append("final")
    try:
        accounts = Store(data_dir).read("paper_trading")["accounts"]
        for account in accounts.values():
            for position in account["positions"]:
                if not re.fullmatch(r"[0-9A-Za-z]{6}", position["ticker"]):
                    raise ValueError("보유 종목 코드 형식 오류")
                yield position["ticker"], position.get("name"), "holding"
    except FileNotFoundError:
        pass
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        unavailable.append("holding")
    try:
        signals = Store(data_dir, api=True).read("signals")["signals"]
        rows = [
            (row["ticker"], row.get("name"), "strategy") for row in signals
            if row.get("signal_status") != "TARGET_REACHED"
        ]
        if not all(re.fullmatch(r"[0-9A-Za-z]{6}", code) for code, *_ in rows):
            raise ValueError("종목 코드 형식 오류")
    except FileNotFoundError:
        return
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        unavailable.append("strategy")
        return
    yield from rows


def _targets(data_dir: Path, screen: dict[str, Any], unavailable: list[str]) -> list[dict[str, Any]]:
    targets: dict[str, dict[str, Any]] = {}
    for raw_code, name, source in _exposed(data_dir, screen, unavailable):
        code = raw_code.upper()
        target = targets.setdefault(code, {"code": code, "name": None, "sources": []})
        target["name"] = target["name"] or name
        if source not in target["sources"]:
            target["sources"].append(source)
    return list(targets.values())


def _reasons(code: str, state: dict[str, Any], digest: str, judged: StoredLlmJudgment | None, now: datetime) -> list[str]:
    if judged is None:
        return ["missing" if has_history(code) else "new_member"]
    reasons = change_reasons(
        state, digest, judged.judgment.state, judged.judgment.input_hash,
        judged_at=datetime.fromisoformat(judged.judgment.judged_at),
    )
    # 변동이 사라진 뒤에도 다시 판정할 때까지 delta 목록에 남긴다.
    if {"price_move_2pct", "new_news", "new_disclosure"}.intersection(reasons):
        judged, = observe_expiry(code, [judged], now, state)
    elif status_of(judged, now) in ("expired", "delayed"):
        reasons.append("expired")
    if judged.unreviewed_disclosures:
        # 캐시에서 공시가 사라져도 미검토 집합이 남아 있으면 재판정 대상이다.
        reasons.append("disclosure_unreviewed")
    if result_status(judged) == "invalid":
        reasons.append("retry")
    return reasons


# 종목마다 일봉 캐시를 읽는다. event loop 를 막지 않도록 sync 함수로 둔다.
@router.get("/llm-judgments/targets")
def get_llm_targets(request: Request, mode: str = "full") -> JSONResponse:
    error = _auth_error(request)
    if error is not None:
        return error
    if mode not in ("full", "delta"):
        return JSONResponse(status_code=422, content={"error": "invalid_mode"}, headers=_NO_STORE)
    data_dir = Path(os.getenv("SIGNAL_API_DATA_DIR", "data"))
    cache_root = Path(os.getenv("SIGNAL_API_CACHE_ROOT") or data_dir.parent / ".cache")
    now = datetime.now(KST)
    screen = load_judge_screen(data_dir / "judge_screen.json", api=True)
    if screen is None:
        # 일부 종목만 주면 유니버스가 줄어든 것으로 읽힌다
        return JSONResponse(status_code=503, content={"error": "stock_universe_unavailable"}, headers=_NO_STORE)

    unavailable_sources: list[str] = []
    unavailable: list[str] = []
    targets = []
    for target in _targets(data_dir, screen, unavailable_sources):
        code = target["code"]
        try:
            judged = load_representative(code)
            # 진행 중인 봉이 붙어도 해시에 쓸 확정 봉 수가 줄지 않게 1개 더 읽는다
            state = build_state(code, now, data_dir=data_dir, cache_root=cache_root, candles=HASH_BARS + 1)
            digest = input_hash(state)
            reasons = _reasons(code, state, digest, judged, now)
        except LlmJudgmentsMalformedError:
            logger.warning("판정 이력 손상: %s", code)
            unavailable.append(code)  # 판정해도 저장할 수 없다
            continue
        if mode == "full" or reasons:
            targets.append({**target, "reasons": reasons, "input_hash": digest})
    return JSONResponse(content={
        "mode": mode, "generated_at": now.isoformat(timespec="seconds"),
        "universe_generated_at": screen.get("generated_at"),
        "count": len(targets), "targets": targets,
        "unavailable": unavailable, "unavailable_sources": unavailable_sources,
    }, headers=_NO_STORE)
