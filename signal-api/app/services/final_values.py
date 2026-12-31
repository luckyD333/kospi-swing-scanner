"""signal-api 가 시작할 때 최종 값이 한 번도 없던 종목을 기존 대표 판정과 최신 AI 추천으로 채운다."""
from __future__ import annotations

import logging
import re
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from core.store import Store, connect, transaction
from core.store.ticker_values import (
    Recommendation,
    TickerValues,
    fill_values,
    load_values,
    with_judgment,
    with_recommendation,
)

from ..api.llm_judgments import LlmJudgmentsMalformedError, load_representative
from ..api.muse_results import _load_history, _results_path, recommendations
from .llm_representative import judgment_values

logger = logging.getLogger(__name__)


def _merged(judgment: TickerValues | None, rec: Recommendation | None) -> TickerValues | None:
    """받은 순서 대신 판정 시각과 추천 생성 시각의 순서로 반영한다."""
    if rec is None:
        return judgment
    if judgment is None or judgment.judged_at <= rec.judged_at:
        return with_recommendation(judgment, rec, rec.judged_at)
    return with_judgment(with_recommendation(None, rec, rec.judged_at), judgment)


def _fill() -> None:
    path = _results_path()
    store = Store(path.parent)
    recs = next((recommendations(result) for result in _load_history(path)[:1]), {})
    judged = {code for code in store.list_keys("llm_judgments") if re.fullmatch(r"[0-9A-Z]{6}", code)}
    missing = {}
    for code in sorted((judged | recs.keys()) - load_values(store.db_path).keys()):
        try:
            row = load_representative(code)
        except LlmJudgmentsMalformedError:
            logger.warning("판정 이력 손상, 최종 값을 채우지 않음: %s", code)
            continue
        if values := _merged(judgment_values(row) if row else None, recs.get(code)):
            missing[code] = values
    if not missing:
        return
    with closing(connect(store.db_path)) as conn, transaction(conn):
        for code, values in missing.items():
            fill_values(conn, code, values)  # 그 사이 다른 프로세스가 넣은 값은 그대로 둔다
    logger.info("최종 값 %d종목 채움", len(missing))


def fill_missing() -> None:
    """실패해도 API 는 시작한다. 채우지 못한 종목은 다음 시작 때 다시 채운다."""
    try:
        _fill()
    except Exception:
        logger.exception("최종 값 채우기 실패")
