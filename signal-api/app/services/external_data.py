"""외부 서비스용 종목 조회: 배치가 저장한 데이터만 읽고 외부를 호출하지 않는다.

보유·평단·잔고·투표 수와 수식 계획 가격은 어떤 응답에도 넣지 않는다
(허용 필드만 골라 담는다).
"""
from __future__ import annotations

import math
import os
import re
import sys
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from core.judge_data.collect import RawCache
from core.judge_data.convert import parse_finance
from core.llm_state import build_state
from core.store import Store, StoreNotFoundError
from core.store.files import read_parquet_file

from ..models.muse import KST
from .external_auth import data_dir

_TICKER = re.compile(r"^[0-9A-Za-z]{6}$")


def _read(kind: str) -> dict[str, Any]:
    try:
        body = Store(data_dir(), api=True).read(kind)
    except (StoreNotFoundError, OSError, ValueError):
        return {}
    return body if isinstance(body, dict) else {}


def _num(value: Any) -> float | int | None:
    return value if isinstance(value, (int, float)) and math.isfinite(value) else None


def _screen_stocks() -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    body = _read("judge_screen")
    stocks = {}
    for row in body.get("stocks") or []:
        if isinstance(row, dict) and row.get("code"):
            stocks[str(row["code"]).upper()] = row
    return body, stocks


def _market_tickers() -> dict[str, dict[str, Any]]:
    tickers = _read("market_snapshot").get("tickers")
    return tickers if isinstance(tickers, dict) else {}


def _summary(code: str, stock: dict[str, Any] | None, ticker_row: dict[str, Any] | None) -> dict[str, Any]:
    stock = stock or {}
    ticker_row = ticker_row or {}
    return {
        "ticker": code,
        "name": stock.get("name") or ticker_row.get("name"),
        "market": stock.get("market") or ticker_row.get("market"),
        "price": _num(stock.get("price")) if stock else _num(ticker_row.get("current_price")),
        "pct_change": _num(stock.get("pct_change")) if stock else _num(ticker_row.get("change_pct")),
        "score": _num(stock.get("score")),
        "stage": stock.get("stage"),
        "stage_name": stock.get("stage_name"),
        "verdict": stock.get("verdict"),
    }


def list_stocks(
    *, market: str | None = None, q: str | None = None, limit: int = 100, offset: int = 0,
) -> dict[str, Any]:
    screen, stocks = _screen_stocks()
    tickers = _market_tickers()
    codes = list(stocks) + [code for code in tickers if code.upper() not in stocks]
    items = []
    for code in codes:
        code = code.upper()
        item = _summary(code, stocks.get(code), tickers.get(code))
        if market and str(item["market"] or "").upper() != market.upper():
            continue
        if q and q.lower() not in code.lower() and q not in str(item["name"] or ""):
            continue
        items.append(item)
    return {
        "generated_at": screen.get("generated_at"),
        "total": len(items),
        "items": items[offset:offset + limit],
    }


def ticker_info(row: dict[str, Any]) -> dict[str, Any]:
    """시장 스냅샷의 한 종목에서 공개하는 재무, 수급, 거래량, 시가총액."""
    fundamentals = row.get("fundamentals") or {}
    flow = row.get("flow") or {}
    return {
        "fundamentals": {
            key: _num(fundamentals.get(key))
            for key in ("per", "pbr", "eps", "dividend_yield_pct", "high_52w", "low_52w")
        },
        "flow": {"foreign_ratio_pct": _num(flow.get("foreign_ratio_pct"))},
        "volume": _num(row.get("volume")),
        "market_cap_krw": _num(row.get("market_cap_krw")),
    }


