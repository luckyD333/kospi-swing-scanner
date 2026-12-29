"""
tests/test_entry_gate.py — 전략별 entry gate 정책 매트릭스 단위 테스트.

TDD: Red → Green → Verify
"""
import pytest

from core.decision.entry_gate import (
    ENTRY_GATE_POLICY,
    STRONG_SETUP_THRESHOLD,
    is_strategy_allowed,
)


@pytest.fixture
def trend_strong_only(monkeypatch):
    """추세 계열 기본 기준값(60) 검증용 — 전략 6 의 RANGE_TIGHT 를 allow_strong_only 로 바꾼다.

    운영 정책에서 allow_strong_only 를 쓰는 전략은 전략 1 뿐이라 기본 기준값 경로를
    타는 조합이 없다. 판정 로직 자체의 회귀를 막기 위해 정책 셀만 임시로 교체한다.
    """
    monkeypatch.setitem(
        ENTRY_GATE_POLICY,
        "strategy_six",
        {**ENTRY_GATE_POLICY["strategy_six"], "RANGE_TIGHT": "allow_strong_only"},
    )


class TestEntryGatePolicy:
    """Entry gate 정책 매트릭스 검증."""

    def test_policy_coverage(self):
        """운영 전략 1·6·7 과 핵심 조합만 정책 매트릭스에 포함됨."""
        assert set(ENTRY_GATE_POLICY) == {
            "strategy_one",
            "strategy_six",
            "strategy_seven",
            "strategy_core",
        }

    def test_all_regimes_covered(self):
        """각 전략별로 모든 7개 regime이 정의됨."""
        regimes = [
            "UPTREND_STRONG",
            "UPTREND_WEAK",
            "RANGE_TIGHT",
            "RANGE",
            "DOWNTREND_WEAK",
            "DOWNTREND_STRONG",
            "MIXED",
        ]
        for strategy in ENTRY_GATE_POLICY:
            policy = ENTRY_GATE_POLICY[strategy]
            assert len(policy) == 7, f"{strategy}에 regime 누락"
            for regime in regimes:
                assert regime in policy, f"{strategy}에서 {regime} 누락"

    def test_downtrend_strong_always_block(self):
        """DOWNTREND_STRONG → 모든 전략 차단."""
        for strategy in ENTRY_GATE_POLICY:
            policy = ENTRY_GATE_POLICY[strategy]
            assert policy["DOWNTREND_STRONG"] == "block"


