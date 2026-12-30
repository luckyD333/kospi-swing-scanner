import logging
import math
import os
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from ..public_prices import public_signal
from ..services.signal_loader import SignalLoader
from ..services.market_loader import MarketLoader
from ..services.join import (
    aggregate_entries_for_ticker,
    compute_scan_freshness_warning,
    overlay_signals_list,
)

logger = logging.getLogger(__name__)
router = APIRouter()

_DATA_DIR = Path(os.getenv("SIGNAL_API_DATA_DIR", "data"))
_DATA_PATH = _DATA_DIR / "signals.json"
_MARKET_PATH = _DATA_DIR / "market_snapshot.json"
_loader = SignalLoader(_DATA_PATH)
_market_loader = MarketLoader(_MARKET_PATH)


def _load_or_raise():
    try:
        return _loader.load()
    except FileNotFoundError:
        raise HTTPException(
            status_code=503,
            detail={
                "error": "signals_not_generated",
                "hint": (
                    "Run Job B: python cli.py --strategy all --cache-root .cache "
                    "--output-dir data --format signals_ui"
                ),
            },
            headers={"Retry-After": "3600"},
        )
    except ValueError as e:
        msg = str(e)
        if "malformed" in msg:
            logger.error("signals.json 손상: %s", e)
            raise HTTPException(503, detail={"error": "signals_malformed"})
        logger.error("signals.json 스키마 불일치: %s", e)
        raise HTTPException(503, detail={"error": "signals_schema_invalid"})


@router.get("/health")
async def health():
    return {"status": "ok"}


@router.get("/signals")
async def get_signals(strategy: str | None = None):
    """
    Query parameter:
      - strategy: 전략 id 필터 (예: "all" → strategy.id=="all" entry 만 반환).
        대소문자 무시. None 이면 전체.
    """
    loaded = _load_or_raise()
    market = _market_loader.load()
    tickers = market.tickers if market else {}
    body = overlay_signals_list(loaded.raw, tickers) if tickers else dict(loaded.raw)
    # Task 8: schema_version 필드 추가 (카탈로그는 2.0으로 고정)
    body["schema_version"] = "2.0"
    # scan_freshness_warning: cron miss 등으로 generated_at 이 STALE 임계 초과 시 true
    body["scan_freshness_warning"] = compute_scan_freshness_warning(loaded.raw.get("generated_at"))
    if market and market.regime:
        body["market_regime"] = market.regime
    if market and market.breadth:
        body["market_breadth"] = market.breadth
    if market and market.axes:
        body["market_axes"] = market.axes
    # 스캔 사이에 collect_live가 복구한 WTI도 즉시 노출한다.
    wti = market.indices.get("wti") if market and isinstance(market.indices, dict) else None
    if isinstance(wti, dict):
        price, change = wti.get("value"), wti.get("change_pct")
        if all(type(v) in (int, float) and math.isfinite(v) for v in (price, change)):
            body["market_indices"] = {
                **(body.get("market_indices") or {}),
                "wti": {
                    "label": "WTI", "value_display": f"${price:.2f}",
                    "change_display": f"{change:+.2f}%" if change else "0.00%",
                    "direction": "up" if change > 0 else "down" if change < 0 else "flat",
                },
            }
    if market and market.fear_greed:
        body["fear_greed"] = market.fear_greed
    if market and market.v_kospi:
        body["v_kospi"] = market.v_kospi
    if market and market.market_phase:
        body["market_phase"] = market.market_phase
    if strategy:
        target = strategy.lower()
        body = {
            **body,
            "signals": [
                s for s in body.get("signals", [])
                if ((s.get("strategy") or {}).get("id", "")).lower() == target
            ],
        }
    body["signals"] = [public_signal(s) for s in body.get("signals", [])]
    return JSONResponse(content=body, headers={"Cache-Control": "no-cache"})


@router.get("/signals/{ticker}")
async def get_signal(ticker: str):
    loaded = _load_or_raise()
    entries = loaded.entries_by_ticker.get(ticker)
    if not entries:
        raise HTTPException(404, detail={"error": "ticker_not_found", "ticker": ticker})
    # Task 8: multi-strategy aggregate 응답 (schema_version 2.0)
    market = _market_loader.load()
    snapshot_ticker = market.tickers.get(ticker) if market else None
    body = aggregate_entries_for_ticker(
        entries, ticker, snapshot_ticker,
        generated_at=loaded.raw.get("generated_at"),
    )
    return JSONResponse(content=public_signal(body), headers={"Cache-Control": "no-cache"})
