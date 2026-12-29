"""
strategies/strategy_core_combos.py — 핵심 조합 R1·R5·R3·R4 전략.

조건을 다시 계산하지 않고 판정 배치(scripts/build_judge.py)의 결과를 신호로 바꾼다.

  - 신호: judge_screen.json 의 stocks[].matched 에 조합 id 가 있고 exclusions 가 빈 종목
  - 청산: 손절 -4% / 목표 +8% 고정. 만기 10거래일과 R3 돌파선 이탈 손절은 매매 엔진이 처리한다
  - 종목 선별은 판정 결과가 전부다. ctx.universe(시총 범위·거래량 상위 N)와 entry gate 는 적용하지 않는다.
    R1·R5 는 급락 종목을 잡으므로 DOWNTREND_STRONG 차단을 걸면 정상 신호가 사라진다
"""
from __future__ import annotations

import logging
import math
from pathlib import Path
from typing import Any

import pandas as pd

from core.decision.product_type import classify
from core.judge_screen_file import load_judge_screen
from core.strategy_base import Candidate, ScanContext

from ._trade_plan_apply import apply_dynamic_trade_plan

logger = logging.getLogger(__name__)

STOP_RATIO = 0.96
TARGET_RATIO = 1.08
UNSCORED = 500.0  # 타점 점수가 null(판정 보류)인 종목


def _bars_until(df: pd.DataFrame | None, base_date: pd.Timestamp) -> pd.DataFrame | None:
    """판정 기준일까지의 일봉. 기준일 봉이 없으면 None."""
    if df is None or df.empty:
        return None
    dates = pd.DatetimeIndex(df.index).normalize()
    return df[dates <= base_date].sort_index() if base_date in dates else None


class _CoreComboStrategy:
    """핵심 조합 공통 구현. name 이 없어 autodiscover 대상이 아니다."""

    core_id: str
    timeframe = "1D"

    def __init__(self, judge_screen_path: Path | str | None = None) -> None:
        self._path = judge_screen_path

    def scan(self, ctx: ScanContext, top_n: int) -> list[Candidate]:
        # Runner의 폴백(None)도 공유해 다른 경로에서 신호가 생성되지 않게 한다.
        if "judge_screen" in ctx.meta:
            payload = ctx.meta["judge_screen"]
        else:
            payload = load_judge_screen(self._path, target_date=ctx.target_date)
        if payload is None:
            logger.warning("%s: 판정 결과를 쓸 수 없어 신호 없음", self.name)
            return []

        candidates: list[Candidate] = []
        for stock in payload["stocks"]:
            try:
                if not isinstance(stock["matched"], list) or not isinstance(stock["exclusions"], list):
                    raise TypeError("matched·exclusions 배열 형식 오류")
                if self.core_id not in stock["matched"] or stock["exclusions"]:
                    continue
                candidate = self._to_candidate(ctx, stock)
            except (KeyError, TypeError, ValueError, OverflowError) as exc:  # 한 종목의 이상값이 전략 전체를 막지 않게 한다
                logger.warning("%s: %s 신호 변환 실패 (%r)", self.name, stock["code"], exc)
                continue
            if candidate is not None:
                candidates.append(candidate)

        candidates.sort(key=lambda c: c.score, reverse=True)
        apply_dynamic_trade_plan(candidates, self.name)  # 가격은 그대로 두고 fixed_pct 로 표시만 한다
        return candidates[:top_n]

    def _to_candidate(self, ctx: ScanContext, stock: dict[str, Any]) -> Candidate | None:
        code, base_date = stock["code"], pd.Timestamp(stock["base_date"])
        if pd.isna(base_date):
            raise ValueError("판정일 누락")
        if base_date > pd.Timestamp(ctx.target_date):
            logger.warning(
                "%s: %s 판정일 %s 이 스캔 기준일 %s 보다 뒤라 제외",
                self.name, code, stock["base_date"], ctx.target_date,
            )
            return None

        # price 는 장중이면 판정 뒤의 현재가라, 판정에 쓴 기준일 종가를 우선한다
        bars = _bars_until(ctx.ohlcv_by_tf.get("1D", {}).get(code), base_date)
        price = float(stock["price"])
        if not math.isfinite(price) or price <= 0:
            raise ValueError("현재가 오류")
        close = bars["close"].iloc[-1] if bars is not None and "close" in bars else None
        entry = float(close) if pd.notna(close) and 0 < float(close) < math.inf else price
        judge_score = stock["score"]
        line = stock.get("breakout_line") if self.core_id == "R3" else None
        for value in (judge_score, line):
            if value is not None and (not isinstance(value, (int, float)) or not math.isfinite(value)):
                raise ValueError("점수 또는 돌파선 형식 오류")
        return Candidate(
            ticker=code,
            name=stock["name"],
            strategy=self.name,
            signal_date=base_date,
            score=UNSCORED if judge_score is None else judge_score * 10.0,
            entry_price=entry,
            stop_loss=entry * STOP_RATIO,
            target_1=entry * TARGET_RATIO,
            target_2=entry * TARGET_RATIO,
            current_price=price,
            market_cap_bil=float(ctx.market_caps.get(code, 0.0)) / 100_000_000,
            volume_20d_avg=0.0 if bars is None or "volume" not in bars else float(bars["volume"].tail(20).mean()),
            conditions_met={self.core_id: True},
            metadata={
                "source_strategy": self.name,
                "market": stock["market"],
                # 스캔 시장 목록에 없는 종목(KOSPI 스캔의 KOSDAQ 종목)도 상품 유형을 잃지 않게 한다
                "product_type": classify(code, stock["name"], set()).value,
                "core_id": self.core_id,
                "judge_score": judge_score,
                "verdict": stock["verdict"],
                "stage": stock["stage"],
                "stage_name": stock.get("stage_name"),
                # 다른 조합에서는 청산 기준이 아니므로 비워 둔다
                "breakout_line": line,
                "rr_ratio": 2.0,  # +8% / -4%
                "rr_band": "sweet",
                "bars_since_trigger": 0,
            },
        )


class StrategyCoreR1(_CoreComboStrategy):
    """R1 저점권 급락 반전."""

    name = "strategy_core_r1"
    core_id = "R1"


class StrategyCoreR5(_CoreComboStrategy):
    """R5 신저가 반등."""

    name = "strategy_core_r5"
    core_id = "R5"


class StrategyCoreR3(_CoreComboStrategy):
    """R3 삼각수렴 돌파+수급."""

    name = "strategy_core_r3"
    core_id = "R3"


class StrategyCoreR4(_CoreComboStrategy):
    """R4 3음봉 후 첫 양봉+수급."""

    name = "strategy_core_r4"
    core_id = "R4"
