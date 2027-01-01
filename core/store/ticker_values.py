"""종목마다 하나뿐인 최종 값(통과 여부, 신뢰도, 점수, 가격, 근거, 만료)의 저장과 수정 규칙.

``with_judgment`` 와 ``with_recommendation`` 은 저장하지 않고 값만 계산한다. 저장 함수는 연결을 받으며,
이미 ``BEGIN IMMEDIATE`` 트랜잭션을 열었으면 그 안에서 쓴다. ``now`` 는 시간대가 있는 시각이다.
"""
from __future__ import annotations

import json
import math
import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import astuple, dataclass, fields, replace
from datetime import datetime
from pathlib import Path
from typing import Any

from ..dates import KST, next_pre_open
from .database import fetch_existing, write_transaction

MAX_PRICE = 1_000_000_000
MAX_REASON = 500
PRICES = ("stop", "entry", "target")  # 커져야 하는 순서
ELEMENTS = ("passed", "confidence", "score", "entry", "stop", "target", "reason", "expires_at")


@dataclass(frozen=True, slots=True, kw_only=True)
class TickerValues:
    passed: bool
    confidence: float | None = None
    score: float | None = None
    entry: int | None = None
    stop: int | None = None
    target: int | None = None
    reason: str | None = None
    judged_at: datetime
    expires_at: datetime

    @property
    def prices(self) -> tuple[int | None, ...]:
        return tuple(getattr(self, name) for name in PRICES)

    def expired(self, now: datetime) -> bool:
        return now >= self.expires_at

    def prices_valid(self, now: datetime) -> bool:
        """통과했고, 만료되지 않았고, 세 가격이 모두 있는지."""
        return self.passed and not self.expired(now) and None not in self.prices


@dataclass(frozen=True, slots=True, kw_only=True)
class Recommendation:
    """AI 추천에서 최종 값에 반영하는 항목. judged_at 은 추천의 생성 시각이다."""

    judged_at: datetime
    passed: bool | None = None
    confidence: float | None = None
    score: float | None = None
    entry: float | None = None
    stop: float | None = None
    target: float | None = None


class InvalidValuesError(ValueError):
    """고친 결과가 규칙에 맞지 않는다. 아무것도 바꾸지 않았다."""


class VersionConflictError(Exception):
    """조회한 뒤 값이 바뀌었다. current 는 지금 값의 조회용 표현이다."""

    def __init__(self, current: dict[str, Any]):
        super().__init__(f"버전 불일치: 현재 버전 {current['version']}")
        self.current = current


_COLUMNS = tuple(field.name for field in fields(TickerValues))
_SELECT = f"SELECT code, version, {', '.join(_COLUMNS)} FROM ticker_values"


# -- 값 계산 --------------------------------------------------------------
def view(version: int, values: TickerValues | None, now: datetime) -> dict[str, Any]:
    """조회용 표현. 탈락하거나 만료돼도 가격을 주고 passed, expired 로 구분한다. 값이 없던 종목은 버전 0이다."""
    if values is None:
        return {"version": version, **dict.fromkeys(_COLUMNS), "expired": False, "prices_valid": False}
    return {
        "version": version,
        **{name: getattr(values, name) for name in _COLUMNS},
        "judged_at": values.judged_at.isoformat(),
        "expires_at": values.expires_at.isoformat(),
        "expired": values.expired(now),
        "prices_valid": values.prices_valid(now),
    }


def _ascending(prices: Iterable[int | None]) -> bool:
    known = [price for price in prices if price is not None]
    return all(low < high for low, high in zip(known, known[1:], strict=False))


def with_judgment(current: TickerValues | None, judgment: TickerValues) -> TickerValues:
    """LLM 대표 판정으로 전체를 바꾸고 점수만 유지한다. 탈락한 판정의 가격도 저장한다.

    가격이 없는 판정이면 판정할 때 만료되지 않은 기존 가격을 유지한다.
    """
    result = replace(
        judgment,
        score=current.score if current else None,
        reason=judgment.reason and judgment.reason[:MAX_REASON],
    )
    if current and None in result.prices and not current.expired(judgment.judged_at):
        return replace(result, **dict(zip(PRICES, current.prices, strict=True)))
    return result


