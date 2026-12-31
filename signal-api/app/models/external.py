"""외부 서비스 등록과 종목별 추가 정보 수신 스키마.

임의 필드는 전부 거부한다(extra=forbid). 종류별 payload 필드는 PLAN 2.4 표를
따르며, 시장 전체 시황(market_commentary)만 ticker 생략을 허용한다.
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .muse import IsoDateTimeStr

Kind = Literal["trade_plan", "price", "recommendation", "news", "market_commentary"]
Scope = Literal["read", "write"]
KINDS: tuple[str, ...] = ("trade_plan", "price", "recommendation", "news", "market_commentary")

_STRICT = ConfigDict(extra="forbid")
_TICKER = re.compile(r"^[0-9A-Za-z]{6}$")
Text = Annotated[str, Field(min_length=1, max_length=2000)]
LongText = Annotated[str, Field(min_length=1, max_length=20000)]
ShortText = Annotated[str, Field(min_length=1, max_length=200)]
PositivePrice = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class ServiceCreate(BaseModel):
    model_config = _STRICT

    name: ShortText
    description: Annotated[str, Field(max_length=500)] | None = None
    scopes: list[Scope] = Field(default_factory=lambda: ["read", "write"])
    allowed_kinds: list[Kind] = Field(default_factory=lambda: list(KINDS))  # type: ignore[arg-type]
    active: bool = True

    @field_validator("scopes", "allowed_kinds")
    @classmethod
    def _unique(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(value))


class ServicePatch(BaseModel):
    model_config = _STRICT

    name: ShortText | None = None
    description: Annotated[str, Field(max_length=500)] | None = None
    scopes: list[Scope] | None = None
    allowed_kinds: list[Kind] | None = None
    active: bool | None = None

    @field_validator("scopes", "allowed_kinds")
    @classmethod
    def _unique(cls, value: list[str] | None) -> list[str] | None:
        return None if value is None else list(dict.fromkeys(value))

    @model_validator(mode="after")
    def _no_null_required(self) -> ServicePatch:
        # description 만 null 로 비울 수 있고 나머지는 null 수정 불가다.
        for field in ("name", "scopes", "allowed_kinds", "active"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} 은 null 로 바꿀 수 없습니다")
        return self


class TradePlanPayload(BaseModel):
    model_config = _STRICT

    entry: PositivePrice
    stop: PositivePrice
    target: PositivePrice
    holding_days: Annotated[int, Field(ge=1, le=365)] | None = None
    reason: Text


class PricePayload(BaseModel):
    model_config = _STRICT

    price_type: ShortText
    price: PositivePrice
    currency: Annotated[str, Field(pattern=r"^[A-Z]{3}$")] = "KRW"
    as_of: IsoDateTimeStr | None = None


class RecommendationPayload(BaseModel):
    model_config = _STRICT

    grade: ShortText
    score: Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)]
    confidence: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
    reason: Text


class NewsPayload(BaseModel):
    model_config = _STRICT

    title: Text
    summary: Text
    source: ShortText
    url: Annotated[str, Field(max_length=2000, pattern=r"^https?://\S+$")]
    published_at: IsoDateTimeStr


class MarketCommentaryPayload(BaseModel):
    model_config = _STRICT

    market: ShortText
    title: Text
    body: LongText
    as_of: IsoDateTimeStr | None = None


PAYLOAD_MODELS: dict[str, type[BaseModel]] = {
    "trade_plan": TradePlanPayload,
    "price": PricePayload,
    "recommendation": RecommendationPayload,
    "news": NewsPayload,
    "market_commentary": MarketCommentaryPayload,
}


class InformationEnvelope(BaseModel):
    """추가 정보 공통 envelope. payload 는 kind 에 맞는 모델로 다시 검증한다."""

    model_config = _STRICT

    schema_version: Literal[1]
    external_id: Annotated[str, Field(min_length=1, max_length=200)]
    ticker: str | None = None
    kind: Kind
    as_of: IsoDateTimeStr
    expires_at: IsoDateTimeStr | None = None
    payload: dict

    @field_validator("ticker")
    @classmethod
    def _ticker(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if not _TICKER.match(value):
            raise ValueError("ticker 는 6자리 종목 코드여야 합니다")
        return value.upper()

    @model_validator(mode="after")
    def _check(self) -> InformationEnvelope:
        if self.kind != "market_commentary" and not self.ticker:
            raise ValueError("시장 전체 시황 외에는 ticker 가 필요합니다")
        if self.expires_at and datetime.fromisoformat(self.expires_at) <= datetime.fromisoformat(self.as_of):
            raise ValueError("expires_at 은 as_of 보다 뒤여야 합니다")
        # 종류별 payload 검증(임의 필드 거부). 정규화된 값으로 교체한다.
        model = PAYLOAD_MODELS[self.kind].model_validate(self.payload)
        object.__setattr__(self, "payload", model.model_dump(exclude_none=True))
        return self
