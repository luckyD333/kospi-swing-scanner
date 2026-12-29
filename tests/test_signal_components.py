"""전략 고유 신호 컴포넌트 빌더 단위 테스트.

각 전략의 metadata dict 가 입력일 때, 사용자가 보는 ✓/⚠ 컴포넌트 리스트가
어떻게 만들어지는지 검증한다. UI 표시용이므로 순서·라벨·값 형식까지 고정한다.
"""
from __future__ import annotations

from output.signal_components import build_signal_components


# ---------------------------------------------------------------------------
# 전략 1 — Mean Reversion (RSI + BB + 쌍바닥 + 장악형 양봉)
# ---------------------------------------------------------------------------

def test_strategy_one_full_triggers_all_ok():
    metadata = {
        "rsi_14": 28.5,
        "triggers_fired": [
            "bb_lower_breach", "bullish_engulfing", "double_bottom", "rsi_oversold",
        ],
        "confirmation_level": "STRONG",
    }
    components = build_signal_components(metadata, "strategy_one_d_v2")

    keys = [c["key"] for c in components]
    assert keys == ["rsi_oversold", "bb_lower_touch", "double_bottom", "bullish_engulfing"]
    assert all(c["status"] == "ok" for c in components)

    rsi = next(c for c in components if c["key"] == "rsi_oversold")
    assert rsi["label"] == "RSI 과매도"
    assert rsi["value"] == "28.5"


def test_strategy_one_rsi_warn_zone():
    metadata = {
        "rsi_14": 33.0,
        "triggers_fired": ["double_bottom"],
        "confirmation_level": "MEDIUM",
    }
    components = build_signal_components(metadata, "strategy_one_d_v2")
    rsi = next(c for c in components if c["key"] == "rsi_oversold")
    assert rsi["status"] == "warn"
    assert rsi["value"] == "33.0"


def test_strategy_one_missing_trigger_omitted():
    metadata = {"rsi_14": 28.5, "triggers_fired": ["double_bottom"]}
    components = build_signal_components(metadata, "strategy_one_d_v2")
    keys = {c["key"] for c in components}
    # bb_lower_touch / bullish_engulfing 은 triggers_fired 에 없음 → 미포함
    assert "bb_lower_touch" not in keys
    assert "bullish_engulfing" not in keys
    assert "double_bottom" in keys
    assert "rsi_oversold" in keys


def test_strategy_one_rsi_above_threshold_omitted():
    metadata = {"rsi_14": 50.0, "triggers_fired": ["double_bottom"]}
    components = build_signal_components(metadata, "strategy_one_d_v2")
    keys = {c["key"] for c in components}
    # 중립 RSI 는 컴포넌트에서 빠짐 (35 초과)
    assert "rsi_oversold" not in keys


def test_strategy_one_w_v2_uses_same_rules():
    metadata = {"rsi_14": 25.0, "triggers_fired": ["rsi_oversold", "double_bottom"]}
    components = build_signal_components(metadata, "strategy_one_w_v2")
    assert any(c["key"] == "rsi_oversold" for c in components)
    assert any(c["key"] == "double_bottom" for c in components)


def test_strategy_one_fallback_variant_r1_uses_same_rules():
    metadata = {"rsi_14": 25.0, "triggers_fired": ["double_bottom"]}
    components = build_signal_components(metadata, "strategy_one_d_v2_r1")
    keys = {c["key"] for c in components}
    assert "rsi_oversold" in keys
    assert "double_bottom" in keys


# ---------------------------------------------------------------------------
# 일반 동작 — 미지정 전략, metadata 누락, 'all' aggregator
# ---------------------------------------------------------------------------

def test_unknown_strategy_returns_empty():
    components = build_signal_components({"rsi_14": 28.5}, "strategy_unknown")
    assert components == []


def test_all_aggregator_returns_empty():
    """'all' 통합 entry 는 매칭별 표시이므로 컴포넌트 별도 산출하지 않는다."""
    components = build_signal_components({"rsi_14": 28.5}, "all")
    assert components == []


def test_empty_metadata_returns_empty_list():
    components = build_signal_components({}, "strategy_one_d_v2")
    assert components == []


def test_metadata_none_safe():
    components = build_signal_components(None, "strategy_one_d_v2")  # type: ignore[arg-type]
    assert components == []


def test_components_dict_shape():
    """반환 dict 는 key/label/status/value 4개 필드만 포함해 직렬화 안정성을 보장."""
    metadata = {"rsi_14": 28.5, "triggers_fired": ["rsi_oversold"]}
    components = build_signal_components(metadata, "strategy_one_d_v2")
    assert components, "RSI 과매도 컴포넌트가 산출되어야 한다"
    sample = components[0]
    assert set(sample.keys()) == {"key", "label", "status", "value"}
    assert sample["status"] in ("ok", "warn", "miss")
