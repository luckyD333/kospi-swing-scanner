"""판정단 스크리너 배치: 유니버스 전 종목을 규칙 엔진으로 판정해 data/judge_screen.json 을 만든다.

사용:
    python scripts/build_judge.py --data-dir data --cache-root .cache

일부 종목이 실패하면 failed 에 남기고 계속한다. 순위 조회가 전부 실패했거나 판정된 종목이
하나도 없으면 기존 파일을 그대로 두고 종료 코드 1 을 돌려준다. 출력 스키마: docs/judge-screen-api.md

--save-history 는 마감 배치(deploy/close.sh)만 쓴다. 거래일 15:30 이후의 결과에 판정 입력을 붙여
data/judge_history/YYYY-MM-DD.json 에 남긴다. 장중·배포 재생성은 이 옵션이 없어 마감본을 건드리지 않는다.
보존 정책: docs/plan-ledger.md
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from collections import Counter
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.collector import JudgeDataClient, create_judge_collector
from core.collector.naver import MAX_CONCURRENCY
from core.dates import is_same_trading_day
from core.engine.judge import (
    ALL_SCREEN_DEFS,
    CONDITIONS50,
    CORE_COMBOS,
    CORE_CONDITION_IDS,
    STRATEGIES,
    Computed,
    CoreComboDef,
    Judge,
    aggregate_votes,
    build_judges,
    compute,
    condition_axis,
)
from core.engine.plan_judgments import build_candidate
from core.judge_data.collect import (
    MARKET_CLOSE,
    CollectError,
    RawCache,
    StockInput,
    collect_stock,
    drop_unconfirmed,
    fetch_index_bars,
    save_index_bars,
)
from core.judge_data.convert import KST
from core.judge_data.universe import (
    DEFINITION,
    MARKETS,
    Universe,
    UniverseEntry,
    fetch_universe,
)
from core.store import Store, StoreMalformedError, StoreNotFoundError

logger = logging.getLogger(__name__)

SCHEMA_VERSION = "1.0"
_KINDS = {
    d.id: kind
    for kind, defs in (("core", CORE_COMBOS), ("strategy", STRATEGIES), ("condition", CONDITIONS50))
    for d in defs
}
# '매도 근거 약함'(하락론자)은 판단을 내렸으므로 유보가 아니라 중립으로 센다
_VOTE_KEYS = {"매수": "buy", "중립": "neutral", "매도 근거 약함": "neutral", "매도": "sell"}


class BuildError(Exception):
    """출력을 만들 수 없다. 기존 파일은 건드리지 않는다."""


def count_votes(judges: Iterable[Judge]) -> dict[str, int]:
    """24명 집계. 표에 없는 답(판단 유보, 24번의 비중 상태)은 hold 이고 합은 항상 24 다."""
    votes = {"buy": 0, "neutral": 0, "sell": 0, "hold": 0}
    for judge in judges:
        votes[_VOTE_KEYS.get(judge.verdict, "hold")] += 1
    return votes


def _pct_change(item: StockInput, comp: Computed) -> tuple[float | None, bool]:
    """(등락률(%), 가격과 같은 근거로 검증됐는지). 현재가가 마지막 봉 뒤의 가격이면 그 봉이 곧 전일이다.

    현재가인데 전일 종가를 모르면 봉 기준 등락률을 현재가의 등락으로 검증할 수 없어 미검증으로 둔다.
    """
    bars = comp.ctx.bars
    base = bars[-1].c if item.price_after_last_bar else bars[-2].c if len(bars) >= 2 else None
    if item.current_price is not None and base:
        return (item.current_price / base - 1) * 100, True
    pct = comp.metrics.pctChange
    return pct, pct is not None and item.current_price is None


def history_inputs(item: StockInput, comp: Computed) -> dict[str, Any]:
    """나중에 다시 받을 수 없는 판정 입력. 일봉 전체는 .cache 에 있으므로 마지막 봉과 구간만 남긴다."""
    bars, extra = comp.ctx.bars, asdict(item.extra)
    extra.pop("indexBars")  # 종목마다 같은 지수 봉이라 넣지 않는다. 지수 대비 강도는 metrics 에 있다
    return {
        "last_bar": asdict(bars[-1]),
        "bars_count": len(bars),
        "bars_from": bars[0].date,
        "metrics": asdict(comp.metrics),
        "extra": extra,
    }


def build_stock(entry: UniverseEntry, item: StockInput, inputs: dict[str, Any] | None = None) -> dict[str, Any]:
    """종목 결과. inputs 를 주면 이 종목의 판정 입력을 코드별로 담는다."""
    comp = compute(item.bars, item.extra)
    if inputs is not None:
        inputs[entry.code] = history_inputs(item, comp)
    judges = build_judges(comp)
    (pct, pct_verified), plan, signal = _pct_change(item, comp), comp.plan, comp.signal
    stock = {
        "code": entry.code,
        "name": item.name or entry.name,
        "market": item.market,
        "price": comp.metrics.close if item.current_price is None else item.current_price,
        "pct_change": None if pct is None else round(pct, 2),
        "price_as_of": item.quote_as_of,
        "price_source": item.quote_source,
        "change_pct_verified": pct_verified,
        "volume_rank": entry.volume_rank,
        "market_cap_rank": entry.market_cap_rank,
        "score": comp.score.value,
        "verdict": comp.score.verdict,
        "stage": signal.stage,
        "stage_name": signal.name,
        "stage_sub": signal.sub,
        "matched": [i for i, ok in comp.screen.items() if ok is True],
        "unknown": [i for i, ok in comp.screen.items() if ok is None],
        "core_parts": {combo: [asdict(p) for p in parts] for combo, parts in comp.core_parts.items()},
        "votes24": count_votes(judges),
        "masters": asdict(aggregate_votes(judges)),
        "plan_reason": comp.plan_reason,
        "plan": None if plan is None else {
            "entry": plan.entry, "stop": plan.stop, "target": plan.target1, "rr": plan.rr,
            "rr_label": plan.rrLabel, "target_estimated": plan.estimatedTarget,
            "trade_allowed": plan.tradeAllowed, "block_reasons": plan.blockReasons,
        },
        "checklist": [asdict(c) for c in comp.score.checklist],
        "supports": [asdict(x) for x in comp.levels.supports],
        "resistances": [asdict(x) for x in comp.levels.resistances],
        "breakout_line": comp.metrics.breakoutLine,
        "metrics": asdict(comp.metrics),
        "exclusions": comp.exclusions,
        "judges": [
            {
                "no": j.no, "name": j.name, "group": j.group,
                "verdict": j.verdict, "confidence": j.confidence, "reason": j.reason,
            }
            for j in judges
        ],
        "base_date": datetime.strptime(comp.ctx.bars[-1].date, "%Y%m%d").strftime("%Y-%m-%d"),
        "intraday_excluded": item.intraday_excluded,
        "bars_source": item.bars_source,
        "missing_inputs": item.missing,
    }
    # 화면이 LLM 판정과 같은 계획인지 비교하는 키. 판정 후보와 원장이 마감본에서 계산하는 값과 같다
    return {**stock, "input_hash": None if plan is None else build_candidate(stock)["input_hash"]}


def build_algorithms(stocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """77종 정의와 충족·확인 불가 종목 수."""
    matched = Counter(i for s in stocks for i in s["matched"])
    unknown = Counter(i for s in stocks for i in s["unknown"])
    return [
        {
            "id": d.id, "kind": _KINDS[d.id], "name": d.name, "desc": d.desc, "tag": d.tag, "group": d.group,
            "isCore": d.id in CORE_CONDITION_IDS, "axis": condition_axis(d.id),
            "computable": d.computable,
            "evidence": d.evidence if isinstance(d, CoreComboDef) else None,
            "exit": d.exit if isinstance(d, CoreComboDef) else None,
            "matched_count": matched[d.id],
            "unknown_count": unknown[d.id],
        }
        for d in ALL_SCREEN_DEFS
    ]


def _universe_payload(universe: Universe) -> dict[str, Any]:
    return {
        "definition": DEFINITION,
        "count": len(universe.entries),
        "intersection_count": universe.intersection_count,
        "excluded_count": sum(universe.excluded.values()),
        "excluded": universe.excluded,
        "partial": universe.partial,
    }


def build_payload(
    client: JudgeDataClient,
    cache: RawCache,
    cache_root: Path,
    now: datetime,
    workers: int = MAX_CONCURRENCY,
    inputs: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """종목 하나는 요청을 차례로 보내므로 worker 수가 곧 동시 요청 수다. inputs 는 build_stock 참고."""
    with ThreadPoolExecutor(max_workers=workers) as executor:
        universe = fetch_universe(client, executor)
        if universe is None:
            raise BuildError("거래량·시가총액 순위 없음 (조회 실패, 또는 거래량 순위가 비는 장 시작 전 08~09시)")
        if universe.partial:
            logger.warning("순위 페이지 일부 실패: 유니버스가 평소와 다를 수 있음")
        index_bars = dict(zip(
            MARKETS, executor.map(lambda m: fetch_index_bars(client, m, now), MARKETS), strict=True,
        ))

        if index_bars.get("KOSPI"):
            try:
                confirmed, _ = drop_unconfirmed(index_bars["KOSPI"], None, now)
                cache.save("KOSPI", {bar.date: bar.c for bar in confirmed})
            except (OSError, ValueError) as exc:
                logger.warning("KOSPI 벤치마크 저장 실패: %s", exc)
        try:
            save_index_bars(cache, index_bars, now)
        except (OSError, ValueError) as exc:
            logger.warning("지수 일봉 저장 실패: %s", exc)

        def judge(entry: UniverseEntry) -> dict[str, Any] | str:
            """종목 결과 또는 실패 사유."""
            try:
                item = collect_stock(client, cache, cache_root, index_bars, entry.code, now)
                stock = build_stock(entry, item, inputs)
                json.dumps(stock, allow_nan=False)  # 비정상 수치가 전체 저장을 막지 않게 종목 단위로 거른다
                return stock
            except CollectError as exc:
                return str(exc)
            except Exception as exc:  # 한 종목의 예상 밖 데이터가 배치를 멈추지 않게 한다
                logger.exception("판정 실패 (%s %s)", entry.code, entry.name)
                return f"판정 오류: {type(exc).__name__}"

        results = list(zip(universe.entries, executor.map(judge, universe.entries), strict=True))

    stocks = [r for _, r in results if isinstance(r, dict)]
    failed = [{"code": e.code, "name": e.name, "reason": r} for e, r in results if isinstance(r, str)]
    if not stocks:
        raise BuildError(f"판정된 종목 없음 (유니버스 {len(universe.entries)}, 실패 {len(failed)})")
    stocks.sort(key=lambda s: (
        -1 if s["score"] is None else s["score"], s["plan"]["rr"] if s["plan"] else -1,
    ), reverse=True)
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": now.isoformat(timespec="seconds"),
        "universe": _universe_payload(universe),
        "algorithms": build_algorithms(stocks),
        "stocks": stocks,
        "failed": failed,
    }


def _is_settled(data_dir: Path, day: str) -> bool:
    """계획 원장이 그날 마감본을 이미 읽었는지. 원장을 읽을 수 없으면 읽은 것으로 보고 마감본을 지킨다."""
    try:
        return Store(data_dir, batch=True).read("plan_ledger")["last_run_date"] >= day
    except StoreNotFoundError:
        return False
    except (StoreMalformedError, OSError, ValueError, KeyError, TypeError) as exc:
        logger.warning("계획 원장을 읽을 수 없어 이미 정산한 것으로 봄: %s", exc)
        return True


def save_history(data_dir: Path, payload: dict[str, Any], inputs: dict[str, Any], now: datetime) -> Path | None:
    """마감본을 날짜별로 남긴다. 휴장일과 15:30 전에는 저장하지 않고 None.

    같은 날 마감 배치를 다시 실행하면 원장이 정산하기 전까지만 복구한 결과로 교체한다. 정산한 마감본은 그대로 두고
    None 을 돌려준다. LLM 판정 후보와 원장이 같은 계획(input_hash)을 보게 하기 위해서다.
    다른 날짜의 파일은 건드리지 않고 오래된 파일도 지우지 않는다.
    """
    day = now.date()
    if not is_same_trading_day(day, day) or now.time() < MARKET_CLOSE:
        logger.warning("거래일 마감 뒤가 아니라 판정 이력을 저장하지 않음 (%s)", now.isoformat(timespec="minutes"))
        return None
    store = Store(data_dir, batch=True)
    path = store.compat_path("judge_history", day.isoformat())
    if store.exists("judge_history", day.isoformat()) and _is_settled(data_dir, day.isoformat()):
        logger.warning("계획 원장이 이미 정산한 마감본이라 교체하지 않음: %s", path)
        return None
    judged = {s["code"] for s in payload["stocks"]}
    store.write("judge_history", {
        **payload, "date": day.isoformat(), "inputs": {c: v for c, v in inputs.items() if c in judged},
    }, day.isoformat(), indent=None, allow_nan=False)
    logger.info("판정 이력 저장: %s", path)
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="판정단 스크리너 배치")
    parser.add_argument("--data-dir", type=Path, default=Path("data"), help="judge_screen.json 과 judge_cache/ 위치")
    parser.add_argument("--cache-root", type=Path, default=Path(".cache"), help="Job A 의 parquet 캐시 위치")
    parser.add_argument("--max-seconds", type=float, default=600.0, help="판정 입력 수집 전체 제한 시간(초)")
    parser.add_argument(
        "--save-history", action="store_true", help="마감 배치 전용: judge_history/YYYY-MM-DD.json 에도 저장",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    started, output = time.monotonic(), args.data_dir / "judge_screen.json"
    now = datetime.now(KST)
    inputs: dict[str, Any] | None = {} if args.save_history else None
    try:
        payload = build_payload(
            create_judge_collector(args.max_seconds),
            RawCache(args.data_dir / "judge_cache"),
            args.cache_root,
            now,
            inputs=inputs,
        )
    except BuildError as exc:
        logger.error("%s. 기존 파일을 유지합니다.", exc)
        return 1
    Store(args.data_dir, batch=True).write("judge_screen", payload, indent=None, allow_nan=False)
    logger.info(
        "저장: %s (유니버스 %d, 판정 %d, 실패 %d, 항목 누락 %d종목, 일봉 캐시 사용 %d종목, %.1f초)",
        output, payload["universe"]["count"], len(payload["stocks"]), len(payload["failed"]),
        sum(1 for s in payload["stocks"] if s["missing_inputs"]),
        sum(1 for s in payload["stocks"] if s["bars_source"] == "cache"),
        time.monotonic() - started,
    )
    if inputs is not None:
        try:
            save_history(args.data_dir, payload, inputs, now)
        except (OSError, ValueError) as exc:
            # 판정 자체는 끝났으므로 뒤의 수집·신호·계좌 정산은 진행한다. 이력이 없으면 plan_ledger.py 가 실패로 알린다
            logger.error("판정 이력 저장 실패: %s", exc)
    return 0


if __name__ == "__main__":
    sys.exit(main())
