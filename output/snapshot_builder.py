# output/snapshot_builder.py
from __future__ import annotations
import logging
from datetime import datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo
from output.models import (
    MarketSnapshot, TickerSnapshot, Fundamentals, Flow, MarketIndexRaw
)

from core.store.files import read_parquet_file

logger = logging.getLogger(__name__)

KST = ZoneInfo("Asia/Seoul")
_LOOKBACK = 252  # 52주 = 약 252 거래일


_MARKET_CLOSE = time(15, 30)


def _close_at(day: str | None) -> str | None:
    """확정 일봉의 기준 시각. 거래일을 모르면 시각을 만들지 않는다."""
    try:
        date = datetime.strptime(str(day), "%Y-%m-%d").date()
    except ValueError:
        return None
    return datetime.combine(date, _MARKET_CLOSE, KST).isoformat()


def _observed_at(value: object) -> str | None:
    """분봉 시각. 시간대가 없으면 KST 로 본다(parquet index 는 KST 벽시계다)."""
    try:
        at = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return (at.replace(tzinfo=KST) if at.tzinfo is None else at.astimezone(KST)).isoformat()


def _change(price: float, prev_close: float | None) -> float | None:
    """전일 종가 근거가 있을 때만 등락률. 실제 보합은 0.0, 미확인은 None 이다."""
    return round((price - prev_close) / prev_close * 100, 2) if prev_close else None


def build_market_snapshot(
    universe: dict,
    ohlcv_latest: dict[str, dict],
    market_indices: dict[str, dict],
    market_regime: dict | None = None,
    market_breadth: dict | None = None,
    market_axes: dict | None = None,
    fear_greed: dict | None = None,
    v_kospi: dict | None = None,
    market_phase: dict | None = None,
    signal_tickers: list[str] | None = None,
    cache_root: str | Path | None = None,
) -> MarketSnapshot:
    tickers: dict[str, TickerSnapshot] = {}
    for ticker, meta in universe.get("tickers", {}).items():
        ohlcv = ohlcv_latest.get(ticker, {})
        closes = ohlcv.get("close", [])
        highs  = ohlcv.get("high", [])
        lows   = ohlcv.get("low", [])
        vols   = ohlcv.get("volume", [])

        # tail(252) — 전체 이력 대신 최근 252거래일만 사용
        highs_52w = highs[-_LOOKBACK:] if highs else []
        lows_52w  = lows[-_LOOKBACK:]  if lows  else []

        # 분봉 raw 가 있으면 분봉 close 가 더 최신 — 우선 사용.
        # 단, current_price 가 분봉 EOD 일 때 change_pct/volume 도 일관 source 로
        # 재계산해야 함. 그렇지 않으면 1D parquet 의 장중 stale row 와 mismatch.
        minute_close = ohlcv.get("minute_close")
        if minute_close is not None:
            current_price = int(minute_close)
            # prev_close 결정: 1D 의 마지막 row 가 오늘이면 closes[-2] 가 어제 종가,
            # 아니면 closes[-1] 자체가 어제 종가.
            today_kst = datetime.now(KST).strftime("%Y-%m-%d")
            today_row_present = ohlcv.get("last_date") == today_kst
            prev_close: float | None = None
            if today_row_present and len(closes) >= 2:
                prev_close = float(closes[-2])
            elif not today_row_present and len(closes) >= 1:
                prev_close = float(closes[-1])
            last_chg = _change(current_price, prev_close)
            quoted_at = _observed_at(ohlcv.get("minute_close_at"))
            quote_source = "minute" if quoted_at else None
            # 분봉 누적 거래량 우선 (1D row 의 stale volume 회피)
            minute_volume = ohlcv.get("minute_volume_today")
            volume = int(minute_volume) if minute_volume is not None else (
                int(vols[-1]) if vols else 0
            )
        else:
            current_price = int(closes[-1]) if closes else 0
            volume = int(vols[-1]) if vols else 0
            # 등락은 실측 종가 두 개로만 계산한다. 보강 목록의 합성 0 은 쓰지 않는다.
            last_chg = _change(current_price, float(closes[-2])) if len(closes) >= 2 else None
            last_date = ohlcv.get("last_date")
            today_kst = datetime.now(KST)
            # 오늘 장중 일봉 row 는 확정 종가가 아니고 관측 시각도 알 수 없다.
            confirmed = last_date is not None and (
                last_date < today_kst.strftime("%Y-%m-%d") or today_kst.time() >= _MARKET_CLOSE
            )
            quoted_at = _close_at(last_date) if confirmed else None
            quote_source = "daily_close" if quoted_at else None

        high_52w = int(max(highs_52w)) if highs_52w else None
        low_52w  = int(min(lows_52w))  if lows_52w  else None

        market_cap_bil = meta.get("market_cap_bil")
        market_cap_krw = int(round(market_cap_bil * 1e8)) if market_cap_bil else None

        tickers[ticker] = TickerSnapshot(
            ticker=ticker,
            name=meta.get("name", ""),
            current_price=current_price,
            change_pct=last_chg,
            quoted_at=quoted_at,
            quote_source=quote_source,
            volume=volume,
            market_cap_krw=market_cap_krw,
            fundamentals=Fundamentals(
                per=meta.get("per"),
                per_negative=bool(meta.get("per_negative", False)),
                high_52w=high_52w,
                low_52w=low_52w,
            ),
            flow=Flow(
                foreign_ratio_pct=meta.get("foreign_pct"),
            ),
            external_links={"naver_finance": meta.get("naver_url", "")},
            rsi_by_tf=ohlcv.get("rsi_by_tf"),
        )

    # 안전망: universe 에 누락된 signal_tickers 를 disk 1D parquet 로 보강.
    # 호출 측 (collect.py) 의 universe 가 작게 들어가도 시그널 종목은 항상 포함.
    if signal_tickers and cache_root:
        cache_dir_1d = Path(cache_root) / "1D"
        for st in signal_tickers:
            if st in tickers:
                continue
            pq = cache_dir_1d / f"{st}.parquet"
            if not pq.exists():
                continue
            try:
                df = read_parquet_file(pq)
                if df.empty:
                    continue
                last_close = int(df["close"].iloc[-1])
                last_vol = int(df["volume"].iloc[-1]) if "volume" in df.columns else 0
                closes = df["close"].tolist()
                last_day = df.index[-1].strftime("%Y-%m-%d") if hasattr(df.index[-1], "strftime") else None
                quoted_at = _close_at(last_day)
                tickers[st] = TickerSnapshot(
                    ticker=st,
                    name="",
                    current_price=last_close,
                    change_pct=_change(last_close, float(closes[-2])) if len(closes) >= 2 else None,
                    quoted_at=quoted_at,
                    quote_source="supplement_close" if quoted_at else None,
                    volume=last_vol,
                    fundamentals=Fundamentals(),
                    flow=Flow(),
                )
            except Exception as e:
                logger.warning(f"snapshot 안전망 실패 ({st}): {e}")

    indices = {
        k: MarketIndexRaw(value=v["value"], change_pct=v["change_pct"], quoted_at=v.get("quoted_at"))
        for k, v in market_indices.items()
        if isinstance(v, dict) and "value" in v
    }

    now_kst = datetime.now(KST).isoformat()
    return MarketSnapshot(
        generated_at=now_kst,
        source={"collected_at": now_kst},
        market_indices=indices,
        tickers=tickers,
        market_regime=market_regime,
        market_breadth=market_breadth,
        market_axes=market_axes,
        fear_greed=fear_greed,
        v_kospi=v_kospi,
        market_phase=market_phase,
    )
