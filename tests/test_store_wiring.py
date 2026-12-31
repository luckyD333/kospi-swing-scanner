"""배치 생산자·소비자가 실제로 core.store(SQLite+호환 파일)를 쓰는지 확인한다."""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from core.judge_screen_file import load_judge_screen
from core.store import Store, StoreError, StoreNotFoundError

KST = ZoneInfo("Asia/Seoul")
SCREEN = {
    "schema_version": "1.0",
    "generated_at": "2026-12-30T15:30:00+09:00",
    "universe": {"count": 1},
    "algorithms": [],
    "stocks": [{"code": "005930", "score": 80}],
    "failed": [],
}


def test_build_judge_마감본과_원장_조회(tmp_path: Path) -> None:
    from scripts.build_judge import _is_settled, save_history

    data_dir = tmp_path / "data"
    now = datetime(2026, 12, 30, 16, 10, tzinfo=KST)  # 수요일 거래일 마감 뒤
    saved = save_history(data_dir, SCREEN, {"005930": {"metrics": {}}}, now)
    assert saved == data_dir / "judge_history" / "2026-12-30.json"
    store = Store(data_dir)
    assert store.db_path.exists()
    saved.unlink()
    assert store.read("judge_history", "2026-12-30")["inputs"] == {"005930": {"metrics": {}}}

    # 계획 원장이 DB에만 있어도 정산 여부를 읽는다.
    store.write("plan_ledger", {"last_run_date": "2026-12-30"}, indent=None)
    store.compat_path("plan_ledger").unlink()
    assert _is_settled(data_dir, "2026-12-30") is True
    # 정산한 마감본은 교체하지 않는다.
    assert save_history(data_dir, SCREEN, {}, now) is None


def test_judge_screen_DB만으로_읽기(tmp_path: Path) -> None:
    store = Store(tmp_path / "data")
    store.write("judge_screen", SCREEN, indent=None)
    store.compat_path("judge_screen").unlink()
    assert load_judge_screen(tmp_path / "data" / "judge_screen.json") == SCREEN


