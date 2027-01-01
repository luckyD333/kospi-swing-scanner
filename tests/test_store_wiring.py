"""배치 생산자·소비자가 실제로 core.store(SQLite+호환 파일)를 쓰는지 확인한다."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from core.judge_screen_file import load_judge_screen
from core.store import Store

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