def whole_prices(stop: float | None, entry: float | None, target: float | None) -> dict[str, int] | None:
    """세 가격이 모두 있고 순서가 맞을 때만 원 단위로 반올림해서 준다."""
    raw = (stop, entry, target)
    if any(price is None or not 0 < price <= MAX_PRICE for price in raw):
        return None
    prices = [math.floor(price + 0.5) for price in raw]
    return dict(zip(PRICES, prices, strict=True)) if prices[0] >= 1 and _ascending(prices) else None


def with_recommendation(current: TickerValues | None, rec: Recommendation, now: datetime) -> TickerValues:
    """AI 추천을 반영한다. 만료된 값과는 합치지 않고, null 인 항목은 유지한다.

    세 가격을 바꿨거나 값이 없던 종목이면 새로 넣은 것이라 판정 시각과 만료를 새로 정하고 근거를 비운다.
    """
    if current and current.expired(now):
        current = None
    prices = whole_prices(rec.stop, rec.entry, rec.target) or {}
    given = {name: value for name in ("passed", "confidence", "score")
             if (value := getattr(rec, name)) is not None}
    if current and (not prices or tuple(prices.values()) == current.prices):
        return replace(current, **given)
    fresh = {"judged_at": rec.judged_at, "expires_at": next_pre_open(rec.judged_at.astimezone(KST).date())}
    if current:
        return replace(current, **given, **prices, **fresh, reason=None)
    return TickerValues(**{"passed": True, **given}, **prices, **fresh)


def _check_change(name: str, value: Any, now: datetime) -> None:
    if name == "passed":
        ok, rule = isinstance(value, bool), "true 또는 false 여야 합니다"
    elif name == "expires_at":
        ok = isinstance(value, datetime) and value.tzinfo is not None and value > now
        rule = "시간대가 있고 지금보다 뒤인 시각이어야 합니다"
    elif value is None:
        return
    elif name == "reason":
        ok, rule = isinstance(value, str) and len(value) <= MAX_REASON, f"{MAX_REASON}자까지입니다"
    elif name in PRICES:
        ok, rule = type(value) is int and 1 <= value <= MAX_PRICE, f"1부터 {MAX_PRICE}까지의 정수여야 합니다"
    else:
        ok, rule = type(value) in (int, float) and 0 <= value <= 100, "0에서 100 사이의 숫자여야 합니다"
    if not ok:
        raise InvalidValuesError(f"{name} 은(는) {rule}")


def _with_changes(current: TickerValues | None, changes: Mapping[str, Any], now: datetime) -> TickerValues:
    if not changes:
        raise InvalidValuesError("고칠 요소가 없습니다")
    if unknown := changes.keys() - set(ELEMENTS):
        raise InvalidValuesError(f"모르는 요소: {', '.join(sorted(unknown))}")
    for name, value in changes.items():
        _check_change(name, value, now)
    if current and not current.expired(now):
        merged = replace(current, **changes)
    elif "passed" in changes:
        expires_at = next_pre_open(now.astimezone(KST).date())
        merged = TickerValues(**{"judged_at": now, "expires_at": expires_at, **changes})
    else:
        raise InvalidValuesError("값이 없거나 만료된 종목에는 passed 가 필요합니다")
    if not _ascending(merged.prices):
        raise InvalidValuesError("가격은 손절가, 진입가, 목표가 순으로 커져야 합니다")
    return merged


# -- 저장 -----------------------------------------------------------------
def _from_row(row: sqlite3.Row) -> tuple[int, TickerValues]:
    values = {name: row[name] for name in _COLUMNS}
    for name in ("judged_at", "expires_at"):
        values[name] = datetime.fromisoformat(values[name])
    return row["version"], TickerValues(**{**values, "passed": bool(values["passed"])})


def _load(conn: sqlite3.Connection, code: str) -> tuple[int, TickerValues | None]:
    row = conn.execute(f"{_SELECT} WHERE code = ?", (code,)).fetchone()
    return _from_row(row) if row else (0, None)


