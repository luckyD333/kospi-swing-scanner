"""전략별 진입 시그널 컴포넌트 빌더.

매칭(전략) 카드의 ✓/⚠ 리스트에 노출할 컴포넌트를 metadata 에서 추출.
잠재력·기회 점수의 4축과 달리 전략마다 키 셋과 의미가 다르므로 룰을 전략별로 둔다.

각 룰은 metadata dict 를 받아 {key,label,status,value} dict 또는 None 을 반환한다.
None 이면 컴포넌트 리스트에서 누락된다 (조건 미충족 또는 metadata 결측).
"""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

from core.engine.judge.definitions import SCREEN_NAMES

# 전략 1 fallback 변형 (_r1/_r2) 와 timeframe 변형은 동일 룰을 공유.
# strategy_id 정규화 단계에서 base id 로 매핑.
_STRATEGY_ID_BASE: dict[str, str] = {
    "strategy_one_d_v2":      "strategy_one",
    "strategy_one_w_v2":      "strategy_one",
    "strategy_one_1h_v2":     "strategy_one",
    "strategy_one_d_v2_r1":   "strategy_one",
    "strategy_one_d_v2_r2":   "strategy_one",
    "strategy_one_w_v2_r1":   "strategy_one",
    "strategy_one_w_v2_r2":   "strategy_one",
    "strategy_one_1h_v2_r1":  "strategy_one",
    "strategy_one_1h_v2_r2":  "strategy_one",

    "strategy_six_channel_grid": "strategy_six",
    "strategy_six_channel_grid_w": "strategy_six",

    "strategy_seven_cfi": "strategy_seven",

    "strategy_core_r1": "strategy_core",
    "strategy_core_r5": "strategy_core",
    "strategy_core_r3": "strategy_core",
    "strategy_core_r4": "strategy_core",
}


@dataclass(frozen=True)
class _Rule:
    key: str
    label: str
    builder: Callable[[dict], dict | None]


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _component(key: str, label: str, status: str, value: str | None) -> dict:
    return {"key": key, "label": label, "status": status, "value": value}


def _has_trigger(metadata: dict, *keys: str) -> bool:
    fired = set(metadata.get("triggers_fired") or [])
    return any(k in fired for k in keys)


# ---------------------------------------------------------------------------
# 전략 1 — Mean Reversion (RSI + BB + 쌍바닥 + 장악형 양봉)
# ---------------------------------------------------------------------------

def _one_rsi(metadata: dict) -> dict | None:
    rsi = metadata.get("rsi_14")
    if rsi is None or math.isnan(float(rsi)):  # NaN
        return None
    rsi = float(rsi)
    if rsi < 30:
        status = "ok"
    elif rsi < 35:
        status = "warn"
    else:
        return None
    return _component("rsi_oversold", "RSI 과매도", status, f"{rsi:.1f}")


def _one_bb(metadata: dict) -> dict | None:
    if not _has_trigger(metadata, "bb_lower_breach"):
        return None
    return _component("bb_lower_touch", "BB 하단 터치", "ok", None)


def _one_double_bottom(metadata: dict) -> dict | None:
    if not _has_trigger(metadata, "double_bottom"):
        return None
    return _component("double_bottom", "쌍바닥", "ok", None)


def _one_engulfing(metadata: dict) -> dict | None:
    if not _has_trigger(metadata, "bullish_engulfing"):
        return None
    return _component("bullish_engulfing", "장악형 양봉", "ok", None)


# ---------------------------------------------------------------------------
# 전략 6 — Channel Grid (추세선·채널 격자)
# ---------------------------------------------------------------------------

def _six_breakout(m: dict) -> dict | None:
    bars = m.get("bars_since_breakout")
    if bars is None:
        return None
    return _component("baseline_breakout", "기준선 상향 돌파", "ok", f"{bars}봉 전")


def _six_touch(m: dict) -> dict | None:
    kind = m.get("touch_kind")
    if kind is None:
        return None
    where = "지지선" if kind == "support" else f"레벨 {m.get('grid_level')}"
    return _component("line_touch", "선 리테스트", "ok", where)


def _six_confluence(m: dict) -> dict | None:
    if "confluence" not in m:
        return None
    ok = bool(m["confluence"])
    return _component("confluence", "격자·지지선 합류", "ok" if ok else "warn",
                       "겹침" if ok else "단독")


def _six_target_line(m: dict) -> dict | None:
    kind = m.get("target_kind")
    level = m.get("target_level")
    if kind is None and level is None:
        return None
    if kind != "support" and level is None:
        return None
    value = "지지선" if kind == "support" else f"레벨 {level}"
    if m.get("target_confluence"):
        value += " · 합류"
    # "info" status 가 다른 빌더에 없어 (target_confluence 무관) "ok" 로 고정
    return _component("target_line", "목표선", "ok", value)


def _six_channel_width(m: dict) -> dict | None:
    width = m.get("channel_width")
    if width is None:
        return None
    atr = m.get("atr_14")
    if atr:
        value = f"{width:,.0f}원 ({width / atr:.1f}×ATR)"
    else:
        value = f"{width:,.0f}원"
    return _component("channel_width", "채널 폭 W", "ok", value)