class TestIsStrategyAllowed:
    """is_strategy_allowed() 함수 단위 테스트."""

    def test_allow_action(self):
        """action=allow → 항상 True."""
        # strategy_one이 UPTREND_WEAK에서 allow
        assert is_strategy_allowed("strategy_one_d_v2", "UPTREND_WEAK") is True

    def test_block_action(self):
        """action=block → 항상 False."""
        # 모든 전략이 DOWNTREND_STRONG에서 block
        assert is_strategy_allowed("strategy_one_d_v2", "DOWNTREND_STRONG") is False
        assert is_strategy_allowed("strategy_six_channel_grid", "DOWNTREND_STRONG") is False

    def test_allow_strong_only_with_high_setup(self):
        """action=allow_strong_only + setup_score ≥ 60 → True."""
        # strategy_one이 RANGE_TIGHT에서 allow_strong_only
        assert (
            is_strategy_allowed(
                "strategy_one_d_v2", "RANGE_TIGHT", setup_score=70
            )
            is True
        )

    def test_allow_strong_only_with_low_setup(self):
        """action=allow_strong_only + setup_score 가 전략군 기준값 미만 → False."""
        # 평균 회귀 기준값은 50 이므로 하단권 단독(35) 은 통과하지 못한다.
        assert (
            is_strategy_allowed(
                "strategy_one_d_v2", "RANGE_TIGHT", setup_score=35
            )
            is False
        )

    def test_allow_strong_only_no_setup_score(self):
        """action=allow_strong_only + setup_score=None → False."""
        assert (
            is_strategy_allowed("strategy_one_d_v2", "RANGE_TIGHT", setup_score=None)
            is False
        )

    def test_normalize_family_variant_one(self):
        """strategy_one_d_v2 → strategy_one."""
        # UPTREND_STRONG은 allow_strong_only이므로 setup_score 필요
        assert is_strategy_allowed("strategy_one_d_v2", "UPTREND_STRONG", setup_score=70) is True
        assert is_strategy_allowed("strategy_one_d_v2", "UPTREND_STRONG") is False

    def test_normalize_family_variant_six(self):
        """strategy_six_channel_grid → strategy_six (추세 계열 정책)."""
        assert is_strategy_allowed("strategy_six_channel_grid", "UPTREND_STRONG") is True
        assert is_strategy_allowed("strategy_six_channel_grid", "RANGE") is False
        assert is_strategy_allowed("strategy_six_channel_grid", "DOWNTREND_STRONG") is False

    def test_unknown_strategy_defaults_block(self):
        """미정의 전략 family → block."""
        # unknown family는 정책 매트릭스에 없으므로 get() 기본값 'block'
        assert is_strategy_allowed("strategy_unknown", "UPTREND_STRONG") is False

    def test_strong_setup_threshold_constant(self):
        """STRONG_SETUP_THRESHOLD 상수 정의 확인."""
        assert STRONG_SETUP_THRESHOLD == 60

    def test_boundary_setup_score_59(self, trend_strong_only):
        """추세 추종 setup_score = 59 (경계값 - 1) → 미통과."""
        assert (
            is_strategy_allowed(
                "strategy_six_channel_grid", "RANGE_TIGHT", setup_score=59
            )
            is False
        )

    def test_boundary_setup_score_60(self, trend_strong_only):
        """추세 추종 setup_score = 60 (경계값) → 통과."""
        assert (
            is_strategy_allowed(
                "strategy_six_channel_grid", "RANGE_TIGHT", setup_score=60
            )
            is True
        )


class TestStrategyPolicies:
    """전략별 정책 상세 검증."""

    def test_strategy_one_uptrend_strong(self):
        """Strategy 1 (평균 회귀): UPTREND_STRONG → allow_strong_only (풀백만)."""
        policy_action = ENTRY_GATE_POLICY["strategy_one"]["UPTREND_STRONG"]
        assert policy_action == "allow_strong_only"

    def test_strategy_one_range_tight(self):
        """Strategy 1: RANGE_TIGHT → allow_strong_only."""
        policy_action = ENTRY_GATE_POLICY["strategy_one"]["RANGE_TIGHT"]
        assert policy_action == "allow_strong_only"


class TestMeanReversionGate:
    """전략 1(평균 회귀) 전용 게이트 동작."""

    def test_전략일_하락약세는_무조건_허용(self):
        """평균 회귀 신호는 정의상 하락 구간에서 나오므로 DOWNTREND_WEAK 를 허용한다."""
        assert ENTRY_GATE_POLICY["strategy_one"]["DOWNTREND_WEAK"] == "allow"
        assert is_strategy_allowed("strategy_one_d_v2", "DOWNTREND_WEAK") is True
        assert (
            is_strategy_allowed("strategy_one_d_v2", "DOWNTREND_WEAK", setup_score=0)
            is True
        )

    def test_강한셋업_기준값은_전략군별로_다르다(self, trend_strong_only):
        """평균 회귀 만점은 70, 추세 추종 만점은 90 이므로 기준값을 50 과 60 으로 나눈다."""
        assert is_strategy_allowed("strategy_one_d_v2", "MIXED", setup_score=50) is True
        assert is_strategy_allowed("strategy_one_d_v2", "MIXED", setup_score=35) is False
        assert (
            is_strategy_allowed("strategy_six_channel_grid", "RANGE_TIGHT", setup_score=50)
            is False
        )
        assert (
            is_strategy_allowed("strategy_six_channel_grid", "RANGE_TIGHT", setup_score=60)
            is True
        )

    def test_하락강세는_여전히_차단(self):
        """게이트를 완화해도 강한 하락 추세의 매수는 막는다."""
        assert (
            is_strategy_allowed("strategy_one_d_v2", "DOWNTREND_STRONG", setup_score=70)
            is False
        )
