"""거래일 마감 후 signals.json과 일봉 캐시로 하루를 정산한다."""

import argparse
import logging
import math
import os
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.cache.ohlcv_disk import OhlcvDiskCache
from core.data_fetch import DataClient, OhlcvCache
from core.dates import is_same_trading_day, trading_days_since
from core.judge_data.collect import MARKET_CLOSE, RawCache
from core.store import Store, StoreError, StoreNotFoundError
from core.store.files import file_mtime
from core.judge_screen_file import judge_universe, load_judge_screen
from core.paper_trading import KST, account_tickers, advance, initial_state, validate_state

logger = logging.getLogger(__name__)


def load_bars(state: dict, day: str, root: Path) -> dict:
    cache = OhlcvCache(DataClient(), OhlcvDiskCache(root))
    tickers = account_tickers(state)
    closed = datetime.combine(date.fromisoformat(day), MARKET_CLOSE, KST)
    bars = {}
    for ticker in tickers:
        if file_mtime(root / "1D" / f"{ticker}.parquet") < closed.timestamp():
            raise ValueError(f"{ticker} 마감 전 저장된 일봉")
        frame = cache.read_cached(ticker)
        if not frame.empty:
            rows = frame.loc[day:day]
            if not rows.empty:
                bar = {
                    k: float(rows.iloc[-1][k]) for k in ("open", "high", "low", "close")
                }
                if all(math.isfinite(v) and v > 0 for v in bar.values()):
                    bars[ticker] = bar
                    continue
        raise ValueError(f"{day} {ticker} 확정 일봉 누락")
    return bars


def run(day: str, data_dir: Path, cache_root: Path) -> bool:
    current = date.fromisoformat(day)
    day = current.isoformat()
    store = Store(data_dir, batch=True)
    try:
        state = store.read("paper_trading")
        validate_state(state)
    except StoreNotFoundError:
        state = initial_state(day)
    last = state["last_run_date"]
    if last == day or not is_same_trading_day(current, current):
        return False
    if last and trading_days_since(date.fromisoformat(last), current) != 1:
        raise ValueError("직전 실행일의 다음 거래일만 처리할 수 있습니다")
    closed = datetime.combine(current, MARKET_CLOSE, KST)
    if datetime.now(KST) < closed:
        raise ValueError("마감 전 정산 불가")
    payload = store.read("signals")
    target = payload.get("target_date") or payload.get("generated_at", "")[:10]
    if target.replace("-", "") != day.replace("-", ""):
        raise ValueError("당일 signals.json이 필요합니다")
    muse_store = Store(Path(os.getenv("MUSE_DATA_DIR") or data_dir), batch=True)
    try:
        history = muse_store.read("muse_results")["history"]
    except StoreNotFoundError:
        history = []
    except StoreError as exc:
        # 없는 것이 정상인 선택 입력이라 조회 실패도 추천 없음으로 두고 정산을 끝낸다.
        logger.error("muse_results 조회 실패, 뮤즈 추천 없이 정산: %s", exc)
        history = []
    stock_codes = judge_universe(
        load_judge_screen(
            data_dir / "judge_screen.json", target_date=current.strftime("%Y%m%d")
        )
    )
    if history and stock_codes is None:
        logger.warning("%s 당일 판정 목록 없음, 뮤즈 추천 주문 보류", day)
    close = (
        RawCache(data_dir / "judge_cache").load("KOSPI").get(current.strftime("%Y%m%d"))
    )
    index_path = data_dir / "judge_cache/KOSPI.json"
    if close and file_mtime(index_path) < closed.timestamp():
        close = None
    if not close:
        logger.warning("%s KOSPI 지수봉 없음, 벤치마크 기록 생략", day)
    advance(
        state,
        day,
        load_bars(state, day, cache_root),
        payload["signals"],
        history,
        close,
        stock_codes,
    )
    validate_state(state)
    store.write("paper_trading", state, indent=None, allow_nan=False)
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--date", default=datetime.now(KST).date().isoformat())
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    parser.add_argument("--cache-root", type=Path, default=Path(".cache"))
    args = parser.parse_args()
    print(
        "정산 완료" if run(args.date, args.data_dir, args.cache_root) else "변경 없음"
    )
