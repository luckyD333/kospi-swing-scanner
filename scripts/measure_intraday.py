"""장중 수집+스캔 1회 실행 시간 측정. 30분을 넘거나 실패하면 종료 코드 1.

실측 (운영 서버. 장중 cron 과 같은 명령을 실행하므로 신호 파일도 갱신된다):
    flock -n /tmp/kospi-scanner.lock .venv/bin/python scripts/measure_intraday.py

모의 (네트워크 없음. 기본 규모는 주식 116개 + ETF 90개 = 206개):
    .venv/bin/python scripts/measure_intraday.py --mock --latency-ms 200
    작은 표본 두 개를 임시 폴더에서 대기 없이 실행해 계산 시간과 요청 수를 외삽하고,
    요청은 순차 실행이므로 "요청 수 × 지연"을 더한다.
    --full 을 붙이면 외삽하지 않고 전체 종목을 실제로 계산한다. 측정 기록: docs/intraday_measurement.md
"""
from __future__ import annotations

import argparse
import json
import os
import random
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path
from unittest.mock import patch

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.data_fetch import DataClient  # noqa: E402
from core.data_sources.base import DailyDataSource  # noqa: E402
from core.dates import latest_business_day  # noqa: E402
from core.runner import ScanRunner  # noqa: E402

LIMIT_SECONDS = 30 * 60
# 외삽용 표본 종목 수. 첫 실행의 import 비용이 큰 표본에 붙도록 큰 쪽을 먼저 돌린다 (추정이 보수적이 됨)
SAMPLE_TOTALS = (50, 20)
COLLECT_ARGS = ["--market", "ALL", "--cache-root", ".cache", "--timeframes", "1D", "1h", "1m"]
SCAN_ARGS = [
    "--market", "ALL", "--strategy", "all", "--cache-root", ".cache", "--output-dir", "data", "--format", "signals_ui",
]


class MockSource(DailyDataSource):
    """기다리지 않고 요청 수만 세는 가짜 네이버. 같은 종목은 항상 같은 시세를 돌려준다."""

    name = "mock"

    def __init__(self, stocks: int, etfs: int, end: str):
        self.stocks = [f"{100 + i:06d}" for i in range(stocks)]
        self.etfs = [f"{400000 + i:06d}" for i in range(etfs)]
        self.end = pd.Timestamp(end)
        self.requests = 0
        self._bars: dict[tuple[str, str], pd.DataFrame] = {}

    def get_tickers(self, market: str, target_date: str) -> list[str]:
        self.requests += 1
        return list(self.etfs) if market == "ETF" else self.stocks + self.etfs

    def get_etf_list(self, target_date: str) -> set[str]:
        return set(self.etfs)

    def get_ticker_name(self, ticker: str) -> str:
        return f"KODEX 지수{ticker}" if ticker in self.etfs else f"종목{ticker}"

    def get_market_cap(self, market: str, target_date: str) -> pd.DataFrame:
        if market != "KOSPI":  # 모의 종목은 모두 KOSPI 다
            return pd.DataFrame()
        return pd.DataFrame({
            t: {"시가총액": 1e12, "종목명": self.get_ticker_name(t), "거래량": 1_000_000}
            for t in self.stocks + self.etfs
        }).T

    def get_fundamentals(self, market: str, target_date: str) -> pd.DataFrame:
        if market != "KOSPI":
            return pd.DataFrame()
        return pd.DataFrame({
            t: {"per": 10.0, "roe": 5.0, "foreign_pct": 10.0, "market_cap_bil": 10_000.0, "naver_url": ""}
            for t in self.stocks + self.etfs
        }).T

    def get_ohlcv(self, ticker: str, start: str, end: str, timeframe: str = "1D") -> pd.DataFrame:
        self.requests += 1
        key =(ticker, timeframe)
        if key not in self._bars:
            self._bars[key] = self._make_bars(ticker, timeframe)
        bars = self._bars[key]
        fmt = "%Y%m%d%H%M" if timeframe == "1m" else "%Y%m%d"
        return bars.loc[pd.to_datetime(start, format=fmt):pd.to_datetime(end, format=fmt)].copy()

    def _make_bars(self, ticker: str, timeframe: str) -> pd.DataFrame:
        if timeframe == "1m":  # 네이버 분봉은 최근 약 7일만 내려온다
            index = pd.DatetimeIndex([
                day + pd.Timedelta(hours=9, minutes=minute)
                for day in pd.bdate_range(end=self.end, periods=5) for minute in range(390)
            ])
            sigma = 0.001
        else:
            index = pd.bdate_range(end=self.end, periods=540)
            sigma = 0.02
        rng = random.Random(zlib.crc32(f"{ticker}{timeframe}".encode()))
        closes, price = [], 10_000.0
        for _ in index:
            price = max(1_000.0, price * (1 + rng.gauss(0, sigma)))
            closes.append(round(price))
        close = pd.Series(closes, index=index, dtype=float)
        open_ = close.shift(1).fillna(close)
        return pd.DataFrame({
            "open": open_,
            "high": pd.concat([open_, close], axis=1).max(axis=1) * (1 + sigma / 2),
            "low": pd.concat([open_, close], axis=1).min(axis=1) * (1 - sigma / 2),
            "close": close,
            "volume": [float(rng.randint(100_000, 2_000_000)) for _ in index],
        })


