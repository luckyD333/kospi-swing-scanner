"""universe 판정 테스트가 함께 쓰는 요청 본문과 호출 함수."""
from __future__ import annotations

import json
from datetime import datetime
from typing import Any

import pytest
from app.main import app
from httpx import ASGITransport, AsyncClient, Response

TOKEN = "test-token"
CODE = "000010"
NOW = "2026-12-28T16:45:00+09:00"  # 월요일. 직전 거래일은 24일 목요일 (25일 휴장)
FILTER = {"passed": True, "win_prob": 70, "reason": "수급 개선"}
PRICE = {
    "action": "limit_pullback", "entryPrice": 10009, "chaseLimit": 10100, "stopPrice": 9591, "targetPrice": 10800,
    "excludeCode": None, "reason": "지지선이 가깝다", "win_prob": 55,
}
PRICE_SKIP = {
    "action": "skip", "entryPrice": None, "chaseLimit": None, "stopPrice": None, "targetPrice": None,
    "excludeCode": "support_unclear", "reason": "지지선이 불명확하다", "win_prob": 40,
}


def set_now(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(value).astimezone(tz)

    for module in ("llm_judgments", "llm_targets"):
        monkeypatch.setattr(f"app.api.{module}.datetime", FixedClock)


def judgment(code: str = CODE, **changes: Any) -> dict[str, Any]:
    changes.setdefault("state", {"stock": {"code": code}})
    return {
        "id": f"u-{code}", "code": code, "name": "가나", "source": "universe", "timeframe": "1D", "style": "swing",
        "filter": FILTER, "price": PRICE, "state_summary": "20일선 위",
        "judged_at": "2026-12-28T16:30:00+09:00", "expires_at": "2026-12-29T16:30:00+09:00",
        "input_hash": "0" * 64, "model": "test-model", "prompt_version": "v2", **changes,
    }


async def get(path: str, token: str | None = None) -> Response:
    headers = {} if token is None else {"X-Sig-Bora-Token": token}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.get(f"/api/{path}", headers=headers)


async def post_batch(*items: Any, token: str | None = TOKEN) -> Response:
    headers = {"Content-Type": "application/json", **({} if token is None else {"X-Sig-Bora-Token": token})}
    body = json.dumps({"judgments": list(items)})  # 짝 없는 surrogate 도 보낼 수 있게 ASCII 로 쓴다
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        return await client.post("/api/llm-judgments/batch", content=body, headers=headers)
