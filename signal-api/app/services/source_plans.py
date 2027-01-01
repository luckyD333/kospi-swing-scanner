"""종목을 고른 출처가 계산한 진입가, 손절가, 목표가. 최종 가격이 없는 종목의 화면 표시에만 쓴다."""
from __future__ import annotations

import logging
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from core.store.ticker_values import whole_prices

from .web_data import read_doc

logger = logging.getLogger(__name__)


def _picks() -> list[dict[str, Any]]:
    from ..api.muse_results import MuseResultsMalformedError, _load_history, _results_path

    try:
        return [pick for result in _load_history(_results_path())[:1] for pick in result["picks"]]
    except MuseResultsMalformedError:
        logger.warning("추천 이력 손상, 추천 가격을 쓰지 않음")
        return []


def _signals() -> list[dict[str, Any]]:
    """홈의 대표 신호와 같이 진행 중인 신호를 먼저, 그 안에서는 순위가 높은 신호를 먼저 본다."""
    def order(row: dict[str, Any]) -> tuple[bool, float]:
        rank = (row.get("ranking") or {}).get("rank")
        return row.get("signal_status", "VALID") != "VALID", float("inf") if rank is None else rank

    return sorted((read_doc("signals") or {}).get("signals") or [], key=order)


def _candidates() -> Iterator[tuple[str, str, dict[str, Any], str]]:
    """(코드, 출처, 계획, 목표가 이름). 앞의 출처가 우선한다."""
    for pick in _picks():
        yield pick["code"], "recommendation", pick, "target"
    for row in _signals():
        yield row["ticker"], "strategy", row.get("trade_plan") or {}, "target_1"
    for stock in (read_doc("judge_screen") or {}).get("stocks") or []:
        yield stock["code"], "screener", stock.get("plan") or {}, "target"


def source_plans() -> dict[str, dict[str, Any]]:
    """대문자 종목 코드별 {stop, entry, target, price_source}. 세 가격은 항상 같은 출처의 값이다."""
    plans: dict[str, dict[str, Any]] = {}
    for code, source, plan, target in _candidates():
        if code.upper() not in plans and (
            prices := whole_prices(plan.get("stop"), plan.get("entry"), plan.get(target))
        ):
            plans[code.upper()] = {**prices, "price_source": source}
    return plans