def _time_regime(cache_root: Path, stocks: list[str]) -> dict[str, float]:
    """시장 국면 계산 1회 시간. 대상 목록이 없으면 종전 상한(1D 100개, 1h 30개)으로 계산한다."""
    from core.decision import market_regime

    seconds = {}
    for label, allowed in (("capped_100_30", None), ("all_stocks", stocks)):
        started = time.monotonic()
        try:
            with patch.multiple(market_regime, _PROXY_MAX_TICKERS_1D=100, _PROXY_MAX_TICKERS_1H=30):
                market_regime.analyze_regime(cache_root, allowed_tickers=allowed)
        except ValueError:  # 표본이 10종목 미만이면 계산하지 않는다
            return {}
        seconds[label] = round(time.monotonic() - started, 2)
    return seconds


def run_mock(workdir: Path, stocks: int, etfs: int) -> list[dict]:
    """가짜 데이터로 수집+스캔을 두 번(캐시 없음/있음) 실행한다. 운영 데이터는 건드리지 않는다.

    compute_seconds 에는 요청 지연이 들어 있지 않다.
    """
    import cli
    from scripts import collect

    day = latest_business_day()
    source = MockSource(stocks, etfs, day)
    scanned: list[int] = []

    def client() -> DataClient:
        return DataClient(ticker_list_sources=[source], ohlcv_sources=[source])

    class RecordingRunner(ScanRunner):
        def run(self, *args, **kwargs):
            result = super().run(*args, **kwargs)
            scanned.append(result.universe_size)
            return result

    # 운영 명령(--market ALL)은 판정 파일이 필수이므로, 모든 주식이 판정 유니버스에 든 상태를 만든다
    judge = workdir / "judge_screen.json"
    judge.write_text(json.dumps({
        "generated_at": f"{day[:4]}-{day[4:6]}-{day[6:]}T16:30:00+09:00",
        "stocks": [],
        "failed": [{"code": code, "name": "", "reason": "모의"} for code in source.stocks],
    }), encoding="utf-8")
    (workdir / "weights.yml").write_text((ROOT / "weights.yml").read_text(encoding="utf-8"), encoding="utf-8")
    previous, runs = Path.cwd(), []
    os.chdir(workdir)
    try:
        with patch.object(collect, "DataClient", client), patch.object(cli, "DataClient", client), \
                patch.object(cli, "ScanRunner", RecordingRunner), \
                patch.object(collect, "_fetch_market_indices", return_value={}), \
                patch.object(collect, "_fetch_v_kospi", return_value=None), \
                patch.object(collect, "_fetch_market_phase", return_value=None), \
                patch.object(collect, "_fetch_kospi_close", return_value=None), \
                patch.object(collect, "_fetch_vix_history", return_value=None), \
                patch.dict(os.environ, {"JUDGE_SCREEN_PATH": str(judge)}):
            for label in ("캐시 없음", "캐시 있음"):
                before, started = source.requests, time.monotonic()
                with patch.object(sys, "argv", ["collect.py", *COLLECT_ARGS]):
                    collect.main()
                exit_code = cli.main(SCAN_ARGS)
                finished = time.monotonic()
                manifest = json.loads(Path(".cache/manifest.json").read_text(encoding="utf-8"))
                runs.append({
                    "label": label,
                    "stock_count": manifest["stock_count"],
                    "etf_count": manifest["etf_count"],
                    "requests": source.requests - before,
                    "compute_seconds": finished - started,
                    "scan_exit_code": exit_code,
                    "scanned_tickers": scanned[-1],
                })
            runs[-1]["regime_seconds"] = _time_regime(Path(".cache"), source.stocks)
    finally:
        os.chdir(previous)
    return runs


