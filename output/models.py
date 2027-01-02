# output/models.py
from __future__ import annotations
from typing import Literal, Optional
from pydantic import BaseModel, Field, model_validator


class Fundamentals(BaseModel):
    per: Optional[float] = None
    per_negative: bool = False  # PR-A: 적자 sentinel ('—'/'-'/<0). DATA_MISSING 과 구분
    high_52w: Optional[int] = None
    low_52w: Optional[int] = None


class Flow(BaseModel):
    foreign_ratio_pct: Optional[float] = None


class TickerSnapshot(BaseModel):
    ticker: str
    name: str
    name_en: Optional[str] = None
    current_price: int
    # 등락 근거를 확인할 수 없으면 None. 합성 0 을 실제 보합으로 제공하지 않는다.
    change_pct: Optional[float] = None
    # 가격의 실제 관측 시각(분봉 시각·확정 종가 기준 시각). 배치 생성 시각과 다르다.
    quoted_at: Optional[str] = None
    quote_source: Optional[str] = None  # minute | daily_close | supplement_close | live_quote
    volume: int
    market_cap_krw: Optional[int] = None
    fundamentals: Fundamentals
    flow: Flow
    price_history_atr14: Optional[int] = None
    external_links: dict[str, str] = {}
    # timeframe 별 RSI(14). strategy 후보 여부와 무관하게 ticker 의 indicator.
    rsi_by_tf: Optional[dict[str, Optional[float]]] = None


class MarketIndexRaw(BaseModel):
    value: float
    change_pct: float
    quoted_at: Optional[str] = None  # 이 지수를 받은 시각


class MarketSnapshot(BaseModel):
    schema_version: str = "1.0"
    generated_at: str
    source: dict[str, str]
    market_indices: dict[str, MarketIndexRaw]
    tickers: dict[str, TickerSnapshot]
    # strategy 후보 여부와 무관한 시장 국면 (timeframe_scores: {"1d": {...}, "1h": {...}})
    market_regime: Optional[dict] = None
    # 다축 시황 — timeframe → breadth/axes 지표
    market_breadth: Optional[dict] = None
    market_axes: Optional[dict] = None
    # Fear & Greed 컴포지트 (Momentum + Breadth + Volatility) + 30일 sparkline.
    # 형식: {"score": 0-100, "label": "Extreme Fear|...|Extreme Greed",
    #         "components": {"momentum": .., "breadth": .., "volatility": ..},
    #         "history": [{"date": "YYYY-MM-DD", "score": ..}, ...]}
    fear_greed: Optional[dict] = None
    # 옵션시장이 예상하는 향후 변동성. F&G와 합치지 않는 정보용 지표.
    v_kospi: Optional[dict] = None
    # KOSPI 장세 (큰 흐름 + 세부 장세 + 진행도 + 전환 조건). 화면 표시용 정보 지표.
    # 형식은 core/decision/market_phase.build_market_phase 반환값.
    market_phase: Optional[dict] = None


class TradePlanDerived(BaseModel):
    risk_per_share: int
    risk_pct: float
    reward_1_pct: float
    reward_2_pct: Optional[float] = None


class TradePlan(BaseModel):
    entry: int                              # EOD 종가 기반 진입가 (백테스트 참조)
    stop: int                               # 원래 기술적 손절
    target_1: int
    target_2: Optional[int] = None
    rr_ratio: float
    rr_band: Literal["SWEET", "UNDER", "OVER"]
    atr_14: Optional[int] = None
    rsi_14: Optional[float] = None
    derived: Optional[TradePlanDerived] = Field(default=None)

    # PR-C (P1-1): 주문 타입 의도 + 한국어 UI 라벨.
    # entry vs current 비율 기반 분류 — 발주 client 부재이므로 출력 표시 한정.
    order_type_intent: Optional[str] = None      # BREAKOUT / PULLBACK / IMMEDIATE
    order_type_label_ko: Optional[str] = None    # 역지정가 / 지정가 / 시장가 / 상한 지정가

    # 감사 F6: IMMEDIATE 의도 시 갭상승 추격 상한 (entry×1.03 tick 내림).
    # T+1 시가가 이 값 초과 갭상승이면 진입 보류 (WF 검증: 갭 추격 trade 순손실 집단)
    max_chase: Optional[int] = None

    @model_validator(mode="after")
    def compute_derived(self) -> TradePlan:
        risk = self.entry - self.stop
        reward1 = self.target_1 - self.entry
        reward2 = (self.target_2 - self.entry) if self.target_2 else None
        self.derived = TradePlanDerived(
            risk_per_share=abs(risk),
            risk_pct=round(abs(risk) / self.entry * 100, 2),
            reward_1_pct=round(reward1 / self.entry * 100, 2),
            reward_2_pct=round(reward2 / self.entry * 100, 2) if reward2 else None,
        )
        return self


class DecisionFactor(BaseModel):
    key: str
    label: str
    weight: float
    normalized: float
    contribution: float


class RegretFactor(BaseModel):
    """기회 점수(regret_score) 의 4축 breakdown.

    contribution = weight × normalized. 4행 합산이 regret_score 와 일치한다
    (max_drawdown 은 dd_norm 반전 후 값이 normalized 에 들어감).
    """
    key: str
    label: str
    weight: float
    normalized: float
    contribution: float


