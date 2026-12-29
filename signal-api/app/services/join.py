"""signals.json + market_snapshot.json 응답 시점 조인 헬퍼.

옵션 B 디자인: cli.py 가 만든 signals.json 의 fundamentals/flow/external_links 는
*매핑 시점 freeze* 라 collect.py 가 갱신해도 stale. 응답 시 latest market_snapshot 의
ticker 정보로 override 해서 항상 fresh 한 참고 지표를 UI 에 노출.

live_quote/trade_plan/signal_date 는 cli.py 가 *동일 시점*으로 묶어 박은 거라
override 안 함 (사용자 의도: 현재가·trade_plan 일관성).
"""
from __future__ import annotations

import math
import os
import sys
from copy import deepcopy
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

# signal-api/app/services/join.py → 레포 루트는 3단계 위
_REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../.."))
if _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from core.dates import trading_days_since  # noqa: E402
from core.decision.signal_status import (  # noqa: E402
    STALE_THRESHOLD_1D,
    STALE_THRESHOLD_1W,
    compute_signal_status,
)

# UI catalog 카드용 timeframe 라벨 (signal-web/src/types/signal.ts 와 매칭)
_TIMEFRAME_KEYS = {"1D": "rsi_1d", "1W": "rsi_1w", "1h": "rsi_1h"}
_KST = ZoneInfo("Asia/Seoul")


