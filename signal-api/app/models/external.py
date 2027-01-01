"""외부 서비스 등록 스키마. 임의 필드는 전부 거부한다(extra=forbid).
"""
from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Kind = Literal["trade_plan", "price", "recommendation", "news", "market_commentary"]
Scope = Literal["read", "write"]
KINDS: tuple[str, ...] = ("trade_plan", "price", "recommendation", "news", "market_commentary")

_STRICT = ConfigDict(extra="forbid")
ShortText = Annotated[str, Field(min_length=1, max_length=200)]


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
