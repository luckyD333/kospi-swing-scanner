"""장중 경량 실시간 수집: 시장 지수 + 시그널 종목 현재가만 갱신.

2분 주기 cron용. collect.py 전체 실행 없이 market_snapshot의
market_indices + tickers[x].current_price 만 갱신한다. 저장은 core.store를
거쳐 SQLite와 호환 파일에 함께 기록하고, 병합은 트랜잭션 안에서 한다.
화면 비교용 다른 사이트 공포탐욕지수(fear_greed_peers)는 1시간에 한 번 받는다.
"""
import logging
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.store import Store, StoreMalformedError, StoreNotFoundError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)

KST = ZoneInfo("Asia/Seoul")
_ROOT = Path(__file__).parent.parent
DATA_DIR = _ROOT / "data"
SIGNALS_PATH = DATA_DIR / "signals.json"
SNAPSHOT_PATH = DATA_DIR / "market_snapshot.json"


def _load_document(kind: str, data_dir: Path, compat_path: Path) -> dict:
    try:
        payload = Store(data_dir).read(kind, compat_path=compat_path)
    except (StoreNotFoundError, StoreMalformedError):
        return {}
    return payload if isinstance(payload, dict) else {}


def _load_signal_tickers() -> list[str]:
    data = _load_document("signals", SIGNALS_PATH.parent, SIGNALS_PATH)
    from core.paper_trading import account_tickers

    state = _load_document("paper_trading", DATA_DIR, DATA_DIR / "paper_trading.json")
    held = account_tickers(state) if state else set()
    return sorted(held | {s["ticker"] for s in data.get("signals", [])})


def _fetch_market_indices(today: str) -> dict[str, dict]:
    """KOSPI/KOSDAQ(index_quote) + 매크로(macro) + VIX 수집.

    공급처 설정 오류(미등록·toss)는 삼키지 않고 명시적으로 실패한다.
    """
    from core.collector import create_sources_for_kinds
    from core.collector.yfinance import fetch_vix

    sources = create_sources_for_kinds(["index_quote", "macro"])
    try:
        result: dict[str, dict] = {}
        for market, key in [("KOSPI", "kospi"), ("KOSDAQ", "kosdaq")]:
            data = sources["index_quote"].get_market_index(market, today)
            if data:
                result[key] = data
        macro = sources["macro"].get_macro_indices()
        result.update(macro)
    except Exception as e:
        logger.warning(f"시장 지수 수집 실패: {e}")
        result = {}

    vix = fetch_vix()
    if vix:
        result["vix"] = vix
    return result


def _fetch_current_prices(tickers: list[str]) -> dict[str, dict]:
    """현재가(quote 공급처)로 각 ticker 실시간 현재가·전일비 수집."""
    from core.collector import create_source

    src = create_source(kind="quote")
    result: dict[str, dict] = {}
    for ticker in tickers:
        try:
            quote = src.get_current_quote(ticker)
            if quote is None:
                continue
            result[ticker] = quote  # current_price, change_pct
        except Exception as e:
            logger.warning(f"  {ticker} 현재가 수집 실패 (skip): {e}")
    return result


def main() -> None:
    now = datetime.now(KST)
    today = now.strftime("%Y%m%d")
    logger.info(f"collect_live 시작 — {now.isoformat()}")

    indices = _fetch_market_indices(today)
    tickers = _load_signal_tickers()
    prices = _fetch_current_prices(tickers)

    def merge(snapshot: dict | None) -> dict | None:
        if not snapshot:
            return None
        # collected_at 은 받지 못한 지수에도 적용되므로 지수별 시각을 따로 남긴다. 시각이 없던 지수는 전체 수집 시각이다
        stored_indices = snapshot.setdefault("market_indices", {})
        for index in stored_indices.values():
            index.setdefault("quoted_at", snapshot.get("generated_at"))
        if indices:
            stored_indices.update({key: {**index, "quoted_at": now.isoformat()} for key, index in indices.items()})
            logger.info(f"  시장 지수 갱신: {list(indices.keys())}")

        existing_tickers = snapshot.setdefault("tickers", {})
        updated = 0
        for ticker, data in prices.items():
            if ticker in existing_tickers:
                # collected_at 은 갱신하지 않은 종목에도 적용되므로 종목별 시각을 따로 남긴다
                existing_tickers[ticker].update(data, quoted_at=now.isoformat())
                updated += 1
            # full snapshot 없는 ticker는 skip — partial entry 생성 시 TickerSnapshot 검증 실패
        logger.info(f"  현재가 갱신: {updated}/{len(tickers)}개 ({len(prices)-updated}개 full snapshot 없어 skip)")

        snapshot.setdefault("source", {})["collected_at"] = now.isoformat()
        return snapshot

    try:
        merged = Store(DATA_DIR).update(
            "market_snapshot", merge, compat_path=SNAPSHOT_PATH, indent=2,
        )
    except StoreMalformedError:
        merged = None
    if merged is None:
        logger.warning("전체 snapshot 없음, 부분 갱신 생략")
        return
    logger.info("  market_snapshot 갱신 완료")

    try:
        from core.fear_greed_peers import refresh_peers

        if refresh_peers(DATA_DIR, now):
            logger.info("  다른 사이트 공포탐욕지수 갱신 완료")
    except Exception as e:
        logger.warning(f"다른 사이트 공포탐욕지수 갱신 실패 (skip): {e}")


if __name__ == "__main__":
    main()