def test_collect_live_부분_갱신이_DB와_파일에_함께(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scripts import collect_live

    data_dir = tmp_path / "data"
    store = Store(data_dir)
    store.write("market_snapshot", {
        "generated_at": "2026-12-31T10:31:00+09:00",
        "source": {"collected_at": "2026-12-31T10:31:00+09:00"},
        "market_indices": {"kospi": {"value": 4000.0, "change_pct": 0.1}},
        "tickers": {"005930": {"current_price": 10000}, "000660": {"current_price": 20000}},
    })
    monkeypatch.setattr(collect_live, "DATA_DIR", data_dir)
    monkeypatch.setattr(collect_live, "SNAPSHOT_PATH", data_dir / "market_snapshot.json")
    monkeypatch.setattr(collect_live, "_load_signal_tickers", lambda: ["005930"])
    monkeypatch.setattr(
        collect_live, "_fetch_market_indices",
        lambda today: {"kospi": {"value": 4010.0, "change_pct": 0.3}},
    )
    monkeypatch.setattr(
        collect_live, "_fetch_current_prices",
        lambda tickers: {"005930": {"current_price": 10100, "change_pct": 1.0}},
    )
    monkeypatch.setattr("core.fear_greed_peers.refresh_peers", lambda *args: False)
    collect_live.main()

    store.compat_path("market_snapshot").unlink()
    snapshot = store.read("market_snapshot")
    assert snapshot["tickers"]["005930"]["current_price"] == 10100
    assert snapshot["tickers"]["000660"]["current_price"] == 20000
    assert snapshot["market_indices"]["kospi"]["value"] == 4010.0


def test_plan_ledger_마감본_DB만으로_읽기(tmp_path: Path) -> None:
    from datetime import date

    from scripts.plan_ledger import load_history

    store = Store(tmp_path / "data")
    payload = {**SCREEN, "date": "2026-12-31", "inputs": {}}
    store.write("judge_history", payload, "2026-12-31", indent=None)
    store.compat_path("judge_history", "2026-12-31").unlink()
    assert load_history(tmp_path / "data", date(2026, 12, 31)) == payload
    assert load_history(tmp_path / "data", date(2026, 12, 30)) is None


def test_전체와_장중_동시_저장_100회(tmp_path: Path) -> None:
    store = Store(tmp_path, batch=True)
    signals = {"signals": [{"ticker": "005930"}]}
    store.write("judge_screen", SCREEN)
    store.write("signals", signals)
    start = datetime(2026, 12, 30, 9, tzinfo=KST)

    def market(price, per, quoted):
        """실제 수집처럼 지수마다 받은 시각 quoted_at 을 붙인다(scripts/collect.py 의 _fetch_market_indices)."""
        return {
            "tickers": {"005930": {"current_price": price, "change_pct": price, "per": per}},
            "market_indices": {"kospi": {"value": price, "quoted_at": quoted}},
        }

    store.save_market(market(1, 0, start.isoformat()), start.isoformat(), full=True)
    with ThreadPoolExecutor(2) as pool:
        for i in range(1, 101):
            full = start + timedelta(minutes=i)
            live = (full + timedelta(seconds=1 if i % 2 else -1)).isoformat()
            # 전체 수집은 봉 수집을 시작한 뒤에 지수를 받으므로 장중 값보다 늘 늦다.
            quoted = (full + timedelta(seconds=2)).isoformat()
            partial = market(20, 0, live)
            partial["tickers"]["005930"].pop("per")
            partial["tickers"]["000660"] = {"current_price": 3}
            a = pool.submit(store.save_market, market(10, i, quoted), full.isoformat(), full=True)
            b = pool.submit(Store(tmp_path, batch=True).save_market, partial, live, full=False)
            a.result()
            b.result()
            snapshot = store.read("market_snapshot")
            assert snapshot == json.loads((tmp_path / "market_snapshot.json").read_text())
            value = 20 if i % 2 else 10
            expected = {"current_price": value, "change_pct": value, "per": i}
            if i % 2:
                expected["quoted_at"] = live
            assert snapshot["tickers"] == {"005930": expected}
            # 지수는 현재가와 달리 받은 시각으로 비교하므로 늘 전체 수집 값이 남는다.
            assert snapshot["market_indices"]["kospi"] == {"value": 10, "quoted_at": quoted}
            assert store.read("judge_screen") == SCREEN
            assert store.read("signals") == signals


def test_손상_DB에서도_배치는_파일을_저장하고_수신은_실패(tmp_path, caplog):
    store = Store(tmp_path, batch=True)
    store.db_path.write_bytes(b"broken")
    for kind in ("judge_screen", "signals", "paper_trading", "plan_ledger"):
        path = store.write(kind, {"kind": kind})
        assert store.read(kind) == json.loads(path.read_text()) == {"kind": kind}
    snapshot = {"tickers": {"005930": {"current_price": 1}}, "market_indices": {}}
    store.save_market(snapshot, "2026-12-30T10:00:00+09:00", full=True)
    store.save_market({"tickers": {"005930": {"current_price": 2}}}, "2026-12-30T10:01:00+09:00", full=False)
    assert store.read("market_snapshot")["tickers"]["005930"]["current_price"] == 2
    assert "SQLite 기록 실패" in caplog.text
    assert "SQLite 시세 저장 실패" in caplog.text
    with pytest.raises(StoreError):
        Store(tmp_path).write("muse_results", {"history": []})


def test_전체_수집_지수는_받은_시각으로_비교한다(tmp_path):
    """봉 수집을 시작한 뒤에 받은 전체 수집 지수는 그 사이의 장중 지수에 밀리지 않는다."""
    store = Store(tmp_path)
    day = "2026-12-30T"
    store.save_market({
        "market_indices": {"kospi": {"value": 100, "quoted_at": f"{day}09:00:00+09:00"}},
        "tickers": {"005930": {"current_price": 1000}},
    }, f"{day}09:00:00+09:00", full=True)
    # 전체 수집이 10:00 에 봉 수집을 시작한 사이 장중 수집이 10:05 값을 저장한다.
    store.save_market({
        "market_indices": {"kospi": {"value": 105, "quoted_at": f"{day}10:05:00+09:00"}},
        "tickers": {"005930": {"current_price": 1050, "change_pct": 5.0}},
    }, f"{day}10:05:00+09:00", full=False)
    store.save_market({
        "market_indices": {"kospi": {"value": 110, "quoted_at": f"{day}10:10:00+09:00"}},
        "tickers": {"005930": {"current_price": 1100, "change_pct": 10.0}},
    }, f"{day}10:00:00+09:00", full=True)
    snapshot = store.read("market_snapshot")
    assert snapshot["market_indices"]["kospi"]["value"] == 110
    # 전체 수집의 현재가는 봉 수집 시작 시각(10:00)으로 비교하므로 10:05 장중 값이 남는다.
    assert snapshot["tickers"]["005930"]["current_price"] == 1050

    # 전체 수집보다 먼저 받은 장중 지수가 뒤늦게 저장돼도 110 을 밀어내지 못한다.
    store.save_market({
        "market_indices": {"kospi": {"value": 109, "quoted_at": f"{day}10:09:50+09:00"}},
    }, f"{day}10:09:50+09:00", full=False)
    assert store.read("market_snapshot")["market_indices"]["kospi"]["value"] == 110


def test_DB도_파일도_못_읽으면_배치가_자료_없음으로_보지_않는다(tmp_path, caplog):
    """조회 실패를 자료 없음으로 바꾸면 배치가 가상 계좌와 원장을 새로 만들어 이력을 덮어쓴다."""
    store = Store(tmp_path, batch=True)
    store.write("paper_trading", {"last_run_date": "2026-12-01"}, indent=None)
    store.db_path.write_bytes(b"broken")
    assert store.read("paper_trading") == {"last_run_date": "2026-12-01"}
    assert "SQLite 조회 실패" in caplog.text

    store.compat_path("paper_trading").unlink()
    with pytest.raises(StoreError):
        store.read("paper_trading")
    # 첫 실행(DB 파일 자체가 없음)은 지금처럼 자료 없음이다.
    store.db_path.unlink()
    with pytest.raises(StoreNotFoundError):
        store.read("paper_trading")


def test_전체_수집에서_빠진_지수는_같거나_늦게_받은_값만_유지(tmp_path):
    store = Store(tmp_path)
    start = "2026-12-30T09:02:00+09:00"
    later = "2026-12-30T09:03:00+09:00"
    store.save_market({"market_indices": {"old": {"value": 1}}}, "2026-12-30T09:00:00+09:00", full=True)
    indices = {"kospi": {"value": 3, "quoted_at": later}, "kosdaq": {"value": 2, "quoted_at": start}}
    store.save_market({"market_indices": indices}, later, full=False)
    store.save_market({"market_indices": {}}, start, full=True)
    assert store.read("market_snapshot")["market_indices"] == indices
    with store._connect() as conn:
        row = conn.execute("SELECT value FROM store_meta WHERE key='market_times'").fetchone()
        assert json.loads(row[0])["market_indices"] == {"kospi": later, "kosdaq": start}


@pytest.mark.parametrize("broken", ["{", "[]", '{"tickers": null}', '{"tickers": {"005930": "oops"}}'])
def test_수신_시각_손상시_배치_파일_저장(tmp_path, caplog, broken):
    store = Store(tmp_path, batch=True)
    stamp = "2026-12-30T09:00:00+09:00"
    store.save_market({"tickers": {}}, stamp, full=True)
    with store._connect() as conn:
        conn.execute("UPDATE store_meta SET value=? WHERE key='market_times'", (broken,))
    snapshot = {"tickers": {"005930": {"current_price": 1}}, "market_indices": {}}
    store.save_market(snapshot, stamp, full=True)
    assert json.loads(store.compat_path("market_snapshot").read_text()) == snapshot
    store.save_market({"tickers": {"005930": {"current_price": 2}}}, stamp, full=False)
    assert json.loads(store.compat_path("market_snapshot").read_text())["tickers"]["005930"]["current_price"] == 2
    assert caplog.text.count("SQLite 시세 저장 실패") == 2
