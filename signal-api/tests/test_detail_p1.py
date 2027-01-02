"""종목 상세 P1 서버 계약: 5축, 실측 차트, Bulls/Bears 선별, 문서 우선순위, 존재 확인 분리."""
from __future__ import annotations

import json
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from app.main import app
from fastapi.testclient import TestClient

from core.engine.judge.definitions import ALL_SCREEN_DEFS

from .conftest import store_write
from .llm_helpers import TOKEN, set_now

CODE = "000010"
client = TestClient(app, raise_server_exceptions=False)
HEADERS = {"X-Sig-Bora-Token": TOKEN}
NOW = "2026-12-28T17:00:00+09:00"


@pytest.fixture(autouse=True)
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.delenv("MUSE_DATA_DIR", raising=False)
    monkeypatch.setenv("SIGNAL_API_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SIG_BORA_INGEST_TOKEN", TOKEN)
    set_now(monkeypatch, NOW)

    def clock(value: str) -> type[datetime]:
        class FixedClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return datetime.fromisoformat(value).astimezone(tz)
        return FixedClock

    for module in ("app.services.stocks", "app.api.stocks", "app.services.deep_analysis"):
        monkeypatch.setattr(f"{module}.datetime", clock(NOW))
    return tmp_path


def algorithms() -> list[dict[str, Any]]:
    return [{
        "id": d.id, "kind": "core" if d.id.startswith("R") else "strategy" if d.id.startswith("P") else "condition",
        "name": d.name, "desc": d.desc, "tag": d.tag, "group": d.group,
        "computable": d.computable, "evidence": None, "exit": None,
        "matched_count": 0, "unknown_count": 0,
    } for d in ALL_SCREEN_DEFS]


def stock(**over: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "code": CODE, "name": "가나", "market": "KOSPI", "price": 9900, "pct_change": -1.0,
        "score": 88, "verdict": "매수", "stage": 3, "stage_name": "진입",
        "matched": ["R1", "K04", "K17"], "unknown": ["K25"],
        "core_parts": {"R1": [{"label": "저점권", "ok": True}, {"label": "거래량", "ok": None}]},
        "checklist": [{"label": "장대양봉", "ok": True}, {"label": "수렴", "ok": False}],
        "metrics": {"close": 9900, "ma5": 9800, "ma20": 9600, "ma60": 9200, "rsi": 61.5,
                    "foreign5": 12000, "organ5": 8000},
        "exclusions": [], "plan": {"rr": 2.0, "trade_allowed": True, "block_reasons": []},
        "base_date": "2026-12-24",
        "price_as_of": "2026-12-24T15:30:00+09:00", "price_source": "confirmed_close",
        "change_pct_verified": True,
    }
    body.update(over)
    return body


def write_screen(root: Path, row: dict[str, Any] | None = None) -> None:
    store_write(root, "judge_screen", {
        "generated_at": "2026-12-28T16:50:00+09:00", "algorithms": algorithms(),
        "stocks": [row or stock()], "failed": [],
    })
    store_write(root, "market_snapshot", {"generated_at": NOW, "tickers": {}})


def write_cache(root: Path, **items: Any) -> None:
    folder = root / "judge_cache"
    folder.mkdir(exist_ok=True)
    (folder / f"{CODE}.json").write_text(json.dumps({
        key: {"data": data, "fetched_at": NOW} for key, data in items.items()
    }))


# -- 5축 --------------------------------------------------------------------
def test_axis_covers_80_conditions_without_overlap(root: Path) -> None:
    from app.services.web_data import screen_with_scan

    body = screen_with_scan({
        "generated_at": "2026-12-28T16:50:00+09:00",
        "algorithms": algorithms(), "stocks": [stock()],
    })
    axes = Counter(a["axis"] for a in body["algorithms"])
    assert len(body["algorithms"]) == 80
    assert axes == {"trend": 49, "flow": 10, "momentum": 7, "value": 13, "risk": 1}
    by_id = {a["id"]: a["axis"] for a in body["algorithms"]}
    assert by_id["S1"] == by_id["R1"] == by_id["P23"] == by_id["K22"] == "trend"
    assert by_id["K03"] == by_id["K29"] == "flow"
    assert by_id["K30"] == by_id["K36"] == "momentum"
    assert by_id["K37"] == by_id["K49"] == "value"
    assert by_id["K50"] == "risk"


# -- Bulls/Bears 실제 입력 조립 ------------------------------------------------
def test_detail_bulls_bears_use_real_definitions_flow_and_documents(root: Path) -> None:
    write_screen(root)
    write_cache(
        root,
        trend=[{"bizdate": f"2026122{day}", "foreignerPureBuyQuant": "100",
                "organPureBuyQuant": "50", "individualPureBuyQuant": "-10"} for day in range(1, 6)],
        disclosure=[{"title": "자기주식취득결정", "datetime": "2026-12-28T16:00:00+09:00"}],
        news=[{"items": [{"title": "대형 공급계약 체결", "datetime": "202612281600"}]}],
    )
    body = client.get(f"/api/stocks/{CODE}?view=detail").json()
    bulls, bears = body["bulls"], body["bears"]
    assert 1 <= len(bulls) <= 3 and 1 <= len(bears) <= 3
    # 필수 조건 충족이 1순위, 실제 정의 이름이 들어간다.
    assert "필수 조건 충족" in bulls[0] and "R1" in bulls[0]
    assert any("동반 순매수" in text for text in bulls)
    # 필수 조건 미충족(R5 등)이 반대 근거에 실제 이름으로 들어간다. unknown(K25)은 근거가 아니다.
    assert any("필수 조건 미충족" in text for text in bears)
    assert not any("K25" in text or "연기금" in text for text in bulls + bears)
    # 계좌·투표수 같은 금지 자료가 없다.
    assert not any(word in text for text in bulls + bears for word in ("보유", "평단", "잔고", "표"))
    # 기존 조회 계약에는 찬반을 강제하지 않는다.
    assert "bulls" not in client.get(f"/api/stocks/{CODE}").json()


