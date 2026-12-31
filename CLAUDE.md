# KOSPI Swing Scanner

KOSPI/KOSDAQ 일봉 기반 1~7일 보유 단기 스윙 매수 후보 자동 스크리닝 시스템 (Strategy D v2: RSI + 볼린저 밴드 + 쌍바닥 + 장악형 양봉).

## Tech Stack
- **Runtime**: Python 3.10+
- **Core**: pandas, numpy, scipy
- **Data sources**: 네이버 금융 — `stock.naver.com` 주식 목록 JSON(KOSPI/KOSDAQ 종목·시총·거래량·PER/ROE/외인비율) + `etfItemList`(ETF) + `siseJson` API + `m.stock` 지수·`marketIndex/productDetail`(USD/KRW, WTI, 국고채3Y) + VIX(yfinance). 1D/1m raw, 1h/4h는 1m 리샘플링.
- **Test**: pytest (루트 3,364건 통과, 8건 건너뜀. signal-api 824건 통과), signal-web Vitest 373건 통과

## Project Structure
- `cli.py` — CLI 진입점 (스캔 + Phase 2 가중치 인터뷰 모드 `--interview`)
- `core/` — DataClient, OhlcvCache, universe, indicators, runner, dates
- `core/store/` — SQLite 문서, 외부 서비스 등록과 추가 정보, 종목별 최종 값·뉴스·종목 목록
- `core/decision/` — 의사결정 엔진 (운영 신호 경로 순):
  - 기반: product_type(상품분류)·donchian(채널)·aggregator·ensemble(regime-aware)
  - 시장 국면: market_regime(HMM)·market_axes·market_breadth·per_ticker_regime·atr_volatility·fear_greed(Job A 수집)·market_phase(KOSPI 장세 화면 표시용, 가중치 미반영)
  - 전략 공통: entry_gate(전략별 진입 게이트)·setup_quality(셋업 점수)·multi_timeframe·confirmation_strength(S1 한정)
  - runner 후처리: tradability_filter(거래가능 hard filter)·max_filter(급등 가드 EXCLUDE/PENALTY)
  - 출력/랭킹: regret_scorer·order_type_classifier(주문타입)·signal_status·factors/(momentum_3m·liquidity·signal_freshness)
  - 오프라인: factor_performance(weights.yml 산출, scripts/compute_weights)
  - 미배선(dormant): squeeze
