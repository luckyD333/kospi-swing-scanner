"""기존 파일 이관·대조·복구(롤백) 테스트."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from core.store import Store
from core.store.migration import export_files, import_files, verify
from scripts.migrate_store import main as migrate_main

PAYLOADS: dict[tuple[str, str], dict] = {
    ("judge_screen", "current"): {
        "generated_at": "2026-12-31T15:30:00+09:00", "stocks": [{"code": "005930"}], "failed": [],
    },
    ("judge_history", "2026-12-31"): {
        "generated_at": "2026-12-31T16:10:00+09:00", "date": "2026-12-31",
        "stocks": [{"code": "005930"}], "failed": [], "inputs": {},
    },
    ("signals", "current"): {"generated_at": "g", "signals": [{"ticker": "005930"}]},
    ("signals_archive", "2026-12-31"): {"generated_at": "g", "signals": []},
    ("market_snapshot", "current"): {"generated_at": "g", "tickers": {"005930": {}}},
    ("muse_results", "current"): {"history": [{"source": "muse", "generated_at": "g", "picks": []}]},
    ("muse_market", "current"): {"history": [{"id": "a", "generated_at": "g"}]},
    ("llm_judgments", "005930"): {"code": "005930", "history": [
        {"judgment": {"id": "j1", "judged_at": "t"}, "result": {}, "received_at": "r"},
    ]},
    ("llm_latest", "005930"): {"code": "005930", "history_version": [1], "judgment": None},
    ("plan_judgments", "2026-12-31"): {"date": "2026-12-31", "history": [
        {"code": "005930", "input_hash": "h", "judged_at": "t"},
    ]},
    ("paper_trading", "current"): {"last_run_date": "2026-12-31", "accounts": {}},
    ("plan_ledger", "current"): {"last_run_date": "2026-12-31"},
    ("fear_greed_peers", "current"): {"checked_at": "t", "items": []},
    ("holding_recommendations", "current"): {"schema_version": "2.0"},
}


@pytest.fixture
def legacy(tmp_path: Path) -> Store:
    """SQLite 도입 전 상태: 호환 파일만 있는 데이터 디렉터리."""
    store = Store(tmp_path / "data", mode="file")
    for (kind, key), payload in PAYLOADS.items():
        store.write(kind, payload, key, indent=2)
    assert not store.db_path.exists()
    return Store(tmp_path / "data")


def test_전체_이관_대조_재실행(legacy: Store) -> None:
    result = import_files(legacy)
    assert result["errors"] == []
    assert len(result["imported"]) == len(PAYLOADS)
    assert verify(legacy) == {"checked": len(PAYLOADS), "mismatches": [], "db_only": []}

    again = import_files(legacy)  # 재실행해도 중복이 생기지 않는다
    assert again["imported"] == []
    assert len(again["unchanged"]) == len(PAYLOADS)
    assert verify(legacy)["mismatches"] == []

    for (kind, key), payload in PAYLOADS.items():
        legacy.compat_path(kind, key).unlink()
        assert legacy.read(kind, key) == payload


def test_그룹별_이관(legacy: Store) -> None:
    result = import_files(legacy, "accounts")
    assert sorted(result["imported"]) == [
        "fear_greed_peers/current", "holding_recommendations/current",
        "paper_trading/current", "plan_ledger/current",
    ]
    report = verify(legacy, "snapshots")
    assert report["checked"] == 5
    assert len(report["mismatches"]) == 5  # 아직 이관하지 않은 그룹


def test_복구_export_롤백(legacy: Store) -> None:
    import_files(legacy)
    # DB에만 있는 최신 정산이 파일로 복구된다.
    legacy.write("plan_ledger", {"last_run_date": "2027-01-04"}, indent=None)
    legacy.compat_path("plan_ledger").unlink()
    legacy.compat_path("judge_screen").unlink()

    result = export_files(legacy)
    assert "plan_ledger/current" in result["exported"]
    assert json.loads(legacy.compat_path("plan_ledger").read_text()) == {
        "last_run_date": "2027-01-04",
    }
    assert verify(legacy)["mismatches"] == []
    # file 모드로 되돌려도 같은 값을 읽는다.
    assert Store(legacy.data_dir, mode="file").read("plan_ledger") == {
        "last_run_date": "2027-01-04",
    }


def test_손상_파일은_보고하고_나머지는_이관(legacy: Store) -> None:
    legacy.compat_path("signals").write_text("{깨짐", encoding="utf-8")
    result = import_files(legacy)
    assert [e["kind"] for e in result["errors"]] == ["signals"]
    assert len(result["imported"]) == len(PAYLOADS) - 1
    mismatches = verify(legacy)["mismatches"]
    assert [(m["kind"], m["key"]) for m in mismatches] == [("signals", "current")]


def test_CLI_import_verify_export(legacy: Store, capsys: pytest.CaptureFixture) -> None:
    args = ["--data-dir", str(legacy.data_dir)]
    assert migrate_main(["verify", *args]) == 1  # 이관 전에는 어긋난다
    capsys.readouterr()
    assert migrate_main(["import", *args]) == 0
    assert migrate_main(["verify", *args]) == 0
    assert migrate_main(["export", "--group", "judgments", *args]) == 0
    capsys.readouterr()
