"""LLM 필터·가격 판정 수신 페이로드와 저장 파일 스키마."""
from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from .muse import IsoDateTimeStr, ShortText, _StrictModel

Code = Annotated[str, Field(pattern=r"^[0-9A-Za-z]{6}$")]
Label = Annotated[ShortText, Field(pattern=r"\S")]
PublicText = Annotated[str, Field(max_length=500, pattern=r"\S")]
# LLM 이 형식을 틀린 값도 탈락으로 기록해야 하므로 스칼라면 받고, 옳은지는 core.llm_judgment 가 정한다.
RawValue = ShortText | bool | int | float | None
RawText = Annotated[str, Field(max_length=500)] | bool | int | float | None


class FilterResponse(_StrictModel):
    """승인 계약의 필터 응답. passed 는 LLM 의 판단이며 최종 통과 여부는 서버가 정한다.

    필드 이름은 계약에 있는 것만 받는다. 보유 정보나 투표 필드가 있으면 422 다.
    """

    passed: RawValue = None
    win_prob: RawValue = None
    reason: RawText = None


class PriceResponse(_StrictModel):
    """승인 계약의 가격 응답. skip 이면 가격이 null 일 수 있다."""

    action: RawValue = None
    entryPrice: RawValue = None
    chaseLimit: RawValue = None
    stopPrice: RawValue = None
    targetPrice: RawValue = None
    excludeCode: RawValue = None
    reason: RawText = None
    win_prob: RawValue = None


class LegacyFilterResponse(_StrictModel):
    """이전 형식. passed 와 action 을 함께 보내면 어느 형식도 아니므로 422 다."""

    action: RawValue = None
    win_prob: RawValue = None
    excludeCode: RawValue = None


class LegacyPriceResponse(_StrictModel):
    entry: RawValue = None
    stop: RawValue = None
    target: RawValue = None
    chaseLimit: RawValue = None
    win_prob: RawValue = None


class LlmJudgmentPayload(_StrictModel):
    """통과 여부를 받는 필드는 없다. 서버가 두 응답을 검증해 정한다."""

    id: Label
    code: Code
    name: Label | None = None
    source: Literal["final", "strategy", "screener"]
    strategy: Label | None = None
    timeframe: Annotated[str, Field(pattern=r"^[1-9][0-9]{0,2}[mhDW]$")] | None = None
    style: Literal["swing", "day"]
    filter: FilterResponse | LegacyFilterResponse | None
    price: PriceResponse | LegacyPriceResponse | None
    reason: PublicText | None = None
    state_summary: PublicText | None = None
    # 판정에 넣은 원시 상태. 비공개 이력에만 남기고 조회 응답에는 넣지 않는다.
    state: dict[str, Any] | None = None
    judged_at: IsoDateTimeStr
    model: Label
    prompt_version: Label

    @model_validator(mode="after")
    def _check_strategy(self) -> LlmJudgmentPayload:
        if self.source == "strategy" and (self.strategy is None or self.timeframe is None):
            raise ValueError("source 가 strategy 이면 strategy 와 timeframe 이 필요합니다")
        return self


class StoredPrices(_StrictModel):
    entry: int
    stop: int
    target: int
    chaseLimit: int


class StoredResult(_StrictModel):
    """수신 시점의 core.llm_judgment.ValidationResult. 나중에 규칙이 바뀌어도 그때의 결과를 유지한다."""

    passed: bool
    reasons: list[str]
    prices: StoredPrices | None
    rr: float | None
    excludeCode: str | None
    action: str | None = None
    win_prob: float | None = None
    reason: str | None = None


class StoredLlmJudgment(_StrictModel):
    judgment: LlmJudgmentPayload
    result: StoredResult
    received_at: IsoDateTimeStr


class LlmJudgmentsFile(_StrictModel):
    """llm_judgments/<종목코드>.json 전체 구조. history 는 수신순이다."""

    code: Code
    history: list[StoredLlmJudgment]
