"""종목 목록과 상세: 저장된 판정, 종목 정보, 최종 값을 합친다. 공개 응답이라 허용한 항목만 담는다."""
from __future__ import annotations

import os
import sys
from collections.abc import Collection, Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from core.store import Store, StoreNotFoundError, db_path
from core.store.ticker_info import read_ticker_list
from core.llm_state import quote_snapshot
from core.store.ticker_values import read_values

from ..models.muse import KST
from ..public_text import forbidden
from .external_auth import data_dir
from .external_data import _num, ticker_info
from .web_data import llm_summaries, screen_with_scan

_SUMMARY = ("score", "verdict", "stage", "stage_name", "base_date")


def values_db() -> Path:
    """최종 값과 뉴스의 DB. LLM 판정, AI 추천과 같은 폴더를 쓴다."""
    return db_path(base_dir=os.getenv("MUSE_DATA_DIR") or data_dir())


def public_final(values: dict[str, Any]) -> dict[str, Any]:
    """저장된 값 그대로 준다. 지금 규칙으로 공개할 수 없는 근거만 비운다."""
    return {**values, "reason": None} if forbidden(values["reason"]) else values


def _final_values(codes: Iterable[str]) -> dict[str, dict[str, Any]]:
    """LLM 판정의 조기 만료를 화면용 조회와 같은 함수로 확인해 저장한 뒤의 최종 값."""
    codes = list(codes)
    llm_summaries(codes)
    # 만료 시각이 확인한 시각으로 저장되므로 지금 시각은 그 뒤에 구한다.
    return read_values(values_db(), datetime.now(KST), codes)


def _read(kind: str) -> dict[str, Any]:
    """배치가 아직 돌지 않았으면 빈 dict. 저장된 문서가 손상됐으면 예외를 그대로 낸다."""
    try:
        return Store(data_dir(), api=True).read(kind)
    except StoreNotFoundError:
        return {}


def _signal(code: str) -> dict[str, Any] | None:
    return next((row for row in _read("signals").get("signals") or [] if row["ticker"].upper() == code), None)


class _Universe:
    """최신 판정의 종목과 실패 목록, 수집한 ETF 목록."""

    def __init__(self) -> None:
        screen = _read("judge_screen")
        self.generated_at = screen.get("generated_at")
        self.judged = {row["code"].upper(): row for row in screen.get("stocks") or []}
        self.rows = {
            row["code"].upper(): {"name": row.get("name"), "market": row.get("market"), "type": "stock"}
            for key in ("stocks", "failed") for row in screen.get(key) or []
        }
        for row in read_ticker_list(db_path(base_dir=data_dir())):
            if row["type"] == "etf":
                self.rows.setdefault(row["code"].upper(), row)
        self.tickers = _read("market_snapshot").get("tickers") or {}

    def item(self, code: str, row: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
        judged, ticker = self.judged.get(code), self.tickers.get(code) or {}
        price, change = (
            (judged.get("price"), judged.get("pct_change")) if judged
            else (ticker.get("current_price"), ticker.get("change_pct"))
        )
        return {
            "code": code,
            "name": row.get("name") or ticker.get("name") or None,
            "market": row.get("market"),
            "type": row.get("type"),
            "price": _num(price) or None,  # 시세를 받지 못한 종목은 0 으로 저장돼 있다
            "pct_change": _num(change) if price else None,
            "judgment": judged and {key: judged.get(key) for key in _SUMMARY},
            "final": public_final(values),
        }


def list_stocks(
    type_: str | None = None, codes: Collection[str] | None = None, *, ai_pass: bool | None = None,
    min_confidence: float | None = None, sort: str | None = None, descending: bool = True,
) -> dict[str, Any]:
    universe = _Universe()
    rows = {
        code: row for code, row in universe.rows.items()
        if (type_ is None or row["type"] == type_) and (codes is None or code in codes)
    }
    values = _final_values(rows)
    items = [universe.item(code, row, values[code]) for code, row in rows.items()]
    if ai_pass is not None:
        items = [item for item in items
                 if (item["final"]["passed"] is True and not item["final"]["expired"]) is ai_pass]
    if min_confidence is not None:
        items = [item for item in items
                 if item["final"]["confidence"] is not None and item["final"]["confidence"] >= min_confidence]
    if sort == "confidence":
        def order(item: dict[str, Any]) -> tuple[bool, float]:
            confidence = item["final"]["confidence"]
            return confidence is None, (confidence or 0) * (-1 if descending else 1)

        items.sort(key=order)
    return {"generated_at": universe.generated_at, "total": len(items), "items": items}


def stock_detail(code: str, view: str | None = None) -> dict[str, Any] | None:
    """목록에 있거나, 공개된 신호가 있거나, 최종 값이 있는 종목만 준다. 시세만 있는 종목은 보유 종목일 수 있다."""
    universe, values = _Universe(), _final_values([code])[code]
    row = universe.rows.get(code)
    if row is None:
        signal = _signal(code)
        if signal is None and not values["version"]:
            return None
        product = (signal or {}).get("product_type")
        type_ = product and ("etf" if product == "ETF" else "stock")
        row = {"name": (signal or {}).get("name"), "type": type_}
    judged = universe.judged.get(code)
    detail = {
        **universe.item(code, row, values),
        "generated_at": universe.generated_at,
        "info": ticker_info(universe.tickers.get(code) or {}),
        "judgment": judged and screen_with_scan({
            "generated_at": universe.generated_at or "", "algorithms": [], "stocks": [judged],
        })["stocks"][0],
    }
    if view == "detail":
        # 상세 헤더의 단일 시세. 목록용 price/pct_change 와 섞지 않는다.
        detail["quoteSnapshot"] = quote_snapshot(code, datetime.now(KST), data_dir=data_dir())
    return detail
