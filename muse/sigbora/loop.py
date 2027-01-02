#!/usr/bin/env python3
"""거래일 하루 동안 도는 판정 루프.

08:15 첫 실행은 full, 이후 09:10부터 15:40까지 30분마다 delta 를 실행하고
15:40 실행 후 종료한다. 거래일 확인은 llm-state 의 calendar.is_trading_day
를 쓰고, 확인할 수 없으면 targets 응답의 calendar 로 대신 확인한다.
휴장일이면 즉시 종료하고, 이미 지난 시각은 건너뛴다.
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, time as dtime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import client  # noqa: E402
import judge  # noqa: E402

KST = ZoneInfo("Asia/Seoul")


def log(**kw):
    kw["at"] = datetime.now(KST).isoformat()
    print(json.dumps(kw, ensure_ascii=False), flush=True)


def slots(day):
    """(실행 시각, mode) 목록: 08:15 full, 09:10~15:40 30분마다 delta."""
    out = [(datetime.combine(day, dtime(8, 15), KST), "full")]
    when = datetime.combine(day, dtime(9, 10), KST)
    end = datetime.combine(day, dtime(15, 40), KST)
    while when <= end:
        out.append((when, "delta"))
        when += timedelta(minutes=30)
    return out


def is_trading_day():
    """(거래일 여부 또는 None, calendar) 를 돌려준다. None 은 확인 불가."""
    status, body = client.request("GET", "/api/llm-state/005930?timeframe=1D")
    client.check_abort(status, body)
    if status == 200 and isinstance(body, dict):
        calendar = body.get("calendar") or {}
        if isinstance(calendar.get("is_trading_day"), bool):
            return calendar["is_trading_day"], calendar
    status, body = client.request("GET", "/api/llm-judgments/targets?mode=delta")
    client.check_abort(status, body)
    if status == 200 and isinstance(body, dict):
        calendar = body.get("calendar") or {}
        if isinstance(calendar.get("is_trading_day"), bool):
            return calendar["is_trading_day"], calendar
    return None, {}


def run_once(mode):
    summary = judge.run(mode)
    log(event="run_done", **summary)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description="거래일 판정 루프")
    parser.add_argument("--once", action="store_true", help="한 번만 실행하고 종료")
    parser.add_argument("--mode", choices=("delta", "full"), default="delta",
                        help="--once 일 때의 mode")
    args = parser.parse_args(argv)

    try:
        trading, calendar = is_trading_day()
    except client.SigboraAbortError as exc:
        log(event="abort", status=exc.status, body=str(exc.body)[:300])
        return 3
    log(event="day_start", pid=os.getpid(), trading=trading, calendar=calendar)
    if trading is False:
        log(event="holiday_exit", date=calendar.get("date"))
        return 0

    if args.once:
        try:
            run_once(args.mode)
        except client.SigboraAbortError as exc:
            log(event="abort", status=exc.status, body=str(exc.body)[:300])
            return 3
        return 0

    today = datetime.now(KST).date()
    for when, mode in slots(today):
        now = datetime.now(KST)
        if when <= now:
            log(event="slot_skipped", slot=when.isoformat(), mode=mode)
            continue
        time.sleep((when - now).total_seconds())
        try:
            run_once(mode)
        except client.SigboraAbortError as exc:
            log(event="abort", status=exc.status, body=str(exc.body)[:300])
            return 3
        except Exception as exc:  # noqa: BLE001 하루 루프는 중간 오류로 죽지 않는다
            log(event="run_error", mode=mode, error=str(exc)[:300])
    log(event="day_done", date=str(today))
    return 0


if __name__ == "__main__":
    sys.exit(main())
