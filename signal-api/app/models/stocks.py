"""종목 최종 값 수정과 종목 뉴스 전송의 요청 본문."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated
from urllib.parse import urlsplit

from pydantic import BeforeValidator, Field, field_validator

from .muse import _check_iso_datetime, _StrictModel
from .muse_market import NonBlank


def _aware_datetime(value: object) -> datetime:
    """시간대가 있는 ISO 8601 문자열만 받아 KST 시각으로 바꾼다."""
    if not isinstance(value, str):
        raise ValueError("ISO 8601 문자열이어야 합니다")
    at = datetime.fromisoformat(_check_iso_datetime(value))
    if datetime.fromisoformat(value.replace("Z", "+00:00")).tzinfo is None:
        raise ValueError("시간대가 필요합니다")
    try:
        at.astimezone(UTC)
    except OverflowError as exc:
        raise ValueError("표현할 수 없는 시각입니다") from exc
    return at


AwareDatetime = Annotated[datetime, BeforeValidator(_aware_datetime)]


class ValuesPatch(_StrictModel):
    """보낸 요소만 고친다. 값의 범위와 가격 순서는 core.store.ticker_values 가 검사한다."""

    version: Annotated[int, Field(ge=0)]
    passed: bool | None = None
    confidence: float | None = None
    score: float | None = None
    entry: int | None = None
    stop: int | None = None
    target: int | None = None
    reason: str | None = None
    expires_at: AwareDatetime | None = None


class StockNews(_StrictModel):
    title: Annotated[NonBlank, Field(max_length=200)]
    url: Annotated[str, Field(max_length=2000, pattern=r"^https?://\S+$")]
    published_at: AwareDatetime
    publisher: Annotated[str, Field(max_length=200)] | None = None
    summary: Annotated[str, Field(max_length=2000)] | None = None

    @field_validator("url")
    @classmethod
    def check_host(cls, url: str) -> str:
        if not urlsplit(url).hostname:
            raise ValueError("뉴스 링크에 호스트가 필요합니다")
        return url


class StockNewsBatch(_StrictModel):
    items: Annotated[list[StockNews], Field(min_length=1, max_length=100)]
