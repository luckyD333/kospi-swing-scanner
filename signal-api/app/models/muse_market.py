"""시황·뉴스 요청 및 저장 파일 스키마."""

import re
from typing import Annotated, Literal

from pydantic import BeforeValidator, Field, field_validator

from .muse import IsoDateTimeStr, _StrictModel


def _require_kst(value: object) -> str:
    # 공통 ISO 검증기가 오프셋을 정규화하기 전에 원본을 확인한다.
    if not isinstance(value, str) or not value.endswith("+09:00"):
        raise ValueError("+09:00 오프셋이 필요합니다")
    return value


KstTimestamp = Annotated[IsoDateTimeStr, BeforeValidator(_require_kst)]
NonBlank = Annotated[str, Field(pattern=r"\S")]


class NewsItem(_StrictModel):
    title: NonBlank
    url: NonBlank


class MuseMarketPayload(_StrictModel):
    generated_at: KstTimestamp
    source: NonBlank
    kind: Literal["premarket", "intraday", "close"]
    title: NonBlank
    body_markdown: str
    news_items: list[NewsItem]

    @field_validator("generated_at", mode="before")
    @classmethod
    def _check_precision(cls, value: object) -> object:
        # fromisoformat이 마이크로초 미만을 버리기 전에 검사한다.
        if isinstance(value, str) and re.search(r"[.,][0-9]{7,}", value):
            raise ValueError("소수 초는 최대 6자리까지 허용합니다")
        return value

    @field_validator("body_markdown")
    @classmethod
    def _check_size(cls, value: str) -> str:
        if len(value.encode("utf-8")) > 200 * 1024:
            raise ValueError("본문은 UTF-8 기준 200KB 이하여야 합니다")
        return value


class StoredMuseMarket(MuseMarketPayload):
    id: NonBlank
    received_at: KstTimestamp
    duplicate_news: list[NewsItem]


class MuseMarketFile(_StrictModel):
    history: list[StoredMuseMarket] = Field(max_length=100)
