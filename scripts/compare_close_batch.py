"""두 코드의 마감 배치를 같은 입력과 같은 시각으로 실행하고 결과 JSON 의 항목별 차이를 출력한다.

사용:
    # 외부 응답을 한 번 받아 녹화한다. 그 거래일의 마감 뒤부터 다음 거래일 개장 전까지만 실행한다
    python scripts/compare_close_batch.py --record 2026-12-30

    # 시작 커밋과 작업 폴더(커밋하지 않은 변경 포함)를 비교한다. 가장 최근 녹화를 쓴다
    python scripts/compare_close_batch.py
    python scripts/compare_close_batch.py --base 1c812e1 --new HEAD

종료 코드: 0 차이 없음, 1 차이 있음, 2 비교할 수 없음(단계 실패, 녹화에 없는 요청, 비어 있는 결과 등).

각 코드를 별도 임시 폴더에 꺼내 그 코드의 deploy/close.sh(판정, 수집, 스캔, 가상 계좌, 계획 원장)를 실행한다.
시계 고정과 녹화 재생은 close_batch_replay.py 가 맡는다. 녹화는 저장소 밖(~/.cache/kospi-swing-scanner-compare)에
두고 입력(data/, .cache/, 미리 만든 계좌와 원장)과 응답을 함께 담는다. 작업 폴더의 data/ 와 .cache/ 는 읽기만 한다.

비교 대상은 data/ 와 .cache/ 의 모든 JSON 이다. 목록의 순서와 숫자의 형식(1 과 1.0)도 비교한다.
parquet, SQLite, Markdown 파일은 비교하지 않는다.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

RECORDINGS = Path.home() / ".cache" / "kospi-swing-scanner-compare"
START_COMMIT = "1c812e1"
STATE_DIRS = ("data", ".cache")
MAX_PRINTED = 200

# 비교에서 빼는 항목의 이름과 이유. 생성 시각과 수집 시각만 넣을 수 있다.
# 지금은 비어 있다. 시계를 고정해서 generated_at, collected_at, fetched_at 같은 시각도 두 코드에서 같아야 한다.
EXCLUDED_ITEMS: dict[str, str] = {}

# 이번 실행이 새로 썼고 비어 있지 않아야 하는 결과. {day} 는 기준 거래일이다
REQUIRED_RESULTS = {
    "data/judge_screen.json": "stocks",
    "data/judge_history/{day}.json": "stocks",
    "data/market_snapshot.json": "tickers",
    "data/signals.json": "signals",
    "data/paper_trading.json": "accounts",
    "data/plan_ledger.json": "active",
}

# 미리 만든 계좌와 원장에 쓰는 종목. 거래정지가 드문 대형주다
SEED_STOCKS = {
    "005930": "삼성전자", "000660": "SK하이닉스", "005380": "현대차",
    "035420": "NAVER", "035720": "카카오", "068270": "셀트리온",
}


class CompareError(Exception):
    """비교할 수 없다. 차이 0건으로 보이면 안 되므로 종료 코드 2 로 끝낸다."""


# ---------------------------------------------------------------- 결과 비교


def _identity(item: Any) -> str | None:
    """목록 안에서 항목을 가리키는 이름. 종목이 끼어들어도 뒤의 항목이 모두 다르다고 나오지 않게 한다."""
    if not isinstance(item, dict):
        return None
    strategy = item.get("strategy")
    parts = [
        item.get("code") or item.get("ticker"), item.get("name"),
        strategy.get("id") if isinstance(strategy, dict) else strategy,
        *(item.get(k) for k in ("id", "no", "key", "date", "signal_date", "entry_date", "exit_date")),
    ]
    return " ".join(str(p) for p in parts if isinstance(p, (str, int))) or None


def _named(items: list[Any]) -> dict[str, Any] | None:
    names = [_identity(item) for item in items]
    return None if None in names or len(set(names)) != len(names) else dict(zip(names, items, strict=True))


def differences(base: Any, new: Any, path: str = "") -> Iterator[str]:
    """항목별 차이를 '위치: 이전 값 → 새 값' 으로 돌려준다."""
    if isinstance(base, dict) and isinstance(new, dict):
        for key in [*base, *(k for k in new if k not in base)]:
            if key in EXCLUDED_ITEMS:
                continue
            here = f"{path}.{key}" if path else str(key)
            if key not in new:
                yield f"{here}: 새 결과에 없음 (이전 값 {_short(base[key])})"
            elif key not in base:
                yield f"{here}: 새 결과에만 있음 ({_short(new[key])})"
            else:
                yield from differences(base[key], new[key], here)
    elif isinstance(base, list) and isinstance(new, list):
        named_base, named_new = _named(base), _named(new)
        if named_base is not None and named_new is not None:
            common_base = [n for n in named_base if n in named_new]
            common_new = [n for n in named_new if n in named_base]
            for name in named_base:
                if name not in named_new:
                    yield f"{path}[{name}]: 새 결과에 없음"
            for name in named_new:
                if name not in named_base:
                    yield f"{path}[{name}]: 새 결과에만 있음"
            if common_base != common_new:
                at = next(i for i, (a, b) in enumerate(zip(common_base, common_new, strict=True)) if a != b)
                yield f"{path}: 순서가 다름 ({at + 1}번째: {common_base[at]} → {common_new[at]})"
            for name in common_base:
                yield from differences(named_base[name], named_new[name], f"{path}[{name}]")
            return
        if len(base) != len(new):
            yield f"{path}: 개수가 다름 ({len(base)} → {len(new)})"
        for index, (a, b) in enumerate(zip(base, new, strict=False)):
            yield from differences(a, b, f"{path}[{index}]")
    elif repr(base) != repr(new):  # 1 과 1.0, 1 과 true 를 구분하고 NaN 끼리는 같게 본다
        yield f"{path}: {_short(base)} → {_short(new)}"


def _short(value: Any) -> str:
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= 120 else text[:117] + "..."


def _count_items(value: Any) -> int:
    children = value.values() if isinstance(value, dict) else value if isinstance(value, list) else None
    return 1 if children is None else sum(map(_count_items, children))


def _json_files(root: Path) -> dict[str, Path]:
    return {
        str(path.relative_to(root)): path
        for name in STATE_DIRS for path in sorted((root / name).rglob("*.json"))
    }


def _read(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CompareError(f"결과를 읽을 수 없음: {path} ({exc})") from exc


def compare_results(base: Path, new: Path) -> int:
    """두 결과 폴더의 차이 건수. 차이와 비교한 양을 출력한다."""
    base_files, new_files = _json_files(base), _json_files(new)
    found: list[str] = []
    files = items = 0
    for name in sorted(base_files.keys() | new_files.keys()):
        if name not in new_files or name not in base_files:
            found.append(f"{name}: {'새 결과' if name not in new_files else '이전 결과'}에 파일이 없음")
            continue
        before, after = _read(base_files[name]), _read(new_files[name])
        files, items = files + 1, items + _count_items(before)
        found.extend(f"{name} {line}" for line in differences(before, after))
    for line in found[:MAX_PRINTED]:
        print(line)
    if len(found) > MAX_PRINTED:
        print(f"... 나머지 {len(found) - MAX_PRINTED}건 생략")
    print(f"비교한 파일 {files}개, 항목 {items:,}개. 비교에서 뺀 항목: {', '.join(EXCLUDED_ITEMS) or '없음'}")
    print(f"차이 {len(found)}건")
    return len(found)


# ---------------------------------------------------------------- 배치 실행


def _git(*args: str) -> bytes:
    return subprocess.run(["git", "-C", str(REPO_ROOT), *args], check=True, capture_output=True).stdout


def checkout(source: str, target: Path) -> None:
    """source 가 폴더면 커밋하지 않은 변경까지 복사하고, 아니면 그 커밋을 꺼낸다. 작업 트리는 바꾸지 않는다."""
    target.mkdir(parents=True)
    if Path(source).is_dir():
        root = Path(source).resolve()
        names = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            check=True, capture_output=True,
        ).stdout.decode().split("\0")
        for name in filter(None, names):
            if (root / name).is_file():  # 지웠지만 아직 커밋하지 않은 파일은 건너뛴다
                (target / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(root / name, target / name)
        return
    archive = _git("archive", "--format=tar", source)
    subprocess.run(["tar", "-x", "-C", str(target)], input=archive, check=True)


def run_close_batch(source: str, recording: Path, now: datetime, work: Path, *, record: bool = False) -> None:
    """코드 하나의 마감 배치를 work 에서 실행한다. 실패와 녹화에 없는 요청은 CompareError."""
    checkout(source, work)
    for name in STATE_DIRS:
        shutil.rmtree(work / name, ignore_errors=True)
        shutil.copytree(recording / "input" / name, work / name)  # 파일 수정 시각을 유지한다
    hooks, logs = work / "compare_hooks", work / "compare_logs"
    hooks.mkdir()
    logs.mkdir()
    shutil.copy2(Path(__file__).with_name("close_batch_replay.py"), hooks / "sitecustomize.py")
    unrecorded = logs / "unrecorded.txt"
    # 셸의 환경 변수가 입력 경로나 결과를 바꾸지 않도록 필요한 것만 넘긴다
    env = {
        **{k: os.environ[k] for k in ("PATH", "HOME", "TMPDIR") if k in os.environ},
        "LANG": "ko_KR.UTF-8", "LC_ALL": "ko_KR.UTF-8", "TZ": "Asia/Seoul",
        "VENV_PYTHON": sys.executable, "LOG_DIR": str(logs),
        "PYTHONPATH": str(hooks), "PYTHONHASHSEED": "0", "PYTHONDONTWRITEBYTECODE": "1",
        "COMPARE_NOW": now.isoformat(), "COMPARE_RESPONSES": str(recording / "responses"),
        "COMPARE_UNRECORDED": str(unrecorded), "COMPARE_MODE": "record" if record else "replay",
    }
    clock = subprocess.run(
        [sys.executable, "-c", "import datetime; print(datetime.datetime.now().isoformat())"],
        cwd=work, env=env, capture_output=True, text=True,
    )
    if clock.stdout.strip() != now.replace(tzinfo=None).isoformat():
        raise CompareError(f"{source}: 시계를 고정하지 못함 {clock.stdout}{clock.stderr}")

    started = time.time()
    result = subprocess.run(["bash", "deploy/close.sh"], cwd=work, env=env, capture_output=True, text=True)
    if unrecorded.exists():
        addresses = sorted(set(unrecorded.read_text(encoding="utf-8").splitlines()))
        raise CompareError(f"{source}: 녹화에 없는 요청 {len(addresses)}건\n  " + "\n  ".join(addresses[:20]))
    if result.returncode:
        written = sorted(logs.glob("*.log"), key=lambda p: p.stat().st_mtime)
        tail = "\n".join(written[-1].read_text(encoding="utf-8").splitlines()[-15:]) if written else ""
        raise CompareError(
            f"{source}: 마감 배치 실패 (종료 코드 {result.returncode}, 마지막 로그 {written[-1].name if written else '없음'})\n"
            f"{result.stderr}{tail}"
        )
    print(f"{source}: {check_results(work, now.date(), started)}, {time.time() - started:.0f}초", flush=True)


def check_results(work: Path, day: date, started: float) -> str:
    """이번 실행이 결과를 모두 새로 썼고 체결과 청산이 일어났는지 확인하고 건수를 돌려준다."""
    results = {}
    for name, key in REQUIRED_RESULTS.items():
        path = work / name.format(day=day)
        if not path.exists() or path.stat().st_mtime < started:
            raise CompareError(f"이번 실행이 만들지 않은 결과: {path}")
        results[name] = _read(path)
        if not results[name].get(key):
            raise CompareError(f"비어 있는 결과: {path} ({key})")
    today = day.isoformat()
    accounts = results["data/paper_trading.json"]["accounts"].values()
    ledger = results["data/plan_ledger.json"]
    counts = {
        "계좌 체결": sum(r["entry_date"] == today for a in accounts for r in a["positions"] + a["trades"]),
        "계좌 청산": sum(r["exit_date"] == today for a in accounts for r in a["trades"]),
        "원장 체결": sum(r.get("fill_date") == today for r in ledger["active"] + ledger["trades"]),
        "원장 청산": sum(r["exit_date"] == today for r in ledger["trades"]),
    }
    if not all(counts.values()):
        raise CompareError(f"체결이나 청산이 일어나지 않음: {counts}")
    judged, signals = results["data/judge_screen.json"]["stocks"], results["data/signals.json"]["signals"]
    return ", ".join([
        f"판정 {len(judged)}종목", f"신호 {len(signals)}건", *(f"{name} {n}건" for name, n in counts.items()),
    ])


# ---------------------------------------------------------------- 녹화


def _fetch_bars(code: str, day: date) -> list[dict[str, Any]]:
    """기준 거래일까지의 최근 일봉 11개."""
    import requests

    response = requests.get(
        "https://api.finance.naver.com/siseJson.naver",
        params={
            "symbol": code, "requestType": 1, "timeframe": "day",
            "startTime": f"{day - timedelta(days=40):%Y%m%d}", "endTime": f"{day:%Y%m%d}",
        },
        headers={"User-Agent": "Mozilla/5.0"}, timeout=10,
    )
    response.raise_for_status()
    rows = json.loads(response.text.strip().replace("'", '"'))[1:]
    return [
        {"date": f"{r[0][:4]}-{r[0][4:6]}-{r[0][6:8]}", **dict(zip(("open", "high", "low", "close"), r[1:5], strict=True))}
        for r in rows
    ][-11:]


def seed_states(bars: dict[str, list[dict[str, Any]]], now: datetime) -> dict[str, dict[str, Any]]:
    """직전 거래일까지 정산한 계좌와 원장, 당일 AI 추천. 기준일에 체결과 모든 청산 사유가 일어난다."""
    from core import paper_trading, plan_ledger

    codes = list(SEED_STOCKS)
    previous = bars[codes[0]][-2]["date"]

    accounts = paper_trading.initial_state(previous)
    accounts["last_run_date"] = previous

    def plan(code: str) -> dict[str, Any]:
        """기준일에 손절가와 목표가에 닿지 않는 계획."""
        recent = bars[code]
        return {
            "stop": round(min(b["low"] for b in recent) * 0.9), "target": round(max(b["high"] for b in recent) * 1.1),
        }

    def order(code: str, **changes: Any) -> dict[str, Any]:
        return {
            "ticker": code, "name": SEED_STOCKS[code], "signal_date": previous, "score": 50.0,
            "entry": bars[code][-2]["close"], "holding_limit": 10, "breakout_line": None, **plan(code), **changes,
        }

    def hold(account: str, code: str, **changes: Any) -> None:
        close = bars[code][-2]["close"]
        quantity = paper_trading.BUDGET // close
        accounts["accounts"][account]["positions"].append({
            **order(code), "quantity": quantity, "avg_price": float(close), "entry_date": previous,
            "holding_days": 1, "close": float(close), **changes,
        })

    hold(paper_trading.ONE, codes[0], stop=bars[codes[0]][-1]["low"])
    hold(paper_trading.ONE, codes[1], target=bars[codes[1]][-1]["high"])
    hold(paper_trading.ONE, codes[2], entry_date=bars[codes[2]][0]["date"], holding_days=9)
    hold(paper_trading.R3, codes[3], breakout_line=round(bars[codes[3]][-1]["close"] * 1.1))
    hold(paper_trading.SIX, codes[4])
    accounts["accounts"][paper_trading.SIX]["pending_orders"].append(order(codes[5]))
    for account in accounts["accounts"].values():
        value = float(sum(p["close"] * p["quantity"] for p in account["positions"]))
        account["cash"] = float(paper_trading.INITIAL - value)
        account["equity_curve"].append({
            "date": previous, "equity": account["cash"] + value, "cash": account["cash"], "positions_value": value,
        })
    paper_trading.validate_state(accounts)

    ledger = plan_ledger.initial_state(bars[codes[0]][0]["date"])
    ledger["last_run_date"] = previous

    def record(code: str, signal: int = -2, **changes: Any) -> None:
        bar, following = bars[code][signal], bars[code][signal + 1]
        started = {} if signal == -2 else {
            "status": "open", "fill_date": following["date"], "fill_price": following["open"], "holding_days": 9,
        }
        ledger["active"].append({
            "code": code, "name": SEED_STOCKS[code], "signal_date": bar["date"], "status": "pending",
            "trade_allowed": True, "block_reasons": [], "entry": following["open"], **plan(code),
            "rr": 2.0, "target_estimated": False, "stage": 1, "score": 50, "signal_close": bar["close"],
            "input_hash": f"seed-{code}", **started, **changes,
        })

    record(codes[0], stop=bars[codes[0]][-1]["low"])
    record(codes[1], target=bars[codes[1]][-1]["high"])
    record(codes[2], signal=0)
    record(codes[3], trade_allowed=False, block_reasons=["미리 만든 차단 계획"])
    record(codes[4], entry=round(bars[codes[4]][-1]["low"] * 0.9))
    plan_ledger.validate_state(ledger)

    picks = [{"rank": 1, "code": codes[0], "name": SEED_STOCKS[codes[0]], "entry": None, "stop": None, "target": None}]
    muse = {"history": [{"edition": "close", "generated_at": now.isoformat(), "picks": picks}]}
    return {"paper_trading.json": accounts, "plan_ledger.json": ledger, "muse_results.json": muse}


def record_inputs(day: date, base: str, recording: Path, work: Path) -> None:
    """입력을 만들고 base 코드로 마감 배치를 한 번 실행하며 외부 응답을 저장한다.

    중간에 실패하면 다시 실행한다. 이미 받은 응답은 다시 요청하지 않는다.
    """
    now = datetime.fromisoformat(f"{day}T16:10:00+09:00")
    if (recording / "meta.json").exists():
        raise CompareError(f"이미 녹화가 있음: {recording}")
    if datetime.now(now.tzinfo) < now:
        raise CompareError(f"아직 {now} 이 되지 않음")
    if not (recording / "input").exists():
        bars = {code: _fetch_bars(code, day) for code in SEED_STOCKS}
        if any(len(b) != 11 or b[-1]["date"] != day.isoformat() for b in bars.values()):
            raise CompareError(f"{day} 은 거래일이 아니거나 일봉이 부족함")
        building = recording / "input.building"
        shutil.rmtree(building, ignore_errors=True)
        for name in STATE_DIRS:
            shutil.copytree(REPO_ROOT / name, building / name)
        for name, state in seed_states(bars, now).items():
            (building / "data" / name).write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        building.rename(recording / "input")
    (recording / "responses").mkdir(exist_ok=True)
    run_close_batch(base, recording, now, work, record=True)
    entries = [_read(path) for path in (recording / "responses").glob("*.json")]
    failed = [e["key"] for e in entries if "error" in e or e.get("status", 200) >= 400]
    (recording / "meta.json").write_text(json.dumps({"now": now.isoformat()}), encoding="utf-8")
    print(f"녹화 완료: {recording} (응답 {len(entries)}건, 그 가운데 실패 응답 {len(failed)}건)")
    for key in failed[:20]:
        print(f"  실패 응답: {key}")


# ---------------------------------------------------------------- 명령


def latest_recording() -> Path:
    found = sorted(RECORDINGS.glob("*/meta.json"))
    if not found:
        raise CompareError(f"녹화가 없음: {RECORDINGS} (--record 로 먼저 녹화)")
    return found[-1].parent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--base", default=START_COMMIT, help=f"기준 코드. 커밋이나 폴더 (기본: {START_COMMIT})")
    parser.add_argument("--new", default=str(REPO_ROOT), help="새 코드. 커밋이나 폴더 (기본: 이 작업 폴더)")
    parser.add_argument("--record", type=date.fromisoformat, metavar="YYYY-MM-DD", help="이 거래일의 마감 입력을 녹화한다")
    args = parser.parse_args(argv)
    try:
        with tempfile.TemporaryDirectory(prefix="compare-close-") as temporary:
            root = Path(temporary).resolve()
            if args.record:
                recording = RECORDINGS / args.record.isoformat()
                recording.mkdir(parents=True, exist_ok=True)
                record_inputs(args.record, args.base, recording.resolve(), root / "record")
                return 0
            recording = latest_recording().resolve()
            now = datetime.fromisoformat(_read(recording / "meta.json")["now"])
            print(f"녹화 {recording.name}, 고정한 시각 {now.isoformat()}", flush=True)
            with ThreadPoolExecutor(2) as executor:
                runs = [
                    executor.submit(run_close_batch, source, recording, now, root / name)
                    for source, name in ((args.base, "base"), (args.new, "new"))
                ]
            errors = [str(e) for e in (run.exception() for run in runs) if e]
            if errors:
                raise CompareError("\n".join(errors))
            return int(compare_results(root / "base", root / "new") > 0)
    except (CompareError, subprocess.CalledProcessError) as exc:
        print(f"비교할 수 없음: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