class DecisionMeta(BaseModel):
    final_score: float
    factors: list[DecisionFactor]
    max_regret: Optional[float] = None
    # 신규 — max_regret 의 명확한 alias. 의미: regret_scorer 의 후회 점수.
    regret_score: Optional[float] = None
    regret_factors: Optional[list[RegretFactor]] = None
    # 시장 국면 가중치 결과. fng_label은 구형 snapshot 역직렬화 호환 전용.
    ensemble_score: Optional[float] = None   # compute_regime_aware_ensemble_score 결과 (raw float)
    regime_label: Optional[str] = None        # 가중치 적용에 사용된 시장 regime (BULL/NEUTRAL/BEAR)
    fng_label: Optional[str] = None
    # 2026-05-20 상황별 최적 holding 추천 (plan: warm-percolating-cosmos.md)
    recommended_holding_bars: Optional[int] = None   # 1~7일 권장 보유 봉 수 (None = SKIP 또는 LOW_CONFIDENCE)
    holding_confidence: Optional[float] = None       # 0.0~1.0 신뢰도 (primary cell trade count 기반)
    holding_status: Optional[str] = None             # "OK" / "SKIP" / "LOW_CONFIDENCE"


class Ranking(BaseModel):
    score: float
    rank: int
    percentile: float
    # 신규 — UI 표시용 신호 강도 (c.score / 10, 0~100). score 는 정렬 키 유지.
    signal_strength: Optional[float] = None
    decision: Optional[DecisionMeta] = None


class LiveQuoteDisplay(BaseModel):
    current_price: str
    change: str
    direction: Literal["up", "down", "flat"]
    volume: str
    market_cap: Optional[str] = None


class LiveQuote(BaseModel):
    current_price: int
    # 등락 근거를 확인할 수 없으면 None. 합성 0 을 실제 보합으로 제공하지 않는다.
    change_pct: Optional[float] = None
    # 가격의 실제 관측 시각(분봉 시각·확정 종가 기준 시각). 배치 생성 시각과 다르다.
    quoted_at: Optional[str] = None
    quote_source: Optional[str] = None  # minute | daily_close | supplement_close | live_quote
    volume: int
    market_cap_krw: Optional[int] = None
    display: Optional[LiveQuoteDisplay] = Field(alias="_display", default=None)

    model_config = {"populate_by_name": True}


class MarketIndexDisplay(BaseModel):
    label: str
    value_display: str
    change_display: str
    direction: Literal["up", "down", "flat"]


class StrategyContext(BaseModel):
    id: str
    label: str
    category: str
    timeframe: str
    description: Optional[str] = None


SignalStatus = Literal["VALID", "TARGET_REACHED", "STOPPED_OUT", "STALE"]


class Signal(BaseModel):
    ticker: str
    name: str
    name_en: Optional[str] = None
    strategy: StrategyContext
    trade_plan: TradePlan
    ranking: Ranking
    live_quote: LiveQuote
    fundamentals: Fundamentals
    flow: Flow
    external_links: dict[str, str] = {}
    signal_date: Optional[str] = None  # 마지막 bar timestamp (ISO 8601)
    signal_status: SignalStatus = "VALID"  # API 응답 시점 동적 계산
    # PR-B (P0-2): 상품 유형 + 랭킹 풀 — UI/API 소비자 grouping/필터 명시 축
    product_type: Optional[str] = None  # ProductType.value: STOCK/ETN/ETF/REIT/SPAC/UNKNOWN
    pool: Optional[str] = None          # Pool.value: STOCK/ETN_ETF/OTHER
    # PR-K (P3-1): 거래 용이성 점수 (0~100, final_score 와 독립)
    tradability_score: Optional[float] = None
    # PR-L (P4): Phase 1 신규 필드 Signal 노출
    confirmation_level: Optional[str] = None  # STRONG/MEDIUM/WEAK (PR-H)
    active_regime: Optional[str] = None        # BULL/NEUTRAL/BEAR (PR-J)
    per_ticker_regime: Optional[str] = None    # UPTREND_STRONG/RANGE/... (종목별 1D Donchian 국면)
    atr_bucket: Optional[str] = None           # LOW/MID/HIGH (종목별 ATR 변동성 구간)
    # Task 2 (Plan 2026-05-08): 자산군 분류 (STOCK/EQUITY_ETF/BOND_ETF/OTHER)
    asset_class: Optional[str] = None  # AssetClass.value
    # Task 5c (Plan 2026-05-08): 1h 셋업 품질 점수 + 메타 노출
    setup_score: Optional[int] = None  # 0~100, 1h 셋업 품질 점수
    setup_reasons: Optional[list[str]] = None  # ['1h_aligned_up', '1h_squeeze', ...]
    breakout_line: float | None = None  # R3 종가 이탈 청산 기준
    # 전략 고유 진입 시그널 컴포넌트 — UI ✓/⚠ 리스트 노출용.
    # 4축 기회 점수와 별개로 전략마다 다른 키 셋을 가진다 (RSI/BB/double_bottom 등).
    signal_components: Optional[list[dict]] = None


class SignalsPayload(BaseModel):
    schema_version: str = "1.1"  # PR-L: Phase 1 신규 필드 반영
    generated_at: str
    generated_at_display: str
    target_date: str = ""  # 스캔 기준 영업일 (YYYY-MM-DD)
    target_date_display: str = ""  # 예: "2026-05-04 (장중)"
    asof: str = ""  # 신호 생성 시각 (ISO 8601)
    market_indices: dict[str, MarketIndexDisplay]
    market_regime: Optional[dict] = None
    filters: dict
    signals: list[Signal]
    stats: dict
