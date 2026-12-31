"""마감 배치 비교 도구 테스트. 작은 가짜 저장소로 실행하고 외부 네트워크를 쓰지 않는다."""
from __future__ import annotations

import base64
import hashlib
import json
import subprocess
from datetime import datetime
from pathlib import Path

import pandas as pd
import pytest
import yfinance

from core import paper_trading, plan_ledger
from core.plan_ledger import DayBar, TickerBars
from scripts import close_batch_replay as replay
from scripts import compare_close_batch as tool

DAY = "2026-12-30"
NOW = datetime.fromisoformat(f"{DAY}T16:10:00+09:00")
RECORDED_URL = "https://example.com/price?code=005930"

# 마감 배치의 결과 파일만 흉내 낸다. 외부 응답과 현재 시각이 결과에 들어간다
FAKE_BATCH = '''
import json, os
from datetime import datetime
from pathlib import Path
import requests

price = requests.get("https://example.com/price", params={"code": "005930"}).json()["price"]
now = datetime.now().isoformat()
assert now == "2026-12-30T16:10:00"
trade = {"code": "005930", "entry_date": "2026-12-30", "fill_date": "2026-12-30", "exit_date": "2026-12-30"}
stock = {"code": "005930", "name": "삼성전자", "plan": {"entry": price}}
Path("data/judge_history").mkdir()
for name, payload in {
    "judge_screen": {"generated_at": now, "stocks": [stock]},
    "judge_history/2026-12-30": {"stocks": [stock]},
    "market_snapshot": {"tickers": {"005930": {}}},
    "signals": {"signals": [stock]},
    "paper_trading": {"accounts": {"one": {"positions": [], "trades": [trade]}}},
    "plan_ledger": {"active": [{"code": "000660"}], "trades": [trade]},
}.items():
    Path(f"data/{name}.json").write_text(json.dumps(payload))
'''


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """커밋 하나가 있는 가짜 저장소. 도구가 이 저장소를 비교하게 한다."""
    root = tmp_path / "repo"
    (root / "deploy").mkdir(parents=True)
    (root / "deploy/close.sh").write_text('set -e\n"$VENV_PYTHON" batch.py > "$LOG_DIR/batch.log" 2>&1\n')
    (root / "batch.py").write_text(FAKE_BATCH)
    (root / ".gitignore").write_text("data/\n.cache/\n")
    for args in (["init", "-q"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t", "commit", "-qm", "t"]):
        subprocess.run(["git", "-C", str(root), *args], check=True)
    monkeypatch.setattr(tool, "REPO_ROOT", root)
    return root


@pytest.fixture
def recording(tmp_path, monkeypatch):
    folder = tmp_path / "recordings" / DAY
    for name in ("input/data", "input/.cache", "responses"):
        (folder / name).mkdir(parents=True)
    (folder / "meta.json").write_text(json.dumps({"now": NOW.isoformat()}))
    key = f"GET {RECORDED_URL}"
    (folder / "responses" / f"{hashlib.sha256(key.encode()).hexdigest()}.json").write_text(json.dumps({
        "key": key, "status": 200, "encoding": "utf-8", "headers": {},
        "body": base64.b64encode(b'{"price": 71000}').decode(),
    }))
    monkeypatch.setattr(tool, "RECORDINGS", folder.parent)


def _compare(repo: Path) -> int:
    return tool.main(["--base", "HEAD", "--new", str(repo)])


def test_same_code_has_no_difference_and_clock_is_fixed(repo, recording, capsys):
    assert _compare(repo) == 0
    assert "차이 0건" in capsys.readouterr().out
    assert not (repo / "data").exists()


def test_uncommitted_change_is_reported(repo, recording, capsys):
    (repo / "batch.py").write_text(FAKE_BATCH.replace('{"entry": price}', '{"entry": price + 100}'))
    assert _compare(repo) == 1
    out = capsys.readouterr().out
    assert "data/signals.json signals[005930 삼성전자].plan.entry: 71000 → 71100" in out


@pytest.mark.parametrize("error", [None, TimeoutError()])
def test_vix_recording_logs_failed_history(tmp_path, monkeypatch, error):
    class FakeTicker:
        ticker = "^VIX"

        def history(self, **options):
            if error:
                raise error
            return pd.DataFrame()

    log = tmp_path / "unrecorded.txt"
    monkeypatch.setenv("COMPARE_UNRECORDED", str(log))
    monkeypatch.setattr(replay, "RECORDING_MODE", True)
    monkeypatch.setattr(replay, "RECORDING", str(tmp_path))
    monkeypatch.setattr(yfinance, "Ticker", FakeTicker)
    replay._install_yfinance()

    with pytest.raises(replay.UnrecordedRequest):
        FakeTicker().history(period="5d")
    assert log.read_text().splitlines() == ['yfinance ^VIX history {"period": "5d"}']


def test_unrecorded_request_fails_even_if_product_swallows_it(repo, recording, capsys):
    (repo / "batch.py").write_text(FAKE_BATCH + '''
try:
    requests.get("https://example.com/new", params={"code": "000660"})
except Exception:
    pass
''')
    assert _compare(repo) == 2
    captured = capsys.readouterr()
    assert "GET https://example.com/new?code=000660" in captured.err
    assert "차이 0건" not in captured.out


@pytest.mark.parametrize(("old", "new", "message"), [
    ("import json, os", "raise SystemExit(3)", "마감 배치 실패"),
    ('"signals": [stock]', '"signals": []', "비어 있는 결과"),
    ('"market_snapshot":', '"other":', "만들지 않은 결과"),
    ('"exit_date": "2026-12-30"', '"exit_date": "2026-12-29"', "체결이나 청산이 일어나지 않음"),
])
def test_incomplete_run_is_not_reported_as_no_difference(repo, recording, capsys, old, new, message):
    assert old in FAKE_BATCH
    (repo / "batch.py").write_text(FAKE_BATCH.replace(old, new))
    assert _compare(repo) == 2
    captured = capsys.readouterr()
    assert message in captured.err
    assert "차이 0건" not in captured.out


def test_file_missing_on_one_side_is_difference(tmp_path, capsys):
    for name in ("base/data", "new/data"):
        (tmp_path / name).mkdir(parents=True)
    (tmp_path / "new/data/extra.json").write_text("{}")
    assert tool.compare_results(tmp_path / "base", tmp_path / "new") == 1
    assert "data/extra.json: 이전 결과에 파일이 없음" in capsys.readouterr().out


@pytest.mark.parametrize(("base", "new", "expected"), [
    ([{"code": "A"}, {"code": "B"}], [{"code": "B"}, {"code": "A"}], ["x: 순서가 다름 (1번째: A → B)"]),
    ([{"code": "A"}, {"code": "B"}], [{"code": "C"}, {"code": "A"}, {"code": "B"}], ["x[C]: 새 결과에만 있음"]),
    ([1, 2], [2, 1], ["x[0]: 1 → 2", "x[1]: 2 → 1"]),
    ([1], [1, 2], ["x: 개수가 다름 (1 → 2)"]),
    (1, 1.0, ["x: 1 → 1.0"]),
    (True, 1, ["x: true → 1"]),
    (None, 0, ["x: null → 0"]),
    ({"a": 1}, {}, ["x.a: 새 결과에 없음 (이전 값 1)"]),
    (float("nan"), float("nan"), []),
])
def test_differences(base, new, expected):
    assert list(tool.differences(base, new, "x")) == expected


def test_seed_states_fill_and_exit_on_the_day():
    days = [f"2026-12-{d}" for d in (15, 16, 17, 18, 21, 22, 23, 24, 28, 29, 30)]
    bars = {
        code: [
            {"date": day, "open": 10_000 + i, "high": 10_200 + i, "low": 9_800 + i, "close": 10_100 + i}
            for i, day in enumerate(days)
        ]
        for code in tool.SEED_STOCKS
    }
    states = tool.seed_states(bars, NOW)

    accounts = states["paper_trading.json"]
    paper_trading.advance(
        accounts, DAY, {code: b[-1] for code, b in bars.items()}, [], states["muse_results.json"]["history"], None,
        frozenset(bars),
    )
    paper_trading.validate_state(accounts)
    trades = [t for a in accounts["accounts"].values() for t in a["trades"]]
    assert sorted(t["reason"] for t in trades) == ["breakout", "expiry", "stop", "target"]
    assert [p["entry_date"] for p in accounts["accounts"][paper_trading.SIX]["positions"]] == [days[-2], DAY]
    assert len(accounts["accounts"][paper_trading.MUSE]["pending_orders"]) == 1

    ledger = states["plan_ledger.json"]
    history = {
        code: TickerBars({
            datetime.fromisoformat(b["date"]).date(): DayBar(b["open"], b["high"], b["low"], b["close"]) for b in rows
        }, NOW.date())
        for code, rows in bars.items()
    }
    plan_ledger.advance(ledger, DAY, None, history.__getitem__)
    plan_ledger.validate_state(ledger)
    assert sorted(t["reason"] for t in ledger["trades"]) == ["expiry", "stop", "target"]
    assert ledger["unfilled"] == {"allowed": 1, "blocked": 0}
    assert [r["status"] for r in ledger["active"]] == ["open"]
