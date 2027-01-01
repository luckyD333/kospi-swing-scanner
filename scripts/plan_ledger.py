"""마감 후 스크리너 매매 계획의 가상 원장을 정산한다. 규칙: docs/plan-ledger.md

사용:
    python scripts/plan_ledger.py --data-dir data --cache-root .cache

입력은 data/judge_history/YYYY-MM-DD.json(마감 판정)과 .cache/1D 일봉뿐이고 네트워크를 쓰지 않는다.
며칠 빠졌으면 남아 있는 판정 이력으로 그 사이를 날짜순으로 이어서 처리한다.
일봉이 늦어 새 계획의 등록 여부를 정하지 못한 날은 일봉이 들어온 뒤 그날 판정 이력부터 다시 처리한다.
"""
from __future__ import annotations

import argparse
import logging
import math
import sys
from datetime import date, datetime, timedelta
from functools import cache
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.cache.ohlcv_disk import OhlcvDiskCache
from core.dates import trading_sessions
from core.judge_data.collect import MARKET_CLOSE
from core.store import Store, StoreNotFoundError
from core.store.files import file_mtime
from core.judge_data.convert import KST
from core.plan_ledger import (
    DayBar,
    TickerBars,
    active_tickers,
    advance,
    initial_state,
    validate_state,
)

logger = logging.getLogger(__name__)

# 만기 10거래일과 연휴를 넉넉히 덮는 봉 수. 그보다 오래 묶인 거래정지 종목도 읽을 수 있게 여유를 둔다
_RECENT_BARS = 250


def load_ticker(root: Path, code: str) -> TickerBars:
    """일봉 캐시. 저장 시각이 그날 15:30 전이면 그날 봉은 미확정이라 confirmed 에서 뺀다."""
    try:
        saved = datetime.fromtimestamp(file_mtime(root / "1D" / f"{code}.parquet"), KST)
    except FileNotFoundError:
        return TickerBars({}, date.min)
    confirmed = saved.date() if saved.time() >= MARKET_CLOSE else saved.date() - timedelta(days=1)
    frame = OhlcvDiskCache(root).read(code, "1D").tail(_RECENT_BARS)
    if frame.empty:
        return TickerBars({}, date.min)
    rows = zip(frame.index, *(frame[c].tolist() for c in DayBar._fields), strict=True)
    bars = {day.date(): DayBar(*map(float, prices)) for day, *prices in rows}
    # 거래정지일은 시·고·저가가 0 으로 온다
    return TickerBars({d: b for d, b in bars.items() if all(math.isfinite(v) and v > 0 for v in b)}, confirmed)


def load_history(data_dir: Path, day: date) -> dict[str, Any] | None:
    try:
        payload = Store(data_dir, batch=True).read("judge_history", day.isoformat())
    except StoreNotFoundError:
        return None
    if payload["date"] != day.isoformat():
        raise ValueError(f"판정 이력 날짜 불일치: {day} != {payload['date']}")
    return payload


def run(day: str, data_dir: Path, cache_root: Path) -> bool:
    """정산했으면 True. 휴장일이거나 이미 처리한 날이면 False."""
    current = date.fromisoformat(day)
    store = Store(data_dir, batch=True)
    try:
        state = store.read("plan_ledger")
        validate_state(state)
    except StoreNotFoundError:
        state = initial_state(current.isoformat())
    last = date.fromisoformat(state["last_run_date"]) if state["last_run_date"] else None
    if last == current or not trading_sessions(current, current):
        return False
    if last and last > current:
        raise ValueError(f"이미 {last} 까지 정산했습니다")
    if datetime.now(KST) < datetime.combine(current, MARKET_CLOSE, KST):
        raise ValueError("마감 전 정산 불가")

    @cache
    def bars(code: str) -> TickerBars:
        return load_ticker(cache_root, code)

    def past_screen(signal_date: str) -> dict[str, Any]:
        screen = load_history(data_dir, date.fromisoformat(signal_date))
        if screen is None:
            raise FileNotFoundError(f"{signal_date} 마감 판정 이력 없음 (일봉 지연으로 미룬 계획을 처리할 수 없음)")
        return screen

    for session in trading_sessions(last + timedelta(days=1), current) if last else [current]:
        screen = load_history(data_dir, session)
        if screen is None:
            if session == current:
                raise FileNotFoundError(f"{session} 마감 판정 이력 없음 (build_judge.py --save-history 확인)")
            logger.warning("%s 마감 판정 이력 없음, 그날 계획은 원장에서 빠짐", session)
            state["missing_dates"].append(session.isoformat())
        advance(state, session.isoformat(), screen, bars, past_screen)

    late = sorted(
        code for code in {r["code"] for r in state["active"] if r["signal_date"] != current.isoformat()}
        if bars(code).confirmed < current
    )
    if late:
        logger.warning("확정 일봉이 없어 다음 실행에서 이어서 정산할 종목 %d개: %s", len(late), ", ".join(late[:10]))
    if state["unsettled"]:
        logger.warning("일봉이 들어온 뒤 등록 여부를 정할 새 계획 %d건", len(state["unsettled"]))
    validate_state(state)
    path = store.write("plan_ledger", state, indent=None, allow_nan=False)
    logger.info(
        "원장 저장: %s (진행 %d종목, 누적 청산 %d건)", path, len(active_tickers(state)), len(state["trades"]),
    )
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="스크리너 매매 계획 가상 원장 정산")
    parser.add_argument("--date", default=datetime.now(KST).date().isoformat())
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--cache-root", type=Path, default=Path(".cache"))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    print("정산 완료" if run(args.date, args.data_dir, args.cache_root) else "변경 없음")
