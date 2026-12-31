"""후보 단계 분류·필터·정렬 (이슈 5).

기존 프론트(signal-web/src/lib/home-candidates.ts, catalog.ts signalTickers)와
같은 기준이다. 단계별 상위 5종목 선정은 그대로 두고, AI 통과 필터와
신뢰도 정렬은 표시 후보 안에서만 적용한다.
"""
from __future__ import annotations

from typing import Any

from .catalog import _group_signals, _hidden, _signal_card

CORE_IDS = ("R1", "R5", "R3", "R4")
STAGES = ("met", "imminent", "preparing", "interest")
STAGE_ALIASES = {"1": "met", "2": "imminent", "3": "preparing", "4": "interest",
                 **{stage: stage for stage in STAGES}}


def signal_tickers(signals_body: dict[str, Any] | None) -> tuple[list[str], list[str]] | None:
    """(확정 종목, 목표 도달 종목). 스캔 지연이면 알 수 없어 None."""
    if not signals_body or signals_body.get("scan_freshness_warning"):
        return None
    cards = [_signal_card(row) for row in signals_body.get("signals") or []
             if isinstance(row, dict)]
    active = [c for c in cards
              if c["strategy_id"] != "all" and c["signal_status"] not in ("STOPPED_OUT", "STALE")]
    grouped = _group_signals(active)
    confirmed = [c["ticker"] for c in grouped if not _hidden(c)]
    live = {code.upper() for code in confirmed}
    reached = []
    for card in active:
        code = card["ticker"].upper()
        if card["signal_status"] == "TARGET_REACHED" and code not in live and code not in reached:
            reached.append(code)
    return confirmed, reached


def _top_five(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        items,
        key=lambda c: (-(c["stock"].get("score") if c["stock"].get("score") is not None
                         else float("-inf")), str(c["stock"].get("name") or "")),
    )[:5]


def build_candidates(
    screen_body: dict[str, Any] | None,
    confirmed: list[str],
    reached: list[str] | None = None,
) -> dict[str, Any] | None:
    if not screen_body or screen_body.get("status") != "ok" or not screen_body.get("stocks"):
        return None
    signals = {code.upper() for code in confirmed}
    hidden = signals | {code.upper() for code in reached or []}
    names = {a["id"]: a.get("name") for a in screen_body.get("algorithms") or []
             if isinstance(a, dict) and a.get("id")}
    buckets: dict[str, list[dict[str, Any]]] = {stage: [] for stage in STAGES}

    for stock in screen_body["stocks"]:
        if stock.get("exclusions") or str(stock.get("code", "")).upper() in hidden:
            continue
        matched = next((i for i in CORE_IDS if i in (stock.get("matched") or [])), None)
        if matched:
            buckets["met"].append({
                "stock": stock,
                "combination": {"id": matched, "name": names.get(matched)},
                "remaining": [],
            })
            continue
        best = None
        for core_id in CORE_IDS:
            parts = (stock.get("core_parts") or {}).get(core_id)
            if not parts or any(p.get("ok") is None for p in parts):
                continue
            remaining = [p["label"] for p in parts if p.get("ok") is False]
            if len(remaining) == 2 and not any(
                p.get("ok") and "미적용" not in str(p.get("label", "")) for p in parts
            ):
                continue
            if best is None or len(remaining) < len(best["remaining"]):
                best = {
                    "stock": stock,
                    "combination": {"id": core_id, "name": names.get(core_id)},
                    "remaining": remaining,
                }
        if best is not None and len(best["remaining"]) == 0:
            continue
        if best is not None and len(best["remaining"]) == 1:
            buckets["imminent"].append(best)
        elif best is not None and len(best["remaining"]) == 2:
            buckets["preparing"].append(best)
        else:
            buckets["interest"].append(
                {"stock": stock, "combination": None, "remaining": []},
            )

    has_near = bool(buckets["imminent"] or buckets["preparing"])
    return {
        "generated_at": screen_body.get("generated_at"),
        "base_dates": sorted({s["base_date"] for s in screen_body["stocks"] if s.get("base_date")}),
        "stages": {
            "met": _top_five(buckets["met"]),
            "imminent": _top_five(buckets["imminent"]),
            "preparing": _top_five(buckets["preparing"]),
            "interest": [] if has_near else _top_five(buckets["interest"]),
        },
        "counts": {
            "analyzed": len(screen_body["stocks"]),
            "confirmed": len(signals),
            "met": len(buckets["met"]),
            "imminent": len(buckets["imminent"]),
            "preparing": len(buckets["preparing"]),
            "interest": 0 if has_near else len(buckets["interest"]),
        },
    }


def filter_candidates(
    built: dict[str, Any], *, stage: str | None = None, ai_pass: bool | None = None,
    sort: str = "score", llm: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    llm = llm or {}
    wanted = STAGE_ALIASES.get(stage) if stage else None
    stages: dict[str, list[dict[str, Any]]] = {}
    total = filtered = 0
    for name in STAGES:
        items = built["stages"][name]
        total += len(items)
        if wanted and name != wanted:
            stages[name] = []
            continue
        shown = list(items)
        if ai_pass is not None:
            shown = [
                c for c in shown
                if ((llm.get(str(c["stock"].get("code", "")).upper()) or {}).get("status")
                    == "valid") is ai_pass
            ]
        if sort in ("confidence", "ai"):
            def confidence(candidate: dict[str, Any]) -> float | None:
                return (llm.get(str(candidate["stock"].get("code", "")).upper()) or {}).get("confidence")

            shown = sorted(
                shown,
                key=lambda c: (confidence(c) is None, -(confidence(c) or 0)),
            )
        stages[name] = shown
        filtered += len(shown)
    return {"stages": stages, "total": total, "filtered": filtered}