def test_bulls_bears_blocked_held_and_bad_disclosure_first(root: Path) -> None:
    from app.services.stocks import select_bulls_bears

    row = stock(
        matched=[], unknown=["R1"],
        exclusions=["RSI 70↑ 과열주"],
        plan={"rr": 1.0, "trade_allowed": False,
              "block_reasons": ["제외 조건: RSI 70↑ 과열주", "손익비 부족"]},
        metrics={"close": 9900, "ma5": 9700, "ma20": 10100, "rsi": 74.0,
                 "foreign5": -3000, "organ5": -2000},
    )
    bulls, bears = select_bulls_bears(
        row, algorithms(), summary={"held": True},
        disclosures=["유상증자결정"], news=["실적 부진 우려"],
    )
    assert bears[0].startswith("차단 사유")
    assert any("미검토" in text for text in bears)
    # 같은 제외 사유가 차단 사유와 중복되지 않는다.
    assert sum("과열" in text for text in bears) == 1
    assert len(bears) <= 3
    # 근거가 없으면 빈 배열이다. 문장을 만들지 않는다.
    assert bulls == [] or all("확인 불가" not in text for text in bulls)


def test_bulls_bears_empty_stock_is_empty_not_invented(root: Path) -> None:
    from app.services.stocks import select_bulls_bears

    row = stock(matched=[], unknown=[d.id for d in ALL_SCREEN_DEFS],
                core_parts={}, checklist=[], metrics={}, exclusions=[], plan=None)
    bulls, bears = select_bulls_bears(row, algorithms(), summary=None, disclosures=[], news=[])
    assert bulls == [] and bears == []


def test_existence_check_does_not_run_selection(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import stocks

    write_screen(root)
    monkeypatch.setattr(stocks, "select_bulls_bears",
                        lambda *a, **k: pytest.fail("존재 확인에서 선별 실행"))
    monkeypatch.setattr(stocks, "screen_with_scan",
                        lambda *a, **k: pytest.fail("존재 확인에서 전체 조립 실행"))
    assert stocks.stock_exists(CODE) is True
    assert stocks.stock_exists("999999") is False
    # PATCH·뉴스 존재 확인도 같은 경로를 쓴다(선별 호출 0회).
    response = client.get(f"/api/stocks/{CODE}/news", headers=HEADERS)
    assert response.status_code == 200


# -- 실측 차트 ----------------------------------------------------------------
def test_chart_volume_null_and_zero_are_distinct(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import deep_analysis

    raw = [
        {"localDate": "20261224", "openPrice": 100, "highPrice": 110, "lowPrice": 90,
         "closePrice": 105, "accumulatedTradingVolume": 0},
        {"localDate": "20261228", "closePrice": 108},  # OHLC·거래량 결측이어도 종가는 유지
        {"localDate": "20261229", "closePrice": None, "accumulatedTradingVolume": 10},
        {"localDate": "20261223", "closePrice": "9,900", "accumulatedTradingVolume": "1,234"},
    ]
    bars = deep_analysis.chart_bars(raw)
    assert bars == [
        {"date": "20261223", "close": 9900, "volume": 1234},
        {"date": "20261224", "close": 105, "volume": 0},
        {"date": "20261228", "close": 108, "volume": None},
    ]


def test_chart_collect_keeps_up_to_119_bars(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.services import deep_analysis

    raw = [{"localDate": f"2026{month:02d}{day:02d}", "closePrice": 100 + i,
            "accumulatedTradingVolume": i}
           for i, (month, day) in enumerate(
               (m, d) for m in range(1, 13) for d in range(1, 29))][:200]

    class Collector:
        def fetch_chart(self, *args: Any) -> list:
            return raw

    monkeypatch.setattr(deep_analysis, "create_judge_collector", lambda **k: Collector())
    body = deep_analysis.collect(CODE, "chart")
    assert body is not None and len(body["data"]) == 119
    assert body["data"][-1]["close"] == 100 + 199


# -- 공시·뉴스 우선순위 ---------------------------------------------------------
def test_document_priority_before_limit_and_amount_slot(root: Path) -> None:
    from app.services import deep_analysis

    disclosures = [{"title": f"일반 공시 {i}", "datetime": f"2026-12-28T1{i}:00:00+09:00"}
                   for i in range(6)]
    disclosures.append({"title": "유상증자결정", "datetime": "2026-12-20T09:00:00+09:00"})
    items = deep_analysis._items(disclosures, "disclosure", CODE, False)
    assert len(items) == 5
    assert items[0]["title"] == "유상증자결정" and items[0]["importance"]
    assert items[0]["amount"] is None  # 금액 슬롯은 미제공

    news = [{"items": [
        {"title": f"일반 뉴스 {i}", "datetime": f"202612281{i}00"} for i in range(6)
    ] + [{"title": "흑자전환 성공", "datetime": "202612200900"}]}]
    items = deep_analysis._items(news, "news", CODE, False)
    assert len(items) == 5
    assert items[0]["title"] == "흑자전환 성공"
    assert items[0]["sentiment"] == "긍정"


def test_bulls_bears_without_judged_stock_uses_documents(root: Path) -> None:
    from app.services.stocks import select_bulls_bears

    bulls, bears = select_bulls_bears(
        None, algorithms(), summary=None,
        disclosures=["자기주식소각결정"], news=["대형 수주 성공"],
    )
    assert any("자기주식" in text for text in bulls)
    assert bears == []
