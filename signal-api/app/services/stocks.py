"""종목 목록과 상세: 저장된 판정, 종목 정보, 최종 값을 합친다. 공개 응답이라 허용한 항목만 담는다."""
from __future__ import annotations

import os
import re
import sys
from collections.abc import Collection, Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from core.judge_data.collect import RawCache
from core.judge_data.convert import (
    BAD_KEYWORDS,
    GOOD_KEYWORDS,
    NOT_BAD_KEYWORDS,
    disclosure_importance,
    parse_trend,
)
from core.llm_state import quote_snapshot
from core.store import Store, StoreNotFoundError, db_path
from core.store.ticker_info import read_ticker_list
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
    return _final_values_and_summaries(codes)[0]


def _final_values_and_summaries(
    codes: Iterable[str],
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """최종 값과, 같은 관측에서 얻은 LLM 요약(보류·유효 사실). 관측을 반복하지 않는다."""
    codes = list(codes)
    summaries = llm_summaries(codes)
    # 만료 시각이 확인한 시각으로 저장되므로 지금 시각은 그 뒤에 구한다.
    return read_values(values_db(), datetime.now(KST), codes), summaries


def _read(kind: str) -> dict[str, Any]:
    """배치가 아직 돌지 않았으면 빈 dict. 저장된 문서가 손상됐으면 예외를 그대로 낸다."""
    try:
        return Store(data_dir(), api=True).read(kind)
    except StoreNotFoundError:
        return {}


def _signal(code: str) -> dict[str, Any] | None:
    return next((row for row in _read("signals").get("signals") or [] if row["ticker"].upper() == code), None)


class _Universe:
    """최신 판정의 종목과 실패 목록, 수집한 ETF 목록. 조건 정의 77개도 보존한다."""

    def __init__(self) -> None:
        screen = _read("judge_screen")
        self.generated_at = screen.get("generated_at")
        # 상세 선별이 실제 조건 정의를 쓰도록 algorithms 를 버리지 않는다.
        self.algorithms = screen.get("algorithms") or []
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


def _resolve_row(universe: _Universe, code: str, values: dict[str, Any]) -> dict[str, Any] | None:
    """공개 대상 행. 목록·공개 신호·최종 값 중 하나라도 있어야 한다."""
    row = universe.rows.get(code)
    if row is not None:
        return row
    signal = _signal(code)
    if signal is None and not values["version"]:
        return None
    product = (signal or {}).get("product_type")
    type_ = product and ("etf" if product == "ETF" else "stock")
    return {"name": (signal or {}).get("name"), "type": type_}


def stock_exists(code: str) -> bool:
    """공개 대상 존재 확인만 한다. 상세 조립·찬반 선별은 실행하지 않는다.

    PATCH 의 기존 조기 만료 관측은 _final_values 안의 llm_summaries 가 그대로 수행한다.
    """
    universe = _Universe()
    values = _final_values([code])[code]
    return _resolve_row(universe, code, values) is not None


# -- Bulls/Bears 서버 규칙 선별 -------------------------------------------------
# 실제 조건 정의 80개·수급·저장 공시/뉴스·대표 판정 보류 사실만 입력으로 쓴다.
# AI 생성 문장은 규칙 근거로 쓰지 않고, unknown·확인되지 않은 자료는 제외한다.

def _signed(value: float) -> str:
    return f"{value:+,.0f}주"


def _flow_totals(stock: dict[str, Any], stored_flow: list[dict[str, Any]] | None) -> tuple[float | None, float | None]:
    """외국인·기관 5일 합계. 실측 metrics 우선, 없으면 저장 수급 5일치가 모두 있을 때만 합산한다."""
    metrics = stock.get("metrics") or {}
    foreign, organ = _num(metrics.get("foreign5")), _num(metrics.get("organ5"))
    if foreign is not None or organ is not None:
        return foreign, organ
    rows = sorted(stored_flow or [], key=lambda r: str(r.get("date")), reverse=True)[:5]
    if len(rows) < 5:
        return None, None
    totals = []
    for key in ("foreign", "institution"):
        values = [_num(row.get(key)) for row in rows]
        totals.append(sum(values) if all(v is not None for v in values) else None)
    return totals[0], totals[1]


def select_bulls_bears(
    stock: dict[str, Any] | None,
    algorithms: list[dict[str, Any]],
    *,
    summary: dict[str, Any] | None = None,
    stored_flow: list[dict[str, Any]] | None = None,
    disclosures: list[str] | None = None,
    news: list[str] | None = None,
) -> tuple[list[str], list[str]]:
    """우선순위대로 각 방향 최대 3개. 같은 사실은 한 번만, 정의 순서로 동순위를 정렬한다."""
    stock = stock or {}
    matched = set(stock.get("matched") or [])
    unknown = set(stock.get("unknown") or [])
    metrics = stock.get("metrics") or {}
    foreign, organ = _flow_totals(stock, stored_flow)
    bulls: list[tuple[int, int, str, str]] = []
    bears: list[tuple[int, int, str, str]] = []

    def add(target: list, priority: int, order: int, key: str, text: str) -> None:
        if text and not forbidden(text):
            target.append((priority, order, key, text))

    for order, algorithm in enumerate(algorithms):
        condition_id = str(algorithm.get("id") or "")
        name = str(algorithm.get("name") or condition_id)
        core = bool(algorithm.get("isCore"))
        axis = algorithm.get("axis")
        if condition_id in matched:
            if core:
                add(bulls, 1, order, f"core:{condition_id}", f"필수 조건 충족 · {name}")
            elif axis in ("trend", "momentum"):
                label = "추세" if axis == "trend" else "모멘텀"
                add(bulls, 4, order, f"cond:{condition_id}", f"{label} 조건 충족 · {name}")
        elif core and condition_id not in unknown and algorithm.get("computable", True):
            add(bears, 3, order, f"core-miss:{condition_id}", f"필수 조건 미충족 · {name}")

    if foreign is not None and organ is not None:
        if foreign > 0 and organ > 0:
            add(bulls, 2, 0, "flow:both-buy",
                f"외국인·기관 5일 동반 순매수 · 외국인 {_signed(foreign)} · 기관 {_signed(organ)}")
        elif foreign < 0 and organ < 0:
            add(bears, 4, 0, "flow:both-sell",
                f"외국인·기관 5일 동반 순매도 · 외국인 {_signed(foreign)} · 기관 {_signed(organ)}")
        elif foreign < 0 or organ < 0:
            who, value = ("외국인", foreign) if foreign < 0 else ("기관", organ)
            add(bears, 5, 1, "flow:one-sell", f"{who} 5일 순매도 · {_signed(value)}")

    order = 0
    for combo, parts in (stock.get("core_parts") or {}).items():
        for part in parts or []:
            if isinstance(part, dict) and part.get("ok") is True:
                add(bulls, 3, order, f"part:{combo}:{part.get('label')}",
                    f"핵심 부품 충족 · {part.get('label')}")
            order += 1
    for item in stock.get("checklist") or []:
        if isinstance(item, dict) and item.get("ok") is True:
            add(bulls, 3, order, f"check:{item.get('label')}", f"체크리스트 충족 · {item.get('label')}")
        order += 1

    plan = stock.get("plan") or {}
    seen_reasons: set[str] = set()
    for index, reason in enumerate(plan.get("block_reasons") or []):
        text = re.sub(r"^제외 조건:\s*", "", str(reason)).strip()
        if text and text not in seen_reasons:
            seen_reasons.add(text)
            add(bears, 1, index, f"block:{text}", f"차단 사유 · {text}")
    for index, reason in enumerate(stock.get("exclusions") or []):
        text = str(reason).strip()
        if text and text not in seen_reasons:
            seen_reasons.add(text)
            add(bears, 1, 100 + index, f"exclude:{text}", f"제외 사유 · {text}")

    if summary and summary.get("held"):
        # 중요 공시 자체를 악재로 단정하지 않는다. 미검토 사실만 근거로 둔다.
        add(bears, 2, 0, "disclosure:held", "신규 중요 공시 미검토 · 재판정 전 계획 보류")
    for index, title in enumerate(disclosures or []):
        if any(k in title for k in BAD_KEYWORDS) and not any(k in title for k in NOT_BAD_KEYWORDS):
            add(bears, 2, 1 + index, f"disclosure:bad:{title}", f"악재 공시 · {title}")
        elif disclosure_importance(title) == "자기주식" and any(
                k in title for k in ("취득", "소각")):
            add(bulls, 5, index, f"disclosure:treasury:{title}", f"자기주식 공시 · {title}")
    for index, title in enumerate(news or []):
        if any(k in title for k in GOOD_KEYWORDS):
            add(bulls, 5, 100 + index, f"news:good:{title}", f"긍정 뉴스 · {title}")

    rsi = _num(metrics.get("rsi"))
    if rsi is not None and rsi >= 70 and not any("과열" in text for _, _, _, text in bears):
        add(bears, 4, 2, "risk:rsi", f"RSI {rsi:.1f} 과열 구간")
    if stock.get("stage") == 5 and not any("과열" in text for _, _, _, text in bears):
        add(bears, 4, 3, "risk:stage", "과열 단계 · 신규 진입 금지 구간")
    close, ma20 = _num(metrics.get("close")), _num(metrics.get("ma20"))
    if close is not None and ma20 is not None and close < ma20:
        add(bears, 5, 2, "trend:below-ma20",
            f"종가 {close:,.0f}원이 20일선 {ma20:,.0f}원 아래")

    def pick(candidates: list[tuple[int, int, str, str]]) -> list[str]:
        picked, keys, texts = [], set(), set()
        for _, _, key, text in sorted(candidates):
            if key in keys or text in texts:
                continue
            keys.add(key)
            texts.add(text)
            picked.append(text)
            if len(picked) == 3:
                break
        return picked

    return pick(bulls), pick(bears)


def _stored_titles(raw: Any) -> list[str]:
    titles = []
    for group in raw if isinstance(raw, list) else []:
        if not isinstance(group, dict):
            continue
        for row in group.get("items") or [group]:
            if isinstance(row, dict) and row.get("title") and not forbidden(row["title"]):
                titles.append(str(row["title"])[:200])
    return titles


def _bull_bear_inputs(code: str) -> tuple[list[dict[str, Any]], list[str], list[str]]:
    """저장 수급·공시·뉴스 원본. 없으면 빈 목록이며 값을 만들지 않는다."""
    stored = RawCache(data_dir() / "judge_cache").load(code)

    def data(key: str) -> Any:
        item = stored.get(key)
        return item.get("data") if isinstance(item, dict) else None

    flow = [{"date": r.date, "foreign": r.foreign, "institution": r.organ}
            for r in parse_trend(data("trend")) if re.fullmatch(r"\d{8}", r.date)]
    return flow, _stored_titles(data("disclosure")), _stored_titles(data("news"))


def stock_detail(code: str, view: str | None = None) -> dict[str, Any] | None:
    """목록에 있거나, 공개된 신호가 있거나, 최종 값이 있는 종목만 준다. 시세만 있는 종목은 보유 종목일 수 있다."""
    universe = _Universe()
    values_by_code, summaries = _final_values_and_summaries([code])
    values = values_by_code[code]
    row = _resolve_row(universe, code, values)
    if row is None:
        return None
    judged = universe.judged.get(code)
    # 실제 77개 정의에 스캔 3종을 붙인 80개로 조립한다. 빈 algorithms 를 넘기지 않는다.
    screened = screen_with_scan({
        "generated_at": universe.generated_at or "",
        "algorithms": universe.algorithms,
        "stocks": [judged] if judged else [],
    }) if judged else None
    detail = {
        **universe.item(code, row, values),
        "generated_at": universe.generated_at,
        "info": ticker_info(universe.tickers.get(code) or {}),
        "judgment": screened["stocks"][0] if screened else None,
    }
    if view == "detail":
        # 상세 헤더의 단일 시세. 목록용 price/pct_change 와 섞지 않는다.
        detail["quoteSnapshot"] = quote_snapshot(code, datetime.now(KST), data_dir=data_dir())
        flow, disclosures, news = _bull_bear_inputs(code)
        bulls, bears = select_bulls_bears(
            screened["stocks"][0] if screened else None,
            screened["algorithms"] if screened else screen_with_scan({
                "generated_at": universe.generated_at or "",
                "algorithms": universe.algorithms, "stocks": [],
            })["algorithms"],
            summary=summaries.get(code),
            stored_flow=flow, disclosures=disclosures, news=news,
        )
        detail["bulls"], detail["bears"] = bulls, bears
    return detail
