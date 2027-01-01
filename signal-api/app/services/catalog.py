"""홈 카탈로그 병합·필터·정렬 (이슈 5).

기존 프론트 계산(signal-web/src/lib/catalog.ts, home-grid.ts, asset-filter.ts)과
같은 결과를 내도록 옮긴 것이다. 기본값(필터 없음, 추천순)에서는 기존 홈
목록·순서와 같다. 만료·목표 도달 신호는 기본으로 숨기고, expired /
target_reached 필터를 명시했을 때만 그 종목들을 돌려준다.
"""
from __future__ import annotations

import math
from typing import Any

SOURCES = ("전략 신호", "AI 추천", "스크리너")
SOURCE_KEYS = {"strategy": "전략 신호", "ai": "AI 추천", "screen": "스크리너",
               **{name: name for name in SOURCES}}
SORT_KEYS = ("composite", "ai", "signal", "decision", "opportunity", "price")
SCREEN_MIN_SCORE = 60


def _num(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and math.isfinite(value) else None


def _signal_card(row: dict[str, Any]) -> dict[str, Any]:
    ranking = row.get("ranking") or {}
    decision = ranking.get("decision") or {}
    freshness = row.get("signal_freshness") or {}
    return {
        "ticker": str(row.get("ticker", "")).upper(),
        "name": row.get("name") or row.get("ticker"),
        "source": "전략 신호",
        "price": _num((row.get("live_quote") or {}).get("current_price")),
        "pct_change": _num((row.get("live_quote") or {}).get("change_pct")),
        "strategy_id": (row.get("strategy") or {}).get("id"),
        "signal_status": row.get("signal_status") or "VALID",
        "plan_expired": bool(freshness.get("plan_expired")),
        "rank": _num(ranking.get("rank")),
        "score": None,
        "stage": None,
        "signal_strength": _num(ranking.get("signal_strength", ranking.get("score"))),
        "decision_score": _num(decision.get("final_score")),
        "opportunity_score": _num(decision.get("regret_score", decision.get("max_regret"))),
        "product_type": row.get("product_type"),
        "pool": row.get("pool"),
        "excluded": False,
    }


def _hidden(card: dict[str, Any]) -> bool:
    # 공개 응답에서는 price_drift_pct 가 제거되므로 프론트와 같이 두 기준만 본다.
    return card["signal_status"] == "TARGET_REACHED" or card["plan_expired"]


def _group_signals(cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for card in cards:
        groups.setdefault(card["ticker"], []).append(card)
    reps = []
    for group in groups.values():
        valid = [c for c in group if not _hidden(c)]
        selected = valid or group
        rep = selected[0]
        for card in selected[1:]:
            rep_rank = rep["rank"] if rep["rank"] is not None else float("inf")
            card_rank = card["rank"] if card["rank"] is not None else float("inf")
            if card_rank < rep_rank or (
                card_rank == rep_rank
                and (card["signal_strength"] or float("-inf")) > (rep["signal_strength"] or float("-inf"))
            ):
                rep = card
        reps.append(rep)
    return reps


def _standalone(item: dict[str, Any], source: str) -> dict[str, Any]:
    return {
        "ticker": str(item.get("code", "")).upper(),
        "name": item.get("name"),
        "source": source,
        "price": _num(item.get("price")),
        "pct_change": _num(item.get("pct_change")),
        "strategy_id": "muse" if source == "AI 추천" else "screen",
        "signal_status": None,
        "plan_expired": False,
        "rank": _num(item.get("rank")) if source == "AI 추천" else None,
        "score": _num(item.get("score")),
        "stage": item.get("stage") if source == "AI 추천"
        else item.get("stage_name") or (str(item["stage"]) if item.get("stage") is not None else None),
        "signal_strength": None,
        "decision_score": None,
        "opportunity_score": None,
        "product_type": None,
        "pool": "STOCK",
        "excluded": bool(item.get("excluded")) if source == "스크리너" else False,
    }


def build_catalog(
    signals_body: dict[str, Any] | None,
    muse_body: dict[str, Any] | None,
    screen_body: dict[str, Any] | None,
    llm: dict[str, dict[str, Any]] | None = None,
    *,
    signals_unavailable: bool = False,
) -> dict[str, Any]:
    """병합된 전체 항목(숨김 포함)과 홈 표시용 부가 정보를 만든다."""
    llm = llm or {}
    raw_cards = [_signal_card(row) for row in (signals_body or {}).get("signals") or []
                 if isinstance(row, dict)]
    active = [c for c in raw_cards
              if c["strategy_id"] != "all" and c["signal_status"] not in ("STOPPED_OUT", "STALE")]
    grouped = [] if signals_unavailable else _group_signals(active)
    visible_signals = [c for c in grouped if not _hidden(c)]
    hidden_signals = [c for c in grouped if _hidden(c)]

    latest = (muse_body or {}).get("latest") or {}
    picks = sorted(latest.get("picks") or [], key=lambda p: p.get("rank") or 0)[:10]
    screen_stocks = (screen_body or {}).get("stocks") or []
    home_stocks = sorted(
        [s for s in screen_stocks
         if (s.get("plan") or {}).get("trade_allowed") is not False
         and _num(s.get("score")) is not None and s["score"] >= SCREEN_MIN_SCORE],
        key=lambda s: -s["score"],
    )
    blocked = {
        str(s["code"]).upper() for s in screen_stocks
        if (s.get("plan") or {}).get("trade_allowed") is False and s.get("exclusions")
    }
    home_views = [
        _standalone({**s, "excluded": bool(s.get("exclusions"))}, "스크리너") for s in home_stocks
    ]

    groups: dict[str, list[dict[str, Any]]] = {}

    def add(card: dict[str, Any]) -> None:
        views = groups.setdefault(card["ticker"], [])
        if not any(v["source"] == card["source"] for v in views):
            views.append(card)

    for card in visible_signals:
        add(card)
    for pick in picks:
        add(_standalone(pick, "AI 추천"))
    for view in home_views:
        add(view)

    items = []
    for code, views in groups.items():
        first = views[0]
        sources = [v["source"] for v in views]
        excluded = code in blocked or any(v["excluded"] for v in views)
        summary = llm.get(code) or {}
        merged_views = []
        for view in views:
            merged_views.append({
                **view,
                "name": first["name"],
                "product_type": first["product_type"],
                "pool": first["pool"],
                "sources": sources,
                "excluded": excluded,
                "ai_confidence": _num(summary.get("confidence")),
                "ai_pass": summary.get("status") == "valid",
                "hidden": False,
                "target_reached": False,
            })
        items.append({**merged_views[0], "views": merged_views})

    visible_codes = {item["ticker"] for item in items}
    hidden_items = []
    for card in hidden_signals:
        if card["ticker"] in visible_codes:
            continue
        summary = llm.get(card["ticker"]) or {}
        item = {
            **card,
            "sources": ["전략 신호"],
            "excluded": card["ticker"] in blocked,
            "ai_confidence": _num(summary.get("confidence")),
            "ai_pass": summary.get("status") == "valid",
            "hidden": True,
            "target_reached": card["signal_status"] == "TARGET_REACHED",
        }
        hidden_items.append({**item, "views": [item]})

    return {
        "items": items,
        "hidden_items": hidden_items,
        "grouped_signals": grouped,
        "generated_at": (signals_body or {}).get("generated_at"),
    }


def asset_group(item: dict[str, Any]) -> str | None:
    if item.get("pool") == "ETN_ETF" or item.get("product_type") in ("ETF", "ETN"):
        return "ETF"
    if item.get("product_type") == "UNKNOWN":
        return None
    return "주식" if item.get("product_type") or item.get("pool") == "STOCK" else None


def _sort_value(key: str, item: dict[str, Any]) -> float | None:
    if key == "composite":
        decision, regret, signal = (
            item.get("decision_score"), item.get("opportunity_score"), item.get("signal_strength"),
        )
        if decision is not None and regret is not None and signal is not None:
            return decision * 0.50 + regret * 0.35 + signal * 0.15
        return signal
    return {
        "ai": item.get("ai_confidence"),
        "signal": item.get("signal_strength"),
        "decision": item.get("decision_score"),
        "opportunity": item.get("opportunity_score"),
        "price": item.get("price"),
    }[key]


def _compare_values(a: float | None, b: float | None, ascending: bool = False) -> int:
    if a is None or b is None:
        return int(a is None) - int(b is None)
    if a == b:
        return 0
    return -1 if (a < b) == ascending else 1


def compare_items(key: str, a: dict[str, Any], b: dict[str, Any]) -> int:
    result = _compare_values(_sort_value(key, a), _sort_value(key, b), key == "price")
    if result:
        return result
    if key == "signal":
        result = _compare_values(a.get("decision_score"), b.get("decision_score"))
        if result:
            return result
    if a.get("source") and b.get("source"):
        result = SOURCES.index(a["source"]) - SOURCES.index(b["source"])
        if result:
            return result
    if a.get("source") == "AI 추천":
        result = _compare_values(a.get("rank"), b.get("rank"), ascending=True)
        if result:
            return result
    if a.get("source") == "스크리너":
        return _compare_values(a.get("score"), b.get("score"))
    return 0


def filter_catalog(
    catalog: dict[str, Any], *, source: str | None = None, asset: str | None = None,
    ai_pass: bool | None = None, min_score: float | None = None,
    blocked: bool | None = None, expired: bool | None = None,
    target_reached: bool | None = None, sort: str = "composite",
) -> dict[str, Any]:
    from functools import cmp_to_key

    source_name = SOURCE_KEYS.get(source) if source else None
    pool = catalog["items"] + catalog["hidden_items"]
    if expired is True or target_reached is True:
        pool = [i for i in pool
                if (expired is not True or i["hidden"])
                and (target_reached is not True or i["target_reached"])]
    else:
        pool = [i for i in pool if not i["hidden"]]
        if expired is False:
            pool = [i for i in pool if not i["hidden"]]
        if target_reached is False:
            pool = [i for i in pool if not i["target_reached"]]

    def passed(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [i for i in items if ai_pass is None or i["ai_pass"] is ai_pass]

    def by_asset(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not asset or asset == "ALL":
            return items
        wanted = {"stock": "주식", "etf": "ETF"}.get(asset.lower(), asset)
        return [i for i in items if asset_group(i) == wanted]

    def by_source(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not source_name:
            return items
        out = []
        for item in items:
            view = next((v for v in item["views"] if v["source"] == source_name), None)
            if view is not None:
                out.append({**view, "views": item["views"]})
        return out

    base = passed(pool)
    available_sources = sorted(
        {s for item in by_asset(base) for s in item["sources"]},
        key=SOURCES.index,
    )
    sourced = by_source(base)
    available_assets = sorted({g for g in (asset_group(i) for i in sourced) if g})
    filtered = by_asset(sourced)
    if min_score is not None:
        filtered = [
            i for i in filtered
            if (i.get("score") if i.get("score") is not None else i.get("signal_strength"))
            is not None
            and (i.get("score") if i.get("score") is not None else i.get("signal_strength")) >= min_score
        ]
    if blocked is not None:
        filtered = [i for i in filtered if i["excluded"] is blocked]
    available_sorts = [
        key for key in SORT_KEYS
        if key == "composite" or any(_sort_value(key, i) is not None for i in filtered)
    ]
    active_sort = sort if sort in available_sorts else "composite"
    ordered = sorted(filtered, key=cmp_to_key(lambda a, b: compare_items(active_sort, a, b)))

    counted = []
    if not ai_pass and source_name in (None, "전략 신호"):
        counted = by_asset([
            {**card, "sources": ["전략 신호"]} for card in catalog["grouped_signals"]
        ])
    return {
        "items": ordered,
        "total": len(catalog["items"]),
        "filtered": len(ordered),
        "sort": active_sort,
        "available_sources": available_sources,
        "available_assets": available_assets,
        "available_sorts": available_sorts,
        "passed_available": any(i["ai_pass"] for i in catalog["items"]),
        "hidden_count": sum(1 for c in counted if _hidden(c)),
        "counted_signals": len(counted),
    }
