"""종목 최종 값 수정과 종목 뉴스 전송의 요청 본문."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal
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


class Opinion(_StrictModel):
    name: Annotated[NonBlank, Field(max_length=60)]
    verdict: Annotated[NonBlank, Field(max_length=30)]
    reason: Annotated[NonBlank, Field(max_length=1500)]


class DocumentEvidence(_StrictModel):
    kind: Literal["disclosure", "news"]
    title: Annotated[NonBlank, Field(max_length=200)]
    url: Annotated[str, Field(max_length=2000, pattern=r"^https://[^\s\\]+$")]
    published_at: AwareDatetime
    source: Annotated[NonBlank, Field(max_length=100)]
    section: Annotated[NonBlank, Field(max_length=200)]
    clause: Annotated[NonBlank, Field(max_length=500)]
    impact: Annotated[NonBlank, Field(max_length=500)]

    @field_validator("url")
    @classmethod
    def check_source(cls, value: str) -> str:
        parsed = urlsplit(value)
        if not parsed.hostname or parsed.username is not None or parsed.port not in (None, 443):
            raise ValueError("원문 출처 주소를 확인하세요")
        return value


class PanelAnalysis(_StrictModel):
    generated_at: AwareDatetime
    summary: Annotated[NonBlank, Field(max_length=2000)]
    risks: Annotated[NonBlank, Field(max_length=2000)]
    agreement: Annotated[NonBlank, Field(max_length=1500)]
    disagreement: Annotated[NonBlank, Field(max_length=1500)]
    masters: Annotated[list[Opinion], Field(min_length=12, max_length=12)]
    experts: Annotated[list[Opinion], Field(min_length=12, max_length=12)]
    evidence: Annotated[list[DocumentEvidence], Field(max_length=20)] = Field(default_factory=list)
    # 실제 재무 입력을 사용한 경우에만 true. 구형 전송본은 false 로 읽는다.
    fundamentalsInjected: bool = False
