"""LLM 필터·가격 판정 수신 페이로드와 저장 파일 스키마."""
from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from .muse import IsoDateTimeStr, ShortText, _StrictModel

Code = Annotated[str, Field(pattern=r"^[0-9A-Za-z]{6}$")]
Label = Annotated[ShortText, Field(pattern=r"\S")]
PublicText = Annotated[str, Field(max_length=500, pattern=r"\S")]
# LLM 이 형식을 틀린 값도 탈락으로 기록해야 하므로 스칼라면 받고, 옳은지는 core.engine.llm_judgment 가 정한다.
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
    source: Literal["final", "strategy", "screener", "universe"]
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
    # 아래 두 필드가 생기기 전 이력에는 없다
    expires_at: IsoDateTimeStr | None = None
    input_hash: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None
    model: Label
    prompt_version: Label

    @model_validator(mode="after")
    def _check_source(self) -> LlmJudgmentPayload:
        if self.source == "strategy" and (self.strategy is None or self.timeframe is None):
            raise ValueError("source 가 strategy 이면 strategy 와 timeframe 이 필요합니다")
        if self.source == "universe":
            if self.strategy is not None:
                raise ValueError("source 가 universe 이면 strategy 를 보낼 수 없습니다")
            if None in (self.timeframe, self.expires_at, self.input_hash):
                raise ValueError("source 가 universe 이면 timeframe, expires_at, input_hash 가 필요합니다")
        if self.expires_at and datetime.fromisoformat(self.expires_at) <= datetime.fromisoformat(self.judged_at):
            raise ValueError("expires_at 은 judged_at 보다 뒤여야 합니다")
        return self


class LlmJudgmentBatch(_StrictModel):
    """항목은 하나씩 따로 검증한다. 틀린 항목이 있어도 나머지는 저장한다."""

    judgments: list[Any] = Field(min_length=1, max_length=100)


class StoredPrices(_StrictModel):
    entry: int
    stop: int
    target: int
    chaseLimit: int


class StoredResult(_StrictModel):
    """수신 시점의 core.engine.llm_judgment.ValidationResult. 나중에 규칙이 바뀌어도 그때의 결과를 유지한다."""

    passed: bool
    reasons: list[str]
    prices: StoredPrices | None
    rr: float | None
    excludeCode: str | None
    action: str | None = None
    win_prob: float | None = None
    reason: str | None = None


class UnreviewedDisclosure(_StrictModel):
    """아직 새 대표 판정에 반영되지 않은 고중요 공시. 전체 집합을 저장한다."""

    title: str
    published_at: IsoDateTimeStr


class StoredLlmJudgment(_StrictModel):
    judgment: LlmJudgmentPayload
    result: StoredResult
    received_at: IsoDateTimeStr
    # 수신 원문과 검증 결과는 유지한다. 기존 이력에는 이 필드가 없다.
    early_expired_at: IsoDateTimeStr | None = None
    # 공시 보류. 구형 이력은 빈 집합·미보류로 읽는다.
    held_at: IsoDateTimeStr | None = None
    unreviewed_disclosures: list[UnreviewedDisclosure] = Field(default_factory=list)
    # 수신 시 검증된 state 에서 확정한다. 대표 색인(state 축소본)에도 남는다.
    fundamentals_injected: bool = False


class LlmJudgmentsFile(_StrictModel):
    """llm_judgments/<종목코드>.json 전체 구조. history 는 수신순이다."""

    code: Code
    history: list[StoredLlmJudgment]


class LatestJudgmentFile(_StrictModel):
    """llm_judgments/latest/<종목코드>.json. 이력 전체를 읽지 않고 대표 판정을 찾는 색인이다.

    history_version 이 지금 이력 파일과 다르면 버리고 다시 만든다. judgment 의 state 에는 비교에 쓰는 값만 있다.
    """

    code: Code
    history_version: list[int]
    judgment: StoredLlmJudgment | None
