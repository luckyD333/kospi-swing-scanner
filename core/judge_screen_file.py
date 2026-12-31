"""판정 결과(judge_screen) 읽기. 핵심 조합 전략의 신호원이자 전략 1·6·7 스캔 유니버스의 기준이다.

scripts/build_judge.py 가 SQLite와 호환 파일(data/judge_screen.json)에 함께 쓴다.
읽기는 core.store 계약을 거친다. API 조회는 DB 에서만 읽는다(api=True).
스키마: docs/judge-screen-api.md
"""
from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from core.store import Store, StoreMalformedError, StoreNotFoundError

logger = logging.getLogger(__name__)

DEFAULT_JUDGE_SCREEN_PATH = Path("data/judge_screen.json")
JUDGE_SCREEN_PATH_ENV = "JUDGE_SCREEN_PATH"


def resolve_judge_screen_path(path: Path | str | None = None) -> Path:
    """명시 인자 > 환경변수 JUDGE_SCREEN_PATH > data/judge_screen.json."""
    return Path(path or os.getenv(JUDGE_SCREEN_PATH_ENV) or DEFAULT_JUDGE_SCREEN_PATH)


def load_judge_screen(
    path: Path | str | None = None, *, target_date: str | None = None, allow_previous: bool = False,
    api: bool = False,
) -> dict[str, Any] | None:
    """판정 결과. 파일이 없거나 손상이면 경고를 남기고 None (예외를 던지지 않는다).

    ``api=True`` 면 DB 에서만 읽는다. 배치는 DB 장애에도 호환 파일로 계속한다.
    """
    resolved = resolve_judge_screen_path(path)
    try:
        payload = Store(resolved.parent, batch=not api, api=api).read("judge_screen", compat_path=resolved)
    except StoreNotFoundError:
        logger.warning("판정 결과 파일 없음: %s (scripts/build_judge.py 실행 필요)", resolved)
        return None
    except (StoreMalformedError, OSError, ValueError) as exc:
        logger.warning("판정 결과 파일 손상: %s (%s)", resolved, exc)
        return None
    if not isinstance(payload, dict) or not all(
        isinstance(payload.get(key), list)
        and all(
            isinstance(item, dict) and isinstance(item.get("code"), str)
            and re.fullmatch(r"[A-Za-z0-9]{6}", item["code"])
            for item in payload[key]
        )
        for key in ("stocks", "failed")
    ):
        logger.warning("판정 결과 파일 손상: %s (stocks·failed 형식 오류)", resolved)
        return None
    if target_date is not None:
        # 주말 재실행은 Runner의 직전 영업일을 따른다. 휴장일에는 종목별 마지막 봉
        # (base_date)이 더 오래될 수 있어 배치 실행 여부는 generated_at으로 확인한다.
        try:
            stamp = payload["generated_at"]
            if stamp.endswith("Z"):  # Python 3.10의 fromisoformat 호환
                stamp = stamp[:-1] + "+00:00"
            generated = datetime.fromisoformat(stamp)
            if generated.tzinfo is None:
                raise ValueError("시간대 누락")
            day = generated.astimezone(timezone(timedelta(hours=9))).date()
            target = datetime.strptime(target_date, "%Y%m%d").date()
        except (KeyError, AttributeError, TypeError, ValueError, OverflowError):
            logger.warning("판정 결과 파일 손상: %s (generated_at 오류)", resolved)
            return None
        from .dates import trading_days_since

        if day != target and not (
            allow_previous and day < target and trading_days_since(day, target) <= 1
        ):
            logger.warning("판정 생성일 불일치: %s (%s != %s)", resolved, day, target_date)
            return None
    if not payload["stocks"] and not payload["failed"]:
        logger.warning("판정 결과 파일에 종목이 없음: %s", resolved)
        return None
    return payload


def load_judge_universe(path: Path | str | None = None) -> frozenset[str] | None:
    """판정 유니버스(거래량 500 ∩ 시총 500) 종목 코드. 판정에 실패한 종목도 유니버스에는 속한다.

    파일을 쓸 수 없거나 종목이 하나도 없으면 None.
    """
    return judge_universe(load_judge_screen(path))


def judge_universe(payload: dict[str, Any] | None) -> frozenset[str] | None:
    if payload is None:
        return None
    return frozenset(item["code"] for key in ("stocks", "failed") for item in payload[key])