def _save(
    conn: sqlite3.Connection, code: str, version: int, old: TickerValues | None, new: TickerValues,
) -> int:
    """저장하고 버전을 돌려준다. 판정 시각만 다르면 시각은 저장하고 버전은 그대로 둔다."""
    if new == old:
        return version
    if old is None or any(getattr(new, name) != getattr(old, name) for name in ELEMENTS):
        version += 1
    row = [value.isoformat() if isinstance(value, datetime) else value for value in astuple(new)]
    conn.execute(
        f"INSERT OR REPLACE INTO ticker_values (code, version, {', '.join(_COLUMNS)})"
        f" VALUES (?, ?{', ?' * len(row)})",
        (code, version, *row),
    )
    return version


def read_values(
    db_path: str | Path, now: datetime, codes: Iterable[str] | None = None,
) -> dict[str, dict[str, Any]]:
    """종목별 조회용 표현. codes 를 주면 값이 없는 종목도 버전 0으로 넣고, 안 주면 저장된 종목 전부를 준다."""
    if codes is None:
        rows = fetch_existing(db_path, f"{_SELECT} ORDER BY code")
        return {row["code"]: view(*_from_row(row), now) for row in rows}
    codes = list(codes)
    rows = fetch_existing(
        db_path, f"{_SELECT} WHERE code IN (SELECT value FROM json_each(?))",
        (json.dumps([code.upper() for code in codes]),),
    )
    found = {row["code"]: _from_row(row) for row in rows}
    return {code: view(*found.get(code.upper(), (0, None)), now) for code in codes}


def load_values(db_path: str | Path, codes: Iterable[str] | None = None) -> dict[str, TickerValues]:
    """저장된 값 그대로(만료된 가격 포함). 키는 대문자 코드이고 값이 없는 종목은 넣지 않는다."""
    if codes is None:
        rows = fetch_existing(db_path, _SELECT)
    else:
        rows = fetch_existing(
            db_path, f"{_SELECT} WHERE code IN (SELECT value FROM json_each(?))",
            (json.dumps([code.upper() for code in codes]),),
        )
    return {row["code"]: _from_row(row)[1] for row in rows}


def read_value(db_path: str | Path, code: str, now: datetime) -> dict[str, Any]:
    return read_values(db_path, now, [code])[code]


def patch_values(
    conn: sqlite3.Connection, code: str, version: int, changes: Mapping[str, Any], now: datetime,
) -> dict[str, Any]:
    """조회한 버전이 그대로일 때만 보낸 요소를 고치고, 고친 뒤의 조회용 표현을 돌려준다.

    None 은 비운다. 버전이 다르면 VersionConflictError, 규칙에 맞지 않으면 InvalidValuesError 다.
    """
    code = code.upper()
    with write_transaction(conn):
        current_version, current = _load(conn, code)
        if version != current_version:
            raise VersionConflictError(view(current_version, current, now))
        merged = _with_changes(current, changes, now)
        return view(_save(conn, code, current_version, current, merged), merged, now)


def apply_judgment(conn: sqlite3.Connection, code: str, judgment: TickerValues) -> None:
    """LLM 대표 판정을 저장한다. 대표인지는 호출부가 정하고, 만료 시각도 계산해서 넣는다."""
    code = code.upper()
    with write_transaction(conn):
        version, current = _load(conn, code)
        _save(conn, code, version, current, with_judgment(current, judgment))


def apply_recommendation(conn: sqlite3.Connection, code: str, rec: Recommendation, now: datetime) -> None:
    """AI 추천을 저장한다. 최신 추천인지는 호출부가 정한다."""
    code = code.upper()
    with write_transaction(conn):
        version, current = _load(conn, code)
        _save(conn, code, version, current, with_recommendation(current, rec, now))


def expire_early(conn: sqlite3.Connection, code: str, judged_at: datetime, expired_at: datetime) -> None:
    """최종 값이 그 판정에서 온 것일 때(판정 시각이 같을 때)만 만료 시각을 expired_at 으로 앞당긴다."""
    code = code.upper()
    with write_transaction(conn):
        version, current = _load(conn, code)
        if current and current.judged_at == judged_at and expired_at < current.expires_at:
            _save(conn, code, version, current, replace(current, expires_at=expired_at))


def fill_values(conn: sqlite3.Connection, code: str, values: TickerValues) -> None:
    """값이 한 번도 없던 종목에만 넣는다. 만료된 값이 있어도 그대로 둔다."""
    code = code.upper()
    with write_transaction(conn):
        version, current = _load(conn, code)
        if current is None:
            _save(conn, code, version, None, values)
