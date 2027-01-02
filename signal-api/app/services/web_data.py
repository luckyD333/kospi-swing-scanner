"""web 필터·정렬 API가 읽는 저장 문서와 LLM 요약 로더."""
from __future__ import annotations

import logging
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from core.dates import trading_sessions
from core.engine.judge.definitions import CORE_CONDITION_IDS, condition_axis
from core.paper_trading import LABELS, ONE, SIX, account_id
from core.store import Store, StoreNotFoundError

from ..models.muse import KST
from ..public_prices import public_muse, public_screen
from .external_auth import data_dir
from .join import compute_scan_freshness_warning, overlay_signals_list

logger = logging.getLogger(__name__)


def read_doc(kind: str) -> dict[str, Any] | None:
    try:
        body = Store(data_dir(), api=True).read(kind)
    except (StoreNotFoundError, OSError, ValueError):
        return None
    return body if isinstance(body, dict) else None


def signals_body() -> dict[str, Any] | None:
    """홈이 받는 /api/signals 와 같은 overlay·신선도 경고를 적용한 본문."""
    raw = read_doc("signals")
    if raw is None:
        return None
    market = read_doc("market_snapshot") or {}
    tickers = market.get("tickers") if isinstance(market.get("tickers"), dict) else {}
    body = overlay_signals_list(raw, tickers) if tickers else dict(raw)
    body["scan_freshness_warning"] = compute_scan_freshness_warning(raw.get("generated_at"))
    return body


def muse_body() -> dict[str, Any] | None:
    """최신 AI 추천. 배치 문서와 폴더가 다를 수 있어 /api/muse-results 와 같은 경로에서 읽는다."""
    from ..api.muse_results import _results_path

    path = _results_path()
    try:
        history = Store(path.parent).read("muse_results", compat_path=path).get("history") or []
    except (StoreNotFoundError, OSError, ValueError):
        return {"latest": None}
    return {"latest": public_muse(history[0]) if history else None}


_SCAN_CORES = {
    ONE: ("S1", "일봉·주봉·1시간봉에서 과매도 후 쌍바닥과 반등 양봉을 확인합니다. 완화 조건을 포함합니다."),
    SIX: ("S6", "일봉·주봉에서 하락 추세선 돌파 후 채널 격자선이나 지지선 재확인을 찾습니다."),
    "strategy_seven_cfi": ("S7", "일봉에서 하이킨아시 상승 전환과 매물대 또는 피보나치 되돌림 조건을 확인합니다."),
}


def screen_with_scan(raw: dict[str, Any]) -> dict[str, Any]:
    """스캔 당시의 선정 결과만 공개 스크리너에 합친다. 원본 판정과 매매 입력은 유지한다."""
    body = {**public_screen(raw), "status": "ok"}
    # 구형 배치(필드 없음)도 같은 규칙으로 보강한다.
    for algorithm in body["algorithms"]:
        algorithm["isCore"] = algorithm.get("id") in CORE_CONDITION_IDS
        algorithm["axis"] = condition_axis(str(algorithm.get("id") or ""))
    scan = read_doc("signals") or {}
    sessions = []
    day = scan.get("target_date")
    # 휴장일에 재실행한 스캔의 target_date는 달력 날짜이고 확정 봉은 직전 거래일이다.
    try:
        target = date.fromisoformat(day)
        sessions = trading_sessions(target - timedelta(days=20), target)
        day = sessions[-1].isoformat() if sessions else None
    except (ValueError, TypeError, OverflowError):
        day = None
    rows = scan.get("signals")
    hits: dict[str, set[str]] = {key: set() for key in _SCAN_CORES}
    if isinstance(rows, list):
        for row in rows:
            strategy = row.get("strategy") if isinstance(row, dict) else None
            key = strategy.get("id") if isinstance(strategy, dict) else None
            if not isinstance(key, str) or not isinstance(row.get("ticker"), str):
                day = None
                break
            family = account_id(key)
            if family in hits:
                hits[family].add(row["ticker"].upper())

    counts = {code: 0 for code, _ in _SCAN_CORES.values()}
    unknown = 0
    for stock in body["stocks"]:
        # 장중 스캔은 오늘 기준이지만 스크리너는 전 거래일 확정 봉을 쓴다.
        same_day = day and (day == stock.get("base_date") or (
            stock.get("intraday_excluded") and day == raw["generated_at"][:10]
            and len(sessions) > 1 and stock.get("base_date") == sessions[-2].isoformat()
        ))
        if not same_day or not isinstance(rows, list):
            stock["unknown"] = [*stock.get("unknown", []), *counts]
            unknown += 1
            continue
        ticker = stock["code"].upper()
        matched = [code for key, (code, _) in _SCAN_CORES.items() if ticker in hits[key]]
        if matched:
            stock["matched"] = [*matched, *stock["matched"]]
            for code in matched:
                counts[code] += 1

    for key, (code, desc) in _SCAN_CORES.items():
        body["algorithms"].append({
            "id": code, "kind": "core", "name": LABELS[key], "desc": desc, "isCore": True, "axis": condition_axis(code),
            "tag": "핵심", "group": "핵심 조합", "exit": None,
            "evidence": f"{day} 전략 스캔에 선정된 종목을 봉 주기와 관계없이 한 번씩 집계합니다." if day else None,
            "computable": unknown < len(body["stocks"]), "matched_count": counts[code], "unknown_count": unknown,
        })
    return body


def screen_body() -> dict[str, Any] | None:
    raw = read_doc("judge_screen")
    if raw is None:
        return None
    try:
        return screen_with_scan(raw)
    except (KeyError, TypeError, ValueError):
        return None


def llm_summaries(codes: list[str]) -> dict[str, dict[str, Any]]:
    """최종 값 요약. /api/llm-judgments/summary 와 같은 함수를 쓴다."""
    from ..api.llm_judgments import summaries

    judgments, _ = summaries(list(dict.fromkeys(c.upper() for c in codes)), datetime.now(KST))
    return {row["code"]: row for row in judgments}