def estimate_mock(stocks: int, etfs: int, latency_ms: float, full: bool = False) -> list[dict]:
    """표본 두 개를 직선 외삽해 전체 규모의 요청 수와 시간을 추정한다.

    full 이거나 규모가 표본보다 작으면 외삽 없이 그대로 잰다.
    """
    total = stocks + etfs
    sizes = [(stocks, etfs)]
    if total > max(SAMPLE_TOTALS) and not full:
        sizes = [(n - round(n * etfs / total), round(n * etfs / total)) for n in SAMPLE_TOTALS]
    samples = []
    for size in sizes:
        with tempfile.TemporaryDirectory(prefix="kospi-measure-") as tmp:
            samples.append(run_mock(Path(tmp), *size))

    def at_full_size(key: str, index: int) -> float:
        large = samples[0][index][key]
        if len(samples) == 1:
            return large
        slope = (large - samples[1][index][key]) / (SAMPLE_TOTALS[0] - SAMPLE_TOTALS[1])
        return large + max(0.0, slope) * (total - SAMPLE_TOTALS[0])

    results = []
    for index, run in enumerate(samples[0]):
        requests = round(at_full_size("requests", index))
        compute = at_full_size("compute_seconds", index)
        wait = requests * latency_ms / 1000
        results.append({
            "label": run["label"],
            "stock_count": stocks,
            "etf_count": etfs,
            "sampled_tickers": [sum(size) for size in sizes],
            "scanned_tickers": [s[index].get("scanned_tickers") for s in samples],
            "regime_seconds": run.get("regime_seconds"),
            "requests": requests,
            "compute_seconds": round(compute, 1),
            "wait_seconds": round(wait, 1),
            "total_seconds": round(compute + wait, 1),
            # 요청 1건의 평균이 이 값을 넘으면 제한 시간을 넘긴다
            "allowed_ms_per_request": round(max(0.0, LIMIT_SECONDS - compute) / requests * 1000),
            "scan_exit_code": next((s[index]["scan_exit_code"] for s in samples if s[index]["scan_exit_code"]), 0),
        })
    return results


def run_real() -> list[dict]:
    """장중 cron 과 같은 두 명령을 차례로 실행한다. 수집에 실패하면 스캔하지 않는다."""
    started = time.monotonic()
    collect_code = subprocess.run(
        [sys.executable, "scripts/collect.py", *COLLECT_ARGS], cwd=ROOT, check=False,
    ).returncode
    collected = time.monotonic()
    scan_code = None
    if collect_code == 0:
        scan_code = subprocess.run([sys.executable, "cli.py", *SCAN_ARGS], cwd=ROOT, check=False).returncode
    finished = time.monotonic()
    return [{
        "label": "실측",
        "collect_seconds": round(collected - started, 1),
        "scan_seconds": round(finished - collected, 1),
        "total_seconds": round(finished - started, 1),
        "collect_exit_code": collect_code,
        "scan_exit_code": scan_code,
    }]


def main() -> int:
    parser = argparse.ArgumentParser(description="장중 수집+스캔 1회 실행 시간 측정")
    parser.add_argument("--mock", action="store_true", help="네트워크 없이 가짜 데이터로 측정")
    parser.add_argument("--full", action="store_true", help="모의 측정을 외삽 없이 전체 종목으로 실행")
    parser.add_argument("--stocks", type=int, default=116, help="모의 주식 수")
    parser.add_argument("--etfs", type=int, default=90, help="모의 ETF 수")
    parser.add_argument("--latency-ms", type=float, default=200.0, help="모의 요청 1건의 응답 시간")
    args = parser.parse_args()

    if args.mock:
        runs = estimate_mock(args.stocks, args.etfs, args.latency_ms, full=args.full)
    else:
        runs = run_real()
    ok = all(r["total_seconds"] <= LIMIT_SECONDS and r["scan_exit_code"] == 0 for r in runs)
    print(json.dumps({"limit_seconds": LIMIT_SECONDS, "ok": ok, "runs": runs}, ensure_ascii=False, indent=2))
    if args.mock:
        for r in runs:
            verdict = "통과" if r["total_seconds"] <= LIMIT_SECONDS else "초과"
            print(
                f"[{r['label']}] 30분 기준 {verdict}: 추정 {r['total_seconds'] / 60:.1f}분, 요청 {r['requests']}건, "
                f"요청당 허용 평균 {r['allowed_ms_per_request']}ms (가정 {args.latency_ms:g}ms)"
            )
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
