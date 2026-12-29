"""판정단 엔진 입출력 타입.

원본: 주식 판정단 앱 `engine.ts` 의 Bar / TrendRow / FinanceData / ExtraData / Metrics.
수집 코드와 대조 fixture 가 원본 JSON 과 바로 맞물리도록 필드명은 원본 camelCase 를 유지한다.
"""
from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, fields
from typing import Any

# True 충족 / False 미충족 / None 확인 불가
Tri = bool | None


def _price(value: Any) -> float:
    """가격 결측은 NaN 으로 둔다. NaN 은 `> 0` 검사를 통과하지 못해 무효 봉으로 제외된다."""
    return math.nan if value is None else float(value)


def _volume(value: Any) -> float:
    """거래량 결측은 0 (원본 수집 코드의 `Number(x) || 0` 과 동일)."""
    volume = _price(value)
    return 0.0 if math.isnan(volume) else volume


def _pick(cls: type, data: Mapping[str, Any]) -> dict[str, Any]:
    """dataclass 에 선언된 필드만 추린다. 빠진 필드는 기본값(확인 불가)이 된다."""
    return {f.name: data[f.name] for f in fields(cls) if f.name in data}


@dataclass(frozen=True, slots=True)
class Bar:
    """일봉. date 는 원본과 같은 YYYYMMDD 문자열."""

    date: str
    o: float
    h: float
    l: float  # noqa: E741 (원본 필드명 유지)
    c: float
    v: float

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Bar:
        return cls(
            date=str(data["date"]),
            o=_price(data["o"]),
            h=_price(data["h"]),
            l=_price(data["l"]),
            c=_price(data["c"]),
            v=_volume(data["v"]),
        )


@dataclass(frozen=True, slots=True)
class TrendRow:
    """투자자별 일별 순매수. 목록은 최신일이 먼저 온다."""

    date: str
    foreign: float | None = None
    organ: float | None = None
    individual: float | None = None
    foreignRatio: float | None = None


@dataclass(slots=True)
class FinanceData:
    """재무 지표. 조회하지 못한 항목은 None."""

    per: float | None = None
    pbr: float | None = None
    eps: float | None = None
    roe: float | None = None
    debtRatio: float | None = None
    quickRatio: float | None = None
    revenueGrowth: float | None = None
    opGrowth: float | None = None
    epsGrowth: float | None = None
    dividendYears: float | None = None
    latestYear: str | None = None
    marketCapEok: float | None = None
    dividendYield: float | None = None
    opMargin: float | None = None
    reserveRatio: float | None = None
    quarterProfit: float | None = None
    treasuryDisclosure: Tri = None
    riskFree: Tri = None
    consistentRoe: Tri = None
    consecutiveProfit: Tri = None
    epsSteadyGrowth: Tri = None
    quarterEpsGrowth: float | None = None


@dataclass(slots=True)
class ExtraData:
    """일봉 외 입력. 기본값은 전부 확인 불가 상태."""

    trend: list[TrendRow] = field(default_factory=list)
    finance: FinanceData = field(default_factory=FinanceData)
    badDisclosure: list[str] | None = None  # None = 공시 조회 실패
    goodNews: Tri = None
    indexBars: list[Bar] | None = None
    seed: float | None = None
    holdingQty: float | None = None
    isSpac: bool = False
    isPreferred: bool = False

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> ExtraData:
        values = _pick(cls, data)
        values["trend"] = [TrendRow(**_pick(TrendRow, t)) for t in data.get("trend") or []]
        values["finance"] = FinanceData(**_pick(FinanceData, data.get("finance") or {}))
        index_bars = data.get("indexBars")
        values["indexBars"] = None if index_bars is None else [Bar.from_dict(b) for b in index_bars]
        return cls(**values)


@dataclass(frozen=True, slots=True)
class Level:
    """매물대 지지·저항 가격과 강도(거래량 비중 %)."""

    price: int
    strength: int


@dataclass(frozen=True, slots=True)
class Levels:
    supports: list[Level]
    resistances: list[Level]


@dataclass(frozen=True, slots=True)
class Metrics:
    """화면·판정 공용 수치. pctChange·gap20·maGap·bigCandlePct·relStrength 는 % 단위."""

    close: float
    pctChange: float | None
    ma5: float | None
    ma20: float | None
    ma60: float | None
    gap20: float | None
    maGap: float | None
    rsi: float | None
    pctB: float | None
    volRatio: float | None
    tradingValue: float
    foreign5: float | None
    organ5: float | None
    ratioDelta: float | None
    relStrength: float | None
    hh20: float | None
    ll20: float | None
    bigCandlePct: float | None
    bigCandleDate: int | None
    breakoutLine: float | None
    atr: float | None


def valid_bars(bars: Iterable[Bar | Mapping[str, Any]]) -> list[Bar]:
    """float 로 정규화하고 시·고·저·종가가 모두 양수인 봉만 남긴다."""
    out: list[Bar] = []
    for raw in bars:
        if isinstance(raw, Bar):
            bar = Bar(raw.date, _price(raw.o), _price(raw.h), _price(raw.l), _price(raw.c), _volume(raw.v))
        else:
            bar = Bar.from_dict(raw)
        if bar.o > 0 and bar.h > 0 and bar.l > 0 and bar.c > 0:
            out.append(bar)
    return out
