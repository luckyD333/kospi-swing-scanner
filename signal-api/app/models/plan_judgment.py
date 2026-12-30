"""LLM shadow 판정 수신 페이로드와 저장 파일 스키마."""
from __future__ import annotations

import re
from datetime import date
from typing import Annotated, Literal

from pydantic import AfterValidator, Field, field_validator

from .muse import IsoDateTimeStr, ShortText, _StrictModel


def _check_date(value: str) -> str:
    # 파일 이름으로 쓰므로 fromisoformat 이 받는 다른 형식(20261230, 2026-W53-3)은 거부한다.
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("YYYY-MM-DD 형식이어야 합니다")
    date.fromisoformat(value)
    return value


DateStr = Annotated[str, AfterValidator(_check_date)]


class PlanJudgment(_StrictModel):
    """가격 필드는 없다. 정의되지 않은 필드를 거부하므로 새 진입·손절·목표가를 보낼 수 없다."""

    code: str = Field(pattern=r"^[0-9A-Za-z]{6}$")
    decision: Literal["approve", "reduce", "reject"]
    reason: Annotated[str, Field(max_length=500, pattern=r"\S")]
    judged_at: IsoDateTimeStr
    model: ShortText = Field(pattern=r"\S")
    prompt_version: ShortText = Field(pattern=r"\S")
    input_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class PlanJudgmentsPayload(_StrictModel):
    date: DateStr
    judgments: list[PlanJudgment] = Field(min_length=1, max_length=500)

    @field_validator("judgments")
    @classmethod
    def _check_unique_codes(cls, value: list[PlanJudgment]) -> list[PlanJudgment]:
        if len({row.code for row in value}) != len(value):
            raise ValueError("한 요청에 같은 code 를 두 번 보낼 수 없습니다")
        return value


class StoredPlanJudgment(PlanJudgment):
    received_at: IsoDateTimeStr


class PlanJudgmentsFile(_StrictModel):
    """plan_judgments/YYYY-MM-DD.json 전체 구조. history 는 수신순이다."""

    date: DateStr
    history: list[StoredPlanJudgment]