def stock_detail(code: str) -> dict[str, Any] | None:
    code = code.upper()
    screen, stocks = _screen_stocks()
    tickers = _market_tickers()
    stock, ticker_row = stocks.get(code), tickers.get(code)
    signals = [
        row for row in _read("signals").get("signals") or []
        if isinstance(row, dict) and str(row.get("ticker", "")).upper() == code
    ]
    if stock is None and ticker_row is None and not signals:
        return None
    detail = _summary(code, stock, ticker_row)
    detail["generated_at"] = screen.get("generated_at")
    if stock:
        votes = stock.get("votes24") if isinstance(stock.get("votes24"), dict) else {}
        masters = stock.get("masters") if isinstance(stock.get("masters"), dict) else {}
        detail["judgment"] = {
            "score": _num(stock.get("score")),
            "stage": stock.get("stage"),
            "stage_name": stock.get("stage_name"),
            "verdict": stock.get("verdict"),
            "matched": stock.get("matched") or [],
            "unknown": stock.get("unknown") or [],
            "exclusions": stock.get("exclusions") or [],
            "trade_allowed": (stock.get("plan") or {}).get("trade_allowed")
            if isinstance(stock.get("plan"), dict) else None,
            # 투표 수는 빼고 매수 우세 여부와 대표 의견만 준다.
            "buy_dominant": (
                votes["buy"] > votes["sell"]
                if isinstance(votes.get("buy"), int) and isinstance(votes.get("sell"), int)
                else votes.get("buy_dominant")
            ),
            "masters_representative": masters.get("representative"),
            "base_date": stock.get("base_date"),
        }
    if ticker_row:
        detail.update(ticker_info(ticker_row))
    detail["signals"] = [
        {
            "strategy_id": (row.get("strategy") or {}).get("id"),
            "timeframe": (row.get("strategy") or {}).get("timeframe"),
            "signal_status": row.get("signal_status"),
            "score": _num((row.get("ranking") or {}).get("score")),
            "rank": (row.get("ranking") or {}).get("rank"),
        }
        for row in signals
    ]
    return detail


def _cache_root() -> Path:
    return Path(os.getenv("SIGNAL_API_CACHE_ROOT") or data_dir().parent / ".cache")


def candles(
    code: str, *, timeframe: str = "1D", limit: int = 120,
    start: str | None = None, end: str | None = None,
) -> dict[str, Any]:
    """저장된 parquet 봉만 돌려준다. 없으면 빈 목록과 사유를 준다."""
    code = code.upper()
    path = _cache_root() / timeframe / f"{code}.parquet"
    if not path.exists():
        return {"ticker": code, "timeframe": timeframe, "bars": [], "missing": "저장된 봉 없음"}
    frame = read_parquet_file(path)
    bars = []
    for index, row in frame.iterrows():
        stamp = index.to_pydatetime() if hasattr(index, "to_pydatetime") else index
        day = stamp.date().isoformat() if hasattr(stamp, "date") else str(stamp)[:10]
        if start and day < start:
            continue
        if end and day > end:
            continue
        bar: dict[str, Any] = {"date": day}
        if timeframe != "1D":
            bar["start"] = stamp.replace(tzinfo=KST).isoformat() if hasattr(stamp, "replace") else str(stamp)
        for column in ("open", "high", "low", "close", "volume"):
            if column in frame.columns:
                bar[column] = _num(row[column])
        bars.append(bar)
    return {"ticker": code, "timeframe": timeframe, "bars": bars[-limit:]}


def stock_inputs(code: str) -> dict[str, Any]:
    """수급·재무·뉴스·공시 추가 입력. 저장된 판정 캐시만 읽는다."""
    code = code.upper()
    now = datetime.now(KST)
    state = build_state(code, now, data_dir=data_dir(), cache_root=_cache_root())
    stock = state.get("stock") or {}
    stored = RawCache(data_dir() / "judge_cache").load(code)

    def raw(item: str) -> Any:
        entry = stored.get(item)
        return entry.get("data") if isinstance(entry, dict) else None

    finance = parse_finance(raw("integration"), raw("finance_annual"), raw("finance_quarter"))
    return {
        "ticker": code,
        "generated_at": state.get("generated_at"),
        "flow": stock.get("flow"),
        "financials": asdict(finance),
        "news": stock.get("news") or [],
        "disclosures": stock.get("disclosures") or [],
        "trading_value": stock.get("trading_value"),
        "missing": [
            row for row in state.get("missing") or []
            if str(row.get("field", "")).startswith(("stock.flow", "stock.news", "stock.disclosures"))
        ],
    }
