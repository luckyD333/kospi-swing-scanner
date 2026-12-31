"""JS 숫자 → 문자열 변환. 판정 문구가 원본과 글자 단위로 같도록 맞춘다."""
from __future__ import annotations

import math
from decimal import ROUND_HALF_UP, Decimal

from .indicators import js_round


def to_fixed(x: float, digits: int) -> str:
    """Number.prototype.toFixed. 이진 실수의 정확한 값을 기준으로 절반은 0 에서 먼 쪽으로 올린다."""
    if x == 0:
        x = 0.0  # JS 는 -0 의 부호를 버린다
    return f"{Decimal(x).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP):f}"


def number_str(x: float) -> str:
    """템플릿 문자열 안의 숫자. 2.0 은 "2", 1.25 는 "1.25"."""
    return str(int(x)) if x == int(x) else repr(float(x))


def round_locale(x: float) -> str:
    """Math.round(x).toLocaleString(). -0.5 이상 0 미만은 JS 에서 -0 이라 "-0" 이 된다."""
    rounded = js_round(x)
    return "-0" if rounded == 0 and math.copysign(1.0, x) < 0 else f"{rounded:,}"


def fmt_pct(x: float | None) -> str:
    """비율(0.05)을 부호 있는 퍼센트("+5.00%")로."""
    if x is None:
        return "확인 불가"
    return f"{'+' if x >= 0 else ''}{to_fixed(x * 100, 2)}%"
