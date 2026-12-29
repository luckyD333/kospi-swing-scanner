"""Muse 최종 추천 수신 페이로드와 저장 파일 스키마."""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

KST = timezone(timedelta(hours=9))


def _check_iso_datetime(value: str) -> str:
    # 브라우저에서도 읽도록 KST ISO 문자열로 통일한다.
    # fromisoformat 은 날짜 뒤 구분자로 아무 문자나 받아 "2026-12-28+09:00" 을 09:00 시각으로
    # 읽으므로, 시각이 있는지를 먼저 따로 확인한다.
    if not re.match(r"[^T ]+[T ][0-9]{2}", value):
        raise ValueError("ISO 8601 datetime 이어야 하며 시각이 필요합니다")
    # Python 3.10 의 fromisoformat 은 "Z" 를 모르므로 offset 으로 바꿔 검사한다.
    normalized = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(normalized)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=KST)
        return parsed.astimezone(KST).isoformat()
    except (ValueError, OverflowError) as exc:
        raise ValueError("ISO 8601 datetime 이어야 합니다") from exc


IsoDateTimeStr = Annotated[str, AfterValidator(_check_iso_datetime)]
LongText = Annotated[str, Field(max_length=2000)]
ShortText = Annotated[str, Field(max_length=100)]
PositiveNumber = Annotated[float, Field(gt=0)]
Percent = Annotated[float, Field(ge=0, le=100)]
StyleVotes = Annotated[int, Field(ge=0, le=4)]
JudgeCount = Annotated[int, Field(ge=0)]


class _StrictModel(BaseModel):
    # 알 수 없는 필드, 암묵적 형 변환("3" → 3, true → 1), NaN/Infinity 를 모두 거부한다.
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Expert2Votes(_StrictModel):
    """판정2 거장 12명의 스타일별 찬성 수 (스타일당 4명)."""

    short: StyleVotes | None = None
    mid: StyleVotes | None = None
    long: StyleVotes | None = None


class Judges24(_StrictModel):
    """판정단 24명 투표 요약."""

    buy: JudgeCount
    neutral: JudgeCount
    sell: JudgeCount
    hold: JudgeCount

    @model_validator(mode="after")
    def _check_total(self) -> Judges24:
        if self.buy + self.neutral + self.sell + self.hold > 24:
            raise ValueError("judges24 합계는 24 이하여야 합니다")
        return self


class _Vote(_StrictModel):
    name: ShortText = Field(pattern=r"\S")
    reason: Annotated[str, Field(max_length=500)] | None = None


class ExpertVote(_Vote):
    stance: Literal["for", "against", "neutral", "hold"]


class MasterVote(ExpertVote):
    style: Literal["short", "mid", "long"]


class JudgeVote(_Vote):
    stance: Literal["buy", "neutral", "sell", "hold"]


class VotesDetail(_StrictModel):
    expert1: Annotated[list[ExpertVote], Field(max_length=6)] | None = None
    masters: Annotated[list[MasterVote], Field(max_length=12)] | None = None
    judges24: Annotated[list[JudgeVote], Field(max_length=24)] | None = None

    @field_validator("masters")
    @classmethod
    def validate_style_counts(cls, masters: list[MasterVote] | None) -> list[MasterVote] | None:
        if masters:
            counts = Counter(master.style for master in masters)
            if any(count > 4 for count in counts.values()):
                raise ValueError("masters는 스타일별로 최대 4명까지 허용됩니다")
        return masters


class DiscussionTurn(_StrictModel):
    speaker: ShortText = Field(pattern=r"\S")
    role: Literal["전문가", "거장", "판정단", "의장"]
    stance: Literal["for", "against", "neutral", "hold", "buy", "sell", "final"] | None = None
    text: LongText = Field(pattern=r"\S")
    code: Annotated[str, Field(pattern=r"^[0-9A-Za-z]{6}$")] | None = None

    @model_validator(mode="after")
    def check_final(self) -> DiscussionTurn:
        if self.stance == "final" and self.role != "의장":
            raise ValueError("최종 선정은 의장만 표시할 수 있습니다")
        return self


Sentence = Annotated[LongText, Field(pattern=r"\S")]


class GroupConclusions(_StrictModel):
    expert: Sentence | None = None
    masters: Sentence | None = None
    judges: Sentence | None = None


class MusePick(_StrictModel):
    rank: int = Field(ge=1)
    code: str = Field(pattern=r"^[0-9A-Za-z]{6}$")
    name: ShortText = Field(pattern=r"\S")
    price: PositiveNumber | None = None
    pct_change: float | None = None
    score: Percent | None = None
    stage: str | None = None
    core_matches: list[ShortText] = Field(default_factory=list, max_length=20)
    filter_passed: bool | None = None
    win_prob: Percent | None = None
    expert1_votes: Annotated[int, Field(ge=0, le=6)] | None = None
    expert2_votes: Expert2Votes | None = None
    judges24: Judges24 | None = None
    group_conclusions: GroupConclusions | None = None
    votes_detail: VotesDetail | None = None
    entry: PositiveNumber | None = None
    stop: PositiveNumber | None = None
    target: PositiveNumber | None = None
    reason: LongText = Field(pattern=r"\S")
    counter: LongText = ""


class MuseResultsPayload(_StrictModel):
    schema_version: str = "1.0"
    edition: Literal["intraday", "close"] | None = None
    source: str = "muse"
    generated_at: IsoDateTimeStr
    market_summary: LongText = ""
    discussion: list[DiscussionTurn] = Field(default_factory=list, max_length=500)
    picks: list[MusePick] = Field(min_length=1, max_length=10)

    @field_validator("picks")
    @classmethod
    def _check_unique_picks(cls, value: list[MusePick]) -> list[MusePick]:
        if len({pick.rank for pick in value}) != len(value):
            raise ValueError("picks 의 rank 는 중복될 수 없습니다")
        if len({pick.code.upper() for pick in value}) != len(value):
            raise ValueError("picks 의 code 는 중복될 수 없습니다")
        return value


class StoredMuseResults(MuseResultsPayload):
    """저장 파일의 이력 1건."""

    received_at: IsoDateTimeStr


class MuseResultsFile(_StrictModel):
    """muse_results.json 전체 구조."""

    history: list[StoredMuseResults]