def _six_baseline_slope(m: dict) -> dict | None:
    slope = m.get("baseline_slope")
    if slope is None:
        return None
    return _component("baseline_slope", "기준선 기울기", "ok", f"{slope:+.2f}원/봉")


# ---------------------------------------------------------------------------
# 전략 7 — CFI Reversal (하이킨아시 추세 전환)
# ---------------------------------------------------------------------------

def _seven_breakout(m: dict) -> dict | None:
    strength = m.get("breakout_strength")
    if strength is None:
        return None
    return _component("ha_breakout", "하이킨아시 채널 돌파", "ok",
                      f"채널 상단 +{float(strength):.2f}×ATR")


def _seven_flip(m: dict) -> dict | None:
    if not m.get("direction_flipped"):
        return None
    tsl = m.get("tsl")
    value = f"tsl {float(tsl):,.0f}원 상향" if tsl is not None else "하락 → 상승"
    return _component("dir_flip", "추세 전환", "ok", value)


def _seven_poc(m: dict) -> dict | None:
    poc = m.get("poc")
    if poc is None:
        return None
    above = bool(m.get("poc_above"))
    value = f"POC {float(poc):,.0f}원 {'위' if above else '아래'}"
    return _component("poc_above", "매물대", "ok" if above else "warn", value)


def _seven_fib(m: dict) -> dict | None:
    fib = m.get("fib_618")
    if fib is None:
        return None
    touched = bool(m.get("fib_touch"))
    value = f"61.8% {float(fib):,.0f}원 {'접점' if touched else '이탈'}"
    return _component("fib_touch", "피보나치 되돌림", "ok" if touched else "warn", value)


# ---------------------------------------------------------------------------
# 핵심 조합 R1·R5·R3·R4 (판정 엔진 결과)
# ---------------------------------------------------------------------------

def _core_combo(m: dict) -> dict | None:
    name = SCREEN_NAMES.get(m.get("core_id") or "")
    return None if name is None else _component("core_combo", "핵심 조합", "ok", name)


def _core_verdict(m: dict) -> dict | None:
    verdict = m.get("verdict")
    if verdict is None:
        return None
    score = m.get("judge_score")
    value = verdict if score is None else f"{verdict} · {score}점"
    return _component("judge_verdict", "타점 판정", "ok" if verdict in ("매수", "분할매수") else "warn", value)


def _core_stage(m: dict) -> dict | None:
    stage = m.get("stage")
    if stage is None:
        return None
    return _component("judge_stage", "시그널 단계", "ok", f"{stage}단계 {m.get('stage_name') or ''}".strip())


def _core_breakout_line(m: dict) -> dict | None:
    line = m.get("breakout_line")
    return None if line is None else _component("breakout_line", "돌파선", "ok", f"{line:,.0f}원")


# ---------------------------------------------------------------------------
# 전략 ID → 룰 매핑
# ---------------------------------------------------------------------------

_RULES_BY_BASE: dict[str, list[_Rule]] = {
    "strategy_one": [
        _Rule("rsi_oversold",      "RSI 과매도",      _one_rsi),
        _Rule("bb_lower_touch",    "BB 하단 터치",    _one_bb),
        _Rule("double_bottom",     "쌍바닥",          _one_double_bottom),
        _Rule("bullish_engulfing", "장악형 양봉",     _one_engulfing),
    ],
    "strategy_six": [
        _Rule("baseline_breakout", "기준선 돌파",   _six_breakout),
        _Rule("line_touch",        "선 리테스트",   _six_touch),
        _Rule("confluence",        "합류",          _six_confluence),
        _Rule("target_line",       "목표선",        _six_target_line),
        _Rule("channel_width",     "채널 폭 W",     _six_channel_width),
        _Rule("baseline_slope",    "기준선 기울기", _six_baseline_slope),
    ],
    "strategy_seven": [
        _Rule("ha_breakout", "하이킨아시 채널 돌파", _seven_breakout),
        _Rule("dir_flip",    "추세 전환",           _seven_flip),
        _Rule("poc_above",   "매물대",              _seven_poc),
        _Rule("fib_touch",   "피보나치 되돌림",     _seven_fib),
    ],
    "strategy_core": [
        _Rule("core_combo",    "핵심 조합",   _core_combo),
        _Rule("judge_verdict", "타점 판정",   _core_verdict),
        _Rule("judge_stage",   "시그널 단계", _core_stage),
        _Rule("breakout_line", "돌파선",      _core_breakout_line),
    ],
}


def build_signal_components(metadata: dict | None, strategy_id: str) -> list[dict]:
    """전략별 진입 시그널 컴포넌트 리스트 산출.

    반환 dict 는 4개 필드 고정: key, label, status (ok/warn/miss), value (str | None).
    'all' 통합 entry 또는 미지정 전략은 빈 리스트를 반환한다.
    """
    if not metadata:
        return []
    base = _STRATEGY_ID_BASE.get(strategy_id)
    rules = _RULES_BY_BASE.get(base or "")
    if not rules:
        return []
    components: list[dict] = []
    for rule in rules:
        comp = rule.builder(metadata)
        if comp is not None:
            components.append(comp)
    return components