- `strategies/` — 전략 plug-in (Strategy Protocol). 전략 1·6·7 × 다중 TF + fallback 변형(r1/r2) + 핵심 조합 4종(R1·R5·R3·R4)
- `output/` — 포맷터 (table/json/csv/markdown/**signals_ui**) + signals_builder + snapshot_builder + holding_recommender
- `backtest_engine/` — Strategy D v2 백테스트 엔진 (core/detectors/strategy/engine/screener)
- `signal-api/` — FastAPI 서비스 (신호 조회, `/api/stocks` 종목 조회·수정과 뉴스, `/api/bars` 봉 조회). 신호와 시장 스냅샷 문서를 `data/sigbora.sqlite3` 에서 읽어 조인(`services/join.py`)
- `signal-web/` — Next.js 카탈로그/디테일 UI (`TopNav`, `DetailClient`, RR/점수/ATR/RSI 표시)
- `scripts/` — collect.py (수집 + ETF + 매크로), backtest_run.py, wf_validate_*.py (WF 검증, wf_validate_s6.py 포함), wf_common.py (WF 공용 로더·S6/S7 팩토리), wf_strategy_compare.py (전략 1·6·7 OOS 비교), aggregate_holding_recommendations.py (상황별 holding 집계). 뒤 두 스크립트는 `--lookback-buffer-days` 로 과거 데이터 버퍼를 조절한다 — 기본 150 은 S6 기준이고 S7 은 320 이상 필요(부족하면 그 전략이 집계에서 조용히 빠짐)
- `tests/` — 통합 테스트 (네이버 mock, CLI E2E, decision/market_axes/breadth/regret)
- `docs/` — 전략 스펙, 데이터 소스, 배포(`deploy.md`), cron 가이드

## Commands
```bash
# 의존성 설치
pip install -r requirements.txt

# 단위 테스트 (전체)
.venv/bin/python -m pytest backtest_engine/tests/ tests/ -q

# 백테스트 데모
python -m backtest_engine.demo

# Job H: 마감 판정 (신호 생성 전)
python scripts/build_judge.py --data-dir data --cache-root .cache

# Job A: 시장 데이터 수집 (장 마감 후 1회) — KOSPI/KOSDAQ 500∩500 + ETF + 매크로
python scripts/collect.py --market ALL --cache-root .cache --timeframes 1D 1W 1h

# Job B: 전략 실행 + UI 직접 소비 포맷 (signals.json 생성, SSOT)
python cli.py --market ALL --strategy all --cache-root .cache --output-dir data --format signals_ui

# Job P: 마감 신호 성공 직후 하루 한 번 8계좌 정산 (/api/performance → /performance)
python scripts/paper_trade.py --data-dir data --cache-root .cache

# Job L: 스크리너 계획 가상 원장 정산 (/api/plan-performance → /performance). 입력은 마감 배치가
# build_judge.py --save-history 로 남긴 data/judge_history/YYYY-MM-DD.json. 규칙: docs/plan-ledger.md
python scripts/plan_ledger.py --data-dir data --cache-root .cache

# 단일 전략 + 결과 파일 저장
python cli.py --strategy strategy_one_d_v2 --market KOSPI \
  --output-dir scan_results --format json --cache-root .cache

# Phase 2: 가중치 인터뷰 → weights.yml 생성 (최초 1회)
python cli.py --interview
```

## Available Strategies
- `strategy_one_d_v2` (+ `_w_v2`/`_1h_v2`) — Mean Reversion (RSI+BB+쌍바닥+장악형 양봉)
- `strategy_one_*_r1` / `_r2` — 동일 전략 fallback 변형(engulf_strict 완화, db_freshness=4). 0건 시 자동 시도
- `strategy_six_channel_grid` — 추세선·채널 격자. 고점 2개 하락 추세선(레벨 0) 상향 돌파 후 격자선/상승 지지선을 위에서 리테스트하면 매수. 일봉 + 주봉(`strategy_six_channel_grid_w`, 같은 봉 수 규칙). 주봉 80봉 확보를 위해 일봉 수집·스캔 깊이 2년(`_DAILY_HISTORY_FLOOR_DAYS=760`, runner/cli `lookback_days=600`). HMM 국면 창은 `REGIME_LOOKBACK_DAYS=180` 으로 고정. 목표가는 선 값(`apply_dynamic_trade_plan` 미호출)
- `strategy_seven_cfi` — CFI 하이킨아시 추세 전환. 하이킨아시 종가가 직전 5봉 하이킨아시 채널 상단을 넘어 추세 방향이 하락에서 상승으로 바뀐 봉에서 매수. 매물대 POC 상단 또는 직전 파동 피보나치 61.8% 밴드 중 하나를 충족해야 통과. 일봉 전용, 매물대 룩백 200봉 때문에 215봉 필요. 손절가는 추적 손절선 tsl 을 `trade_plan_support_floor` 로 넘겨 하한 보장 (원본: TradingView Pine Script "CLUVIC Favorite Indicator" 의 CFI기법)
- `strategy_core_r1` / `_r5` / `_r3` / `_r4` — 핵심 조합 4종 (R1 저점권 급락 반전, R5 신저가 반등, R3 삼각수렴 돌파+수급, R4 3음봉 후 첫 양봉+수급). 조건을 다시 계산하지 않고 `data/judge_screen.json`(`scripts/build_judge.py` 산출)의 `matched` 를 신호로 바꾼다. `exclusions` 가 있는 종목은 제외. 손절 -4% / 목표 +8% 고정(`trade_plan_method: fixed_pct`). KOSPI 스캔에도 KOSDAQ 종목이 나온다. 파일이 없거나 손상이면 경고 후 0건. 경로는 환경변수 `JUDGE_SCREEN_PATH` 로 변경

주식 수집·스캔 유니버스는 판정 유니버스(두 시장 합산 거래량 500 ∩ 시총 500, ETF 제외) 전체이며 개수로 다시 자르지 않는다. 운영 명령은 `--market ALL` 이고 판정 → 수집 → 스캔 순으로 실행한다. `ALL` 은 직전 거래일 판정 목록까지 허용하되(핵심 조합 신호는 당일 판정만) 쓸 수 있는 `judge_screen.json` 이 없으면 실패로 끝난다. `--market KOSPI/KOSDAQ` 은 당일 판정 파일이 없으면 경고 후 거래량 상위 종목(수집 200개, 스캔 100개, `--max-universe` 로 변경)으로 폴백한다. 시장 지표는 수집한 주식 유니버스 전체로 계산한다.

ETF 는 판정 목록과 별도로 더한다: `collect.py` 가 커버드콜·ETN 을 뺀 거래대금 상위 100개에서 저변동(0.5% 미만)을 제외해 `.cache/manifest.json` 의 `etf_tickers` 에 남기고, runner 는 기준일(`target_date`)이 같을 때만 그 목록을 그대로 스캔한다. ETF 이름은 `.cache/universe/{시장}_{날짜}.json` 의 `name_lookup` 에서 찾는다. 수집 때 ETF 목록 조회가 실패하면 `etf_list_failed` 를 남기고 스캔은 재조회·재경고 없이 주식만 쓴다. 전략 손절·목표가 후보 전체 분포를 쓰므로 주식과 ETF 는 따로 스캔한다(`core/runner.py::_scan_by_pool`). 화면 노출은 최대 20개·같은 지수 1개, 시장 지표·판정·가상 계좌는 주식만 쓴다.

## Verification
변경 후: `.venv/bin/python -m pytest backtest_engine/tests/ tests/ -q` 통과 필수. 1313개 이상 통과해야 함.
`tests/test_signal_status_core.py` 3건은 날짜 의존으로 2026-09-19 이전부터 실패 중 — 별도 이슈.
정적 분석: `.venv/bin/ruff check . --exclude .venv` 통과 유지.

## Conventions
- 한국어 응답·주석 (technical term은 영어 유지)
- 외부 네트워크 의존 코드는 mock 테스트 작성 (실제 네이버 호출 금지)
- `etfItemList` API는 ETN(코드 7xxxxx)을 ETF와 혼합 반환 — `get_tickers("ETF")`는 코드 prefix로 제외, `get_etf_list()`(PR-B 분류기용)는 ETN 포함 유지. `build_universe`에서 ProductType.ETN 추가 필터
- 타입 힌트는 `dict[str, ...]` 등 Python 3.10+ 내장 타입 사용 (`typing.Dict` 금지)
- 신규 전략 추가 시 기존 전략 코드 무수정: `strategies/strategy_<n>_xxx.py` 작성(무인자 생성 가능 클래스면 `_autodiscover` 가 REGISTRY 등록) 후 **정책 맵 등록 필수**: `core/decision/entry_gate.py`(`ENTRY_GATE_POLICY` + `_normalize_family`), `core/trade_plan_calc.py`(`STRATEGY_PARAMS` + `_BASE_STRATEGY_RE` 정규식 — 누락 시 `apply_dynamic_trade_plan` 이 조용히 legacy_fallback), `core/runner.py`(`_INVERSE_EXCLUDED_FAMILIES`, 추세 계열이면), `weights.yml` 3표, `output/signals_builder.py`(`_base_strategy`·`strategy_score_weights`·`_STRATEGY_LABELS`), `output/signal_components.py`, `core/paper_trading.py`, `output/holding_recommender.py`. 누락 시 대부분 예외 없이 조용히 실패한다(`tests/test_strategy_six_registration.py` 패턴으로 동기 테스트 작성)

## Documentation Index
전문 작업 시 관련 문서를 먼저 읽으세요:
- [Strategy D v2 spec](./docs/strategy_d_v2_spec.md) — 전략 진입/청산 규칙, 지표 파라미터
- [Korean stock data sources](./docs/korean_stock_data_sources_guide.md) — 네이버 금융 API 가이드
- [Backtest engine](./backtest_engine/README.md) — 엔진 모듈 사용법
- [Cron 자동화](./docs/cron_examples.md) — 수집/전략 schedule job 운영 예시
- [VM 배포 가이드](./docs/deploy.md) — DigitalOcean Droplet + signal-api/web + nginx + 로컬 dev 모드
- [외부 서비스 API](./docs/external-service-api.md) — 토큰 발급, 종목 조회와 최종 값 수정, 뉴스 전송, 봉 조회
- [LLM shadow 판정 API](./docs/plan-judgments-api.md) — Muse 가 마감 계획을 승인·축소·거부로 판정해 전송 (주문 미반영, 원장과 신호일+종목+input_hash 로 조인)
- [LLM 필터·가격 판정 API](./docs/llm-judgments-api.md) — 원시 상태 조회, 판정 수신·검증·저장, 종목 상세 공개 (주문·모의 계좌 미반영)
- [Detailed README](./README.md) — CLI 옵션, 환경변수, 트러블슈팅
- [Trading system audit](./docs/audit/trading_system_audit.md) — 거래 시스템 감사 (CONDITIONAL PASS, High/Medium 이슈 + F1~F6 민감도)

*비핵심 문서는 필요 시에만 읽으세요.*

## Data Flow (SSOT)
신호 조회에 쓰는 문서는 **`data/sigbora.sqlite3`** 의 신호(전략 결과)·시장 스냅샷(시장 raw) 문서 2종이고, 같은 내용을 `data/signals.json`·`data/market_snapshot.json` 호환 파일에도 함께 쓴다(다음 배치의 입력과 되돌리기용).
signal-api 가 응답 시점에 `services/join.py`로 두 문서를 조인 — fundamentals/flow/external_links 는 latest snapshot 으로 override (live_quote/trade_plan 은 cli.py 동시점 freeze 유지).
signal-api 와 `core/llm_state.py` 는 신호·시장 스냅샷·판정 세 문서를 `Store(api=True)` 로 DB 에서만 읽는다. 호환 JSON 이 남아 있어도 읽지 않으므로 DB 가 없거나 비면 그 JSON 이 없을 때와 같은 응답을 준다. 자세한 규칙 → `docs/architecture.md` 의 "저장 (store)".
수집 배치가 `ticker_list`를 갱신한다. 종목 목록은 최신 판정의 주식과 이 표의 ETF를 합친다. LLM 대표 판정, 최신 AI 추천, 외부 서비스의 수정은 같은 DB의 `ticker_values`에 종목별 최종 값으로 반영한다. 종목 뉴스는 `ticker_news`에 저장한다.
weights.yml(가중치)는 `--interview` 실행 또는 git 배포로 생성. `strategy_weights_by_regime` (3-label BULL/NEUTRAL/BEAR 매트릭스)로 regime-aware ensemble을 적용한다. 구형 `fng_modifier`는 설정 호환용이며 runtime에는 적용하지 않는다. `.cache/regime_analysis.json`(시장 국면)은 `collect.py` 실행 시 HMM 분석으로 자동 생성.
`data/holding_recommendations.json`(상황별 최적 holding 추천)은 `scripts/aggregate_holding_recommendations.py` 로 WF 백테스트 결과를 marginal table 로 집계해 생성. signals_builder 가 응답 시점에 DecisionMeta.recommended_holding_bars/holding_confidence/holding_status 채움.

## Safety Note
이 파일은 완전하지 않아요. 복잡한 작업 전 관련 디렉토리를 검색해서 최신 컨텍스트를 확인하세요. 데이터 소스 변경(네이버 API 응답 포맷)은 코드보다 테스트 mock에 먼저 영향을 주므로 회귀 시 mock fixture부터 점검할 것.
`scan_results/manifest.json` 은 `--output-dir` 지정 시 자동 생성되는 latest 결과 인덱스.
`.cache/manifest.json` 은 `scripts/collect.py` 실행 후 생성되는 수집 현황 인덱스 (UI 로드용).
