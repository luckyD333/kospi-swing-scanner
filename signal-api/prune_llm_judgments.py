"""30거래일이 지난 universe 판정 정리. 기본 동작은 지울 건수 확인만 한다.

batch 저장은 그 종목의 이력을 자동으로 정리한다. 이 명령은 더 판정하지 않는 종목까지 한 번에 정리할 때 쓴다.

최신본과 다른 출처(final, strategy, screener)의 이력은 남긴다. 규칙: docs/llm-judgments-api.md
"""
from __future__ import annotations

import argparse
import sys
from contextlib import nullcontext
from datetime import date, datetime

from app.api.llm_judgments import LlmJudgmentsMalformedError, _file, _load, save_history
from app.api.muse_results import _exclusive_write
from app.models.muse import KST
from app.services.llm_representative import retained
from core.store import Store


def run(today: date, apply: bool = False) -> int:
    """지울(apply 이면 지운) 건수. 손상된 파일이 있으면 나머지를 처리한 뒤 예외를 낸다."""
    removed, malformed = 0, []
    directory = _file("000000").parent
    codes = sorted(
        code for code in Store(directory.parent).list_keys("llm_judgments")
        if code and (code[0].isdigit() or code[0].isupper())
    )
    for code in codes:
        # 수신 API 와 같은 잠금 안에서 읽고 써야 그 사이에 받은 판정을 잃지 않는다
        with _exclusive_write(directory, "llm_judgments") if apply else nullcontext():
            try:
                history = _load(code)
            except LlmJudgmentsMalformedError:
                malformed.append(code)
                continue
            kept = retained(history, today)
            count = len(history) - len(kept)
            if not count:
                continue
            print(code, f"{len(history)}건 중 {count}건")
            removed += count
            if apply:
                save_history(code, kept)
    print("삭제" if apply else "dry-run", f"합계 {removed}건")
    if malformed:
        raise LlmJudgmentsMalformedError(f"손상된 파일: {', '.join(malformed)}")
    return removed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(allow_abbrev=False, description=__doc__)
    parser.add_argument("--apply", action="store_true", help="실제로 지운다")
    args = parser.parse_args()
    try:
        run(datetime.now(KST).date(), args.apply)
    except LlmJudgmentsMalformedError as exc:
        sys.exit(str(exc))