def compute_freshness_meta(
    signal_date_str: str | None,
    current_price: float | None,
    entry_price: float | None,
    timeframe: str | None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """응답 시점의 신호 신선도 메타 (UI 표시·필터용).

    keys:
      bars_since_trigger: 신호 발생일 이후 경과 (1D·1W=거래일, 1h=올림한 경과 시간)
      price_drift_pct: (current - entry) / entry × 100, current 없으면 None
      plan_expired: bars_since_trigger > 임계 (1D=1, 1W=5, 1h=2)
    """
    now = now or datetime.now(tz=_KST)
    today = now.astimezone(_KST).date()
    bars: int | None = None
    if signal_date_str:
        try:
            sd_dt = datetime.fromisoformat(signal_date_str)
            if sd_dt.tzinfo is None:
                sd_dt = sd_dt.replace(tzinfo=_KST)
            sd = sd_dt.astimezone(_KST).date()
            if timeframe == "1h":
                # 1h 는 거래일 수로 재면 같은 거래일 안에서 항상 0 봉이 되어
                # signal_status 의 절대 2시간 판정과 어긋난다. 실제 경과 시간을 쓴다.
                # 내림(int)을 쓰면 2.5시간이 2봉이 되어 `2 > 2` 가 거짓 — 2~3시간
                # 구간에서 STALE 인데 plan_expired 가 거짓인 틈이 다시 생긴다.
                age_hours = (now - sd_dt.astimezone(_KST)).total_seconds() / 3600
                bars = max(0, math.ceil(age_hours))
            else:
                bars = trading_days_since(sd, today)  # 1D / 1W 등 거래일 기준
        except ValueError:
            bars = None

    drift_pct: float | None = None
    if current_price is not None and entry_price:
        drift_pct = round((current_price - entry_price) / entry_price * 100, 4)

    # plan_expired 는 timeframe별 STALE 임계 초과 여부
    if timeframe == "1W":
        threshold = STALE_THRESHOLD_1W
    elif timeframe in (None, "1D"):
        threshold = STALE_THRESHOLD_1D
    else:
        threshold = 2
    plan_expired = bars is not None and bars > threshold

    return {
        "bars_since_trigger": bars,
        "price_drift_pct": drift_pct,
        "plan_expired": plan_expired,
    }


def compute_scan_freshness_warning(
    generated_at: str | None,
    now: datetime | None = None,
) -> bool:
    """signals.json 의 generated_at 이 STALE_THRESHOLD_1D + 1 거래일 이상 전이면 True.

    cron miss 등으로 스캔 데이터가 오래된 경우 UI 에 grace period 배너 노출용.
    """
    if not generated_at:
        return False
    try:
        gen_dt = datetime.fromisoformat(generated_at)
        if gen_dt.tzinfo is None:
            gen_dt = gen_dt.replace(tzinfo=_KST)
    except ValueError:
        return False
    now = now or datetime.now(tz=_KST)
    elapsed = trading_days_since(gen_dt.astimezone(_KST).date(), now.astimezone(_KST).date())
    return elapsed > STALE_THRESHOLD_1D


def apply_snapshot_overlay(
    signal: dict[str, Any], snapshot_ticker: dict[str, Any] | None
) -> dict[str, Any]:
    """signal entry 를 deepcopy 해서 fundamentals/flow/external_links 와
    live_quote(current_price/change_pct/volume) 를 latest snapshot 으로 override.

    snapshot_ticker 가 None 이면 signal 그대로 반환 (deepcopy).
    trade_plan(entry/stop/target/rr_ratio) 과 signal_date 는 freeze 유지.
    """
    out = deepcopy(signal)
    if snapshot_ticker is not None:
        if "fundamentals" in snapshot_ticker:
            out["fundamentals"] = snapshot_ticker["fundamentals"]
        if "flow" in snapshot_ticker:
            out["flow"] = snapshot_ticker["flow"]
        if "external_links" in snapshot_ticker:
            out["external_links"] = snapshot_ticker["external_links"]
        # collect_live.py 가 갱신한 현재가 적용 (current_price 있을 때만)
        cp = snapshot_ticker.get("current_price")
        if cp:
            chg = snapshot_ticker.get("change_pct") or 0.0
            vol = snapshot_ticker.get("volume")
            direction = "up" if chg > 0 else ("down" if chg < 0 else "flat")
            existing_lq = out.get("live_quote") or {}
            existing_display = (existing_lq.get("_display") or {})
            out["live_quote"] = {
                **existing_lq,
                "current_price": cp,
                "change_pct": chg,
                "volume": vol,
                "_display": {
                    **existing_display,
                    "current_price": f"{int(cp):,}",
                    "change": f"+{chg:.2f}%" if chg >= 0 else f"{chg:.2f}%",
                    "direction": direction,
                    "volume": f"{int(vol):,}" if vol else existing_display.get("volume"),
                },
            }

    # signal_status 계산
    tp = out.get("trade_plan") or {}
    stop_for_compare = tp.get("stop")
    target_for_compare = tp.get("target_1")
    cp_for_compare = (out.get("live_quote") or {}).get("current_price")
    strategy_dict = out.get("strategy") or {}
    tf = strategy_dict.get("timeframe") if isinstance(strategy_dict, dict) else None
    out["signal_status"] = compute_signal_status(
        current_price=cp_for_compare,
        stop=stop_for_compare,
        target_1=target_for_compare,
        signal_date_str=out.get("signal_date"),
        timeframe=tf,
    )
    # 응답 시점 동적 신선도 메타 (UI 표시·필터용)
    out["signal_freshness"] = compute_freshness_meta(
        signal_date_str=out.get("signal_date"),
        current_price=cp_for_compare,
        entry_price=tp.get("entry"),
        timeframe=tf,
    )
    return out


def merge_rsi_by_timeframe(
    entries: list[dict[str, Any]],
    snapshot_rsi: dict[str, Any] | None = None,
) -> dict[str, float | None]:
    """timeframe 별 rsi_14 를 분배.

    우선순위: snapshot.tickers[ticker].rsi_by_tf (ticker 의 indicator, strategy 후보 여부와 무관) →
    signals 의 strategy entries 의 rsi_14 (fallback).

    반환: {"rsi_1d": ..., "rsi_1w": ..., "rsi_1h": ...}.
    """
    out: dict[str, float | None] = {key: None for key in _TIMEFRAME_KEYS.values()}
    # 1) snapshot 의 ticker 단위 RSI 우선
    if snapshot_rsi:
        for tf, key in _TIMEFRAME_KEYS.items():
            val = snapshot_rsi.get(tf)
            if val is not None:
                out[key] = val
    # 2) signals entries 로 빈 자리 채움
    for entry in entries:
        strategy = entry.get("strategy") or {}
        tf = strategy.get("timeframe")
        key = _TIMEFRAME_KEYS.get(tf)
        if key is None:
            continue
        if out[key] is not None:
            continue
        rsi_14 = (entry.get("trade_plan") or {}).get("rsi_14")
        if rsi_14 is not None:
            out[key] = rsi_14
    return out


def pick_base_entry(entries: list[dict[str, Any]]) -> dict[str, Any]:
    """ticker 의 entries 중 highest score 를 base 로 선택. score 없으면 첫 번째."""
    if not entries:
        raise ValueError("empty entries")

    def _score(e: dict[str, Any]) -> float:
        ranking = e.get("ranking") or {}
        s = ranking.get("score")
        return float(s) if s is not None else float("-inf")

    return max(entries, key=_score)


def aggregate_entries_for_ticker(
    entries: list[dict[str, Any]],
    ticker: str,
    snapshot_ticker: dict[str, Any] | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """Multi-strategy aggregate response (schema_version 2.0).

    구조:
      {
        "schema_version": "2.0",
        "ticker": ...,
        "name": ...,
        "asset_class": ...,
        "fundamentals": ..., "live_quote": ..., "external_links": ...,
        "potential_score": float,        # ticker 단위 1개 (잠재력)
        "potential_factors": [ ... ],    # 잠재력 factor breakdown
        "matches": [                     # 매칭 strategy 별 N개 (all entry 제외)
          {
            "strategy": {...},
            "signal_strength": int,
            "opportunity_score": int,
            "opportunity_factors": [...],
            "trade_plan": {...},
            "setup_score": int | None,
            "setup_reasons": [...] | None,
          },
        ]
      }
    """
    if not entries:
        raise ValueError("empty entries")

    # base = "all" entry 우선 (potential_score 베이스), snapshot overlay 적용
    all_entry = next((e for e in entries if (e.get("strategy") or {}).get("id") == "all"), None)
    base_meta_raw = all_entry or entries[0]
    base_meta = apply_snapshot_overlay(base_meta_raw, snapshot_ticker)

    # RSI merge: snapshot.rsi_by_tf 우선, entries fallback
    snapshot_rsi = (snapshot_ticker or {}).get("rsi_by_tf")
    rsi_merged = merge_rsi_by_timeframe(entries, snapshot_rsi)

    # matches 배열 (all entry 는 제외, strategy entries 만 포함)
    matches = []
    base_cp = (base_meta.get("live_quote") or {}).get("current_price")
    for e in entries:
        strategy = e.get("strategy") or {}
        if strategy.get("id") == "all":
            continue  # all entry 는 matches 에서 제외

        ranking = e.get("ranking") or {}
        decision = ranking.get("decision") or {}

        # trade_plan 에 RSI merge 적용
        trade_plan = dict(e.get("trade_plan") or {})
        for k, v in rsi_merged.items():
            if v is not None or k not in trade_plan:
                trade_plan[k] = v

        match_status = compute_signal_status(
            current_price=base_cp,
            stop=trade_plan.get("stop"),
            target_1=trade_plan.get("target_1"),
            signal_date_str=e.get("signal_date"),
            timeframe=strategy.get("timeframe"),
        )
        match_freshness = compute_freshness_meta(
            signal_date_str=e.get("signal_date"),
            current_price=base_cp,
            entry_price=trade_plan.get("entry"),
            timeframe=strategy.get("timeframe"),
        )

        match = {
            "strategy": strategy,
            "signal_strength": ranking.get("signal_strength", 0),
            "opportunity_score": decision.get("regret_score", 0),
            "opportunity_factors": decision.get("regret_factors", []),
            "trade_plan": trade_plan,
            "signal_status": match_status,
            "signal_freshness": match_freshness,
            "setup_score": e.get("setup_score"),
            "setup_reasons": e.get("setup_reasons"),
            "signal_components": e.get("signal_components") or [],
            "_score": ranking.get("score", 0),  # 정렬용
        }
        matches.append(match)

    # matches 정렬: 유효한 신호를 먼저, 그 안에서는 ranking.score 순.
    # matches[0] 이 상세 화면의 대표 매매 계획이라 만료된 신호가 앞서면 목록 카드와 값이 달라진다.
    matches.sort(key=lambda m: (m["signal_status"] == "VALID", m.pop("_score")), reverse=True)

    # 최상위 응답 구조
    base_ranking = base_meta.get("ranking") or {}
    base_decision = base_ranking.get("decision") or {}

    return {
        "schema_version": "2.0",
        "ticker": ticker,
        "name": base_meta.get("name"),
        "asset_class": base_meta.get("asset_class"),
        "fundamentals": base_meta.get("fundamentals"),
        "flow": base_meta.get("flow"),
        "live_quote": base_meta.get("live_quote"),
        "external_links": base_meta.get("external_links"),
        "potential_score": base_decision.get("final_score", 0),
        "potential_factors": base_decision.get("factors", []),
        # Phase 3 (2026-05-19) — regime-aware ensemble wiring 노출
        "ensemble_score": base_decision.get("ensemble_score"),
        "regime_label": base_decision.get("regime_label"),
        "fng_label": base_decision.get("fng_label"),
        # 2026-05-20 상황별 holding 추천
        "recommended_holding_bars": base_decision.get("recommended_holding_bars"),
        "holding_confidence": base_decision.get("holding_confidence"),
        "holding_status": base_decision.get("holding_status"),
        "matches": matches,
        # 호환 필드 (signal_date, active_regime, signal_status, tradability_score 등)
        "signal_date": base_meta.get("signal_date"),
        "signal_status": base_meta.get("signal_status"),
        "signal_freshness": base_meta.get("signal_freshness"),
        "scan_freshness_warning": compute_scan_freshness_warning(generated_at),
        "active_regime": base_meta.get("active_regime"),
        "per_ticker_regime": base_meta.get("per_ticker_regime"),
        "atr_bucket": base_meta.get("atr_bucket"),
        "tradability_score": base_meta.get("tradability_score"),
        "product_type": base_meta.get("product_type"),
    }


def overlay_signals_list(
    raw: dict[str, Any],
    tickers: dict[str, Any],
) -> dict[str, Any]:
    """signals.json 의 raw dict 전체를 deepcopy 후 각 signal 에 overlay 적용.

    tickers 는 LoadedMarket.tickers (ticker_id → TickerSnapshot dict).
    """
    out = deepcopy(raw)
    new_signals = []
    for s in out.get("signals", []):
        ticker = s.get("ticker")
        new_signals.append(apply_snapshot_overlay(s, tickers.get(ticker)))
    out["signals"] = new_signals
    return out
