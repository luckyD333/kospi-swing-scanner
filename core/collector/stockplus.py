"""증권플러스 V-KOSPI 수집. DATA_SOURCE 일괄 설정의 대상이 아닌 고정 공급처다."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

VKOSPI_CANDLES_URL = (
    "https://mweb-api.stockplus.com/api/securities/"
    "KOREA-O2901P/day_candles.json"
)


def fetch_v_kospi(target_date: str) -> dict | None:
    """증권플러스 일봉 JSON에서 V-KOSPI 정보용 snapshot을 만든다. 실패 시 None."""
    try:
        import requests

        target = datetime.strptime(target_date, "%Y%m%d").date()
        exclusive_to = (target + timedelta(days=1)).isoformat()
        response = requests.get(
            VKOSPI_CANDLES_URL,
            params={"limit": 100, "to": exclusive_to},
            headers={"User-Agent": "Mozilla/5.0"},
            timeout=5,
        )
        response.raise_for_status()
        rows = response.json().get("dayCandles", [])

        by_date: dict[str, tuple[float, dict]] = {}
        for row in rows:
            try:
                asof = datetime.fromisoformat(str(row["date"]).replace("Z", "+00:00")).date()
                price = float(row["tradePrice"])
            except (KeyError, TypeError, ValueError):
                continue
            if asof <= target and price > 0:
                by_date[asof.isoformat()] = (price, row)

        recent = sorted(by_date.items(), reverse=True)[:90]
        if len(recent) < 90:
            logger.warning(f"V-KOSPI 이력 부족: {len(recent)} < 90")
            return None

        asof, (value, latest) = recent[0]
        change_pct = float(latest["changePriceRate"]) * 100.0
        prices = [price for _, (price, _) in recent]
        percentile = sum(price <= value for price in prices) / len(prices) * 100.0
        return {
            "value": value,
            "change_pct": round(change_pct, 2),
            "asof": asof,
            "percentile_90d": round(percentile, 1),
            "status": "informational",
        }
    except Exception as e:
        logger.warning(f"V-KOSPI 수집 실패 (skip): {e}")
        return None
