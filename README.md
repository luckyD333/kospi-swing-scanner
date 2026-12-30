# KOSPI Swing Scanner

KOSPI/KOSDAQ 스윙 매매 후보 자동 스크리닝 시스템.
전략 실행 → 랭킹 산출 → UI 직접 소비 가능한 signals.json 생성.

## 빠른 시작

### 설치

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### 배치 운영 워크플로우

| Job | 명령어 | 출력 | 주기 |
|-----|--------|------|------|
| A: 시장 데이터 수집 | `python scripts/collect.py ...` | `.cache/{tf}/{ticker}.parquet` + `data/market_snapshot.json` | 매일 장 마감 후 1회 |
| H: 판정 | `python scripts/build_judge.py` | `data/judge_screen.json` | 평일 16:10 |
| B-일봉 | `python cli.py --format signals_ui ...` | `data/signals.json` (SSOT) | Job A 종료 후 1회 |
| P: 모의매매 | `python scripts/paper_trade.py` | `data/paper_trading.json` | 마감 Job B 성공 직후 |
| L: 계획 원장 | `python scripts/plan_ledger.py` | `data/plan_ledger.json` | 마감 Job P 성공 직후 |
| B-장중 (1h) | `collect.py + cli.py 페어링` | `data/signals.json` | 장 중 30분마다 (09:01, 09:31 …) |
| C: 실시간 현재가 | `python scripts/collect_live.py` | `data/market_snapshot.json` 부분 갱신 | 장 중 2분마다 (09:00~15:59) |

> **TF별 재계산 필요 주기**: 1D/1W 전략은 장 마감 후 1회로 충분. 1h 전략은 새 캔들이 확정되는 시점마다 재실행이 필요해요.
> 1h 파일은 디스크에 캐시되지 않고 매 실행마다 `.cache/1m/` parquet에서 리샘플링해 즉석 생성돼요.

#### Job H: 마감 판정 및 공통 유니버스 확정

```bash
python scripts/build_judge.py --data-dir data --cache-root .cache
```

#### Job A: 시장 데이터 수집

```bash
python scripts/collect.py --market ALL --cache-root .cache
```

출력: `data/market_snapshot.json` — 500∩500 종목 + ETF 시장 데이터 (OHLCV + 펀더멘털 + 매크로)

#### Job B: 전략 실행 + 시그널 생성

```bash
python cli.py --market ALL --strategy all --cache-root .cache --format signals_ui --output-dir data
```

출력: `data/signals.json` — UI 직접 소비 포맷 (Pydantic 검증 통과)

마감 신호 생성 후 하루 한 번 `python scripts/paper_trade.py --data-dir data --cache-root .cache`를 실행합니다. 8계좌의 상태는 `data/paper_trading.json`에 누적하며 `/performance`가 `/api/performance`로 조회합니다.

이어서 `python scripts/plan_ledger.py`가 스크리너 매매 계획의 가상 성과를 정산합니다. 마감 판정 보존과 원장 규칙은 [plan-ledger.md](docs/plan-ledger.md)를 참고하세요. Muse가 계획을 승인·축소·거부로 판정해 보내는 shadow 기록(주문 미반영)은 [plan-judgments-api.md](docs/plan-judgments-api.md)에 있습니다.

#### Job C: 실시간 현재가 갱신

```bash
python scripts/collect_live.py
```

`data/market_snapshot.json`의 `market_indices`(KOSPI/KOSDAQ/VIX/환율/WTI)와 시그널 종목 `current_price`만 경량 갱신해요.
Job A/B의 전체 OHLCV 수집 없이 수초 안에 완료되며, 2분 cron으로 장중 실시간성을 유지해요.
signal-api는 응답 시 이 값을 `live_quote`에 자동 반영해요.

### cron 예시

평일 16:10 KST에 같은 lock 안에서 build_judge → collect → cli → paper_trade → plan_ledger 순으로 실행합니다. [운영 cron](deploy/crontab.example)과 [배포 및 당일 복구 절차](docs/deploy.md)를 참고하세요.

---

## 전략 운영 규칙

### 전략별 진입 패턴 + 청산 logic

| # | 전략 | 진입 패턴 (T 종가 조건) | 청산 logic |
|---|---|---|---|
| S1 | Mean Reversion | RSI<30 + BB 하단 터치 + 쌍바닥 + 장악형 양봉 | ATR 기반 손절, Donchian 폭 목표 |
| S6 | Channel Grid | 하락 추세선 상향 돌파 후 격자선/지지선 리테스트 | 목표가는 상단 격자선 값 |
| S7 | CFI | 하이킨아시 추세 전환 + 매물대 POC 상단 또는 피보나치 61.8% 밴드 | 추적 손절선(tsl)을 손절 하한으로 사용 |

### 매수 (BUY) 방법

1. **시점**: 전날 장 마감 후 신호 생성 → 다음 거래일 **T+1 시초가(open) 매수**
2. **가격**: `trade_plan.entry` (EOD 종가 기준 신호 가격). 시장가 의도일 때는 `max_chase`(신호가 +3%, tick 내림) **상한 지정가** — T+1 시가가 max_chase 초과 갭상승이면 진입 보류 (WF 검증: 갭 추격 trade 는 순손실 집단, `docs/audit/trading_system_audit.md` F6)
3. **차단**: Detail 페이지에 **"진입 비추천 (강한 하락 추세)"** 표시되면 매수 X (per_ticker_regime = DOWNTREND_STRONG)
4. **국면 가중치**: `weights.yml` 의 `strategy_weights_by_regime` 매트릭스로 BULL/NEUTRAL/BEAR 자동 조정

### 매도 (SELL) 방법

청산 trigger 우선순위 (같은 봉 다중 조건 시 위 trigger 우선):

| 우선순위 | Trigger | 조건 | 청산가 |
|---|---|---|---|
| 1 | GAP_DOWN | T+N 시가 ≤ stop_loss | 시가 (슬리피지 반영) |
| 2 | STOP | T+N 저가 ≤ stop_loss | stop_loss |
| 3 | TARGET | T+N 고가 ≥ target_2 | target_2 |
| 4 | TIME | 추천 보유 기간 도달 | 종가 |

- 같은 봉 stop+target 동시 hit → **STOP 우선** (보수)
- 추천 보유 기간: `signals.json` 의 `ranking.decision.recommended_holding_bars` (1~7일, 신뢰도 동반)
- 거래비용: 왕복 0.30% 차감 (paper trading 실측 기반)

---

## 출력 포맷

### market_snapshot.json (Job A)

종목별 raw 시장 데이터. signals_builder가 Job B에서 읽음.

```json
{
  "schema_version": "1.0",
  "generated_at": "2026-05-03T18:00:00+09:00",
  "market_indices": {"kospi": {"value": 2641.32, "change_pct": 0.84}},
  "fear_greed": {"score": 42.0, "label": "Fear", "status": "informational"},
  "v_kospi": {"value": 35.2, "change_pct": 2.1, "asof": "2026-05-02", "percentile_90d": 88.9, "status": "informational"},
  "tickers": {
    "001390": {
      "ticker": "001390", "name": "KG케미칼",
      "current_price": 7120, "change_pct": 0.71,
      "fundamentals": {"per": 11.2, "high_52w": 9120, "low_52w": 5050},
      "flow": {"foreign_ratio_pct": 18.5}
    }
  }
}
```

### signals.json (Job B)

UI 직접 소비. `_display` 서브객체로 포매팅 완료.

```json
{
  "signals": [{
    "ticker": "001390",
    "trade_plan": {"entry": 7070, "stop": 6820, "rr_ratio": 2.04, "rr_band": "SWEET"},
    "live_quote": {
      "current_price": 7120,
      "_display": {"current_price": "₩7,120", "change": "+0.71%", "direction": "up"}
    }
  }]
}
```

---

## 개발

### 테스트

```bash
.venv/bin/python -m pytest backtest_engine/tests/ tests/ -q
```

### 전략 추가

1. `strategies/strategy_eight_xxx.py` 작성
2. `strategies/__init__.py`에 2줄 추가:
   ```python
   from .strategy_eight_xxx import StrategyEightXxx
   REGISTRY["strategy_eight_xxx"] = StrategyEightXxx
   ```

---

## 아키텍처

### 멀티 전략 구조

```
   ┌──────────────────────────────────────────────────────────┐
   │   cli.py  (argparse + 출력 포맷)                          │
   └────────────────────────┬─────────────────────────────────┘
                            │
                            ▼
   ┌──────────────────────────────────────────────────────────┐
   │  ScanRunner            (단일 fetch → N전략 격리 실행)      │
   │   ├─ build_universe    (시총·유동성·관리종목 필터)          │
   │   ├─ OhlcvCache        (ticker 당 1회 fetch, 메모리)       │
   │   └─ Strategy.scan()   ×  N개 전략                        │
   └────────────────────────┬─────────────────────────────────┘
                            │
                            ▼
   ┌──────────────────────────────────────────────────────────┐
   │  strategies/  (Strategy Protocol 구현체들)                 │
   │   ├─ strategy_one_d_v2       Mean Reversion + Confluence  │
   │   │   └─ _r1/_r2 fallback (engulf 완화 → 0건 시 자동)     │
   │   ├─ strategy_six_channel_grid  채널 격자 리테스트        │
   │   └─ strategy_seven_cfi         하이킨아시 추세 전환      │
   │   * S1 1D/1W/1h · S6 1D/1W · S7 1D (자동 등록)             │
   └──────────────────────────────────────────────────────────┘
                            │
                            ▼
   ┌──────────────────────────────────────────────────────────┐
   │  core/decision/  (Phase 2 의사결정 엔진)                   │
   │   ├─ aggregator       다축 가중합 ranking + breakdown     │
   │   ├─ ensemble         교차전략 합의도 점수                 │
   │   ├─ market_regime    HMM BULL/BEAR/SIDEWAYS              │
   │   ├─ market_axes      Trend score + Volatility regime     │
   │   ├─ market_breadth   상승비율 / MA20 상회 / 거래대금 상위 │
   │   └─ regret_scorer    "안 사면 후회" 비대칭 점수           │
   └──────────────────────────────────────────────────────────┘
```

동일 `ScanContext` 에서 모든 전략이 동일 데이터를 본다. `OhlcvCache` 가 같은 (ticker, start, end) 키 재요청을 캐시 처리하여 **fetch 1회**.

### 파일 구조

```
kospi-swing-scanner/
├── README.md
├── requirements.txt
├── CLAUDE.md
│
├── cli.py                            # 스캔 CLI 진입점
├── scripts/
│   ├── collect.py                    # 데이터 수집 전용 (Job A/B-장중)
│   ├── collect_live.py               # 실시간 현재가 경량 갱신 (Job C, 2분 cron)
│   └── backtest_run.py               # 백테스트 일괄 실행
│
├── core/                             # 공통 모듈
│   ├── cache/                        # OhlcvDiskCache (parquet R/W)
│   ├── data_sources/                 # DailyDataSource ABC + 네이버 구현 (ETF + 매크로)
│   ├── data_fetch.py                 # DataClient + OhlcvCache
│   ├── dates.py                      # 영업일 / 다중 TF 시간 유틸
│   ├── universe.py                   # build_universe + UniverseFilter
│   ├── indicators.py                 # RSI/BB/MACD/ATR/MA/모멘텀
│   ├── strategy_base.py              # Strategy Protocol + ScanContext
│   ├── runner.py                     # ScanRunner
│   └── decision/                     # Phase 2 의사결정 엔진
│       ├── aggregator.py / ensemble.py / config.py
│       ├── market_regime.py          # HMM BULL/BEAR/SIDEWAYS
│       ├── market_axes.py            # Trend score + Volatility regime
│       ├── market_breadth.py         # 상승비율 / MA20 상회 / 거래대금 상위
│       ├── regret_scorer.py          # 비대칭 후회 점수
│       └── runner.py / interview.py / factor_performance.py
│
├── strategies/                       # 전략 구현체 (plug-in)
│   ├── __init__.py                   # REGISTRY dict + autodiscover + FALLBACKS
│   ├── strategy_one_d_v2.py          # Mean Reversion (1D/1W/1h + r1/r2)
│   ├── strategy_six_channel_grid.py  # 채널 격자 (1D/1W)
│   └── strategy_seven_cfi.py         # CFI 하이킨아시 (1D)
│
├── output/                           # 출력 포맷터
│   ├── formatters.py                 # table/json/csv/markdown/signals_ui
│   ├── signals_builder.py            # signals.json 빌드 (Pydantic 검증)
│   ├── snapshot_builder.py           # market_snapshot.json 빌드
│   ├── holding_recommender.py        # data/holding_recommendations.json lookup
│   ├── models.py                     # 스키마
│   └── comparison.py                 # 멀티 전략 비교
│
├── signal-api/                       # FastAPI 서비스 (:8000)
│   └── app/
│       ├── api/signals.py            # /api/signals + /api/signals/{ticker}
│       └── services/
│           ├── signal_loader.py      # signals.json 로드
│           ├── market_loader.py      # market_snapshot.json 로드
│           └── join.py               # 응답 시 overlay (fundamentals/flow/RSI/links/live_quote)
│
├── signal-web/                       # Next.js UI (:3000)
│   └── src/
│       ├── app/                      # 라우트 (/, /signals/[ticker])
│       └── components/               # CatalogClient, DetailClient, TopNav, ...
│
├── backtest_engine/                  # 백테스트 엔진
│   ├── core.py / detectors.py / strategy.py / engine.py / screener.py
│   ├── demo.py
│   └── tests/
│
├── tests/                            # 통합 테스트
│   ├── fixtures/
│   ├── test_core_*.py / test_dates.py
│   ├── test_market_axes.py / test_market_breadth.py / test_regret_scorer.py
│   ├── test_signals_builder.py / test_snapshot_builder.py
│   ├── test_decision_aggregator.py
│   ├── test_cli.py / test_collect.py
│   ├── test_ocp.py
│   └── test_integration.py
│
├── weights.yml                       # Phase 2 다축 가중치 (--interview 생성)
│
└── docs/
    ├── strategy_d_v2_spec.md
    ├── korean_stock_data_sources_guide.md
    ├── cron_examples.md
    ├── deploy.md                     # VM 배포 + 로컬 dev 모드
    └── research/
```

### 데이터 소스

| 종류 | 소스 | 비고 |
|------|------|------|
| 종목 리스트 + 시총 + PER/ROE/외인비율 | 네이버 `stock.naver.com` 주식 목록 JSON | KOSPI/KOSDAQ, 시장별 1회 호출 |
| ETF 유니버스 | 네이버 `etfItemList.nhn` JSON | 커버드콜·ETN 제외 거래대금 상위 100 → 일간 수익률 표준편차 0.5% 미만 제외. 스캔은 수집 때 고른 목록을 그대로 사용 |
| 일봉/분봉 OHLCV | 네이버 `siseJson` API (수정주가) | timeframe=day 또는 minute |
| 1h / 4h | 네이버 1m → 리샘플링 | core/runner.py 내부 처리 |
| 시장 지수 | 네이버 `m.stock` `index/{code}/basic` JSON | KOSPI/KOSDAQ |
| 매크로 지수 | 네이버 `m.stock` `marketIndex/productDetail` JSON | USD/KRW, WTI, 국고채3Y (VIX 는 yfinance) |
| V-KOSPI | 증권플러스 `KOREA-O2901P` 일봉 JSON | F&G와 분리된 정보용 지표, 매수 판단 미반영 |

---

## 고급 사용법

### 캐시 기반 오프라인 스캔

```bash
# 캐시로만 스크리닝 (네트워크 요청 없음)
python cli.py --cache-root .cache --strategy strategy_one_d_v2
```

### 멀티 전략 비교

```bash
# 모든 전략 동시 실행 — markdown 테이블
python cli.py --strategy all --format markdown

# JSON 저장
python cli.py --strategy all --format json --output-dir scan_results
```

### Phase 2 — 가중치 인터뷰

```bash
# 가중치 인터뷰 (최초 1회) → weights.yml
python cli.py --interview
```

`weights.yml`은 ranking factor breakdown(`ensemble_score`, `momentum_pct`, `rr_ratio`, `roe`, `per`, `regime_score`)의 가중치를 정의해요. `strategy_weights_by_regime` 매트릭스로 시장 국면에 따라 strategy 가중치를 조정합니다. 구형 `fng_modifier`는 설정 호환을 위해 읽고 저장하지만 ranking에는 적용하지 않으며, F&G는 정보용 지표로만 표시합니다. signals.json 의 `ranking.decision` 필드는 이 weights 로드 성공 시에만 채워져요.

### 필터 조정

```bash
# KOSDAQ
python cli.py --market KOSDAQ

# 소형주 집중 (1천억~5천억)
python cli.py --min-cap 1000 --max-cap 5000

# lookback 기간 조정
python cli.py --lookback-days 60    # 짧은 lookback
```

### 저장된 결과 조회

```bash
# manifest에서 latest 파일 경로 확인
python -c "
import json
from pathlib import Path
manifest = json.loads(Path('scan_results/manifest.json').read_text())
for key, entry in manifest.items():
    print(f'{key}: {entry[\"latest_file\"]} ({entry[\"date\"]})')
"

# 결과 로드
python -c "
import json
from pathlib import Path
manifest = json.loads(Path('scan_results/manifest.json').read_text())
entry = manifest['strategy_one_d_v2__1D']
result = json.loads((Path('scan_results') / entry['latest_file']).read_text())
for c in result['candidates'][:5]:
    print(f'#{c[\"rank\"]} {c[\"ticker\"]} {c[\"name\"]}  score={c[\"score\"]:.3f}')
"
```

---

## 트러블슈팅

### `ModuleNotFoundError: No module named 'core'`

프로젝트 루트에서 실행:
```bash
cd kospi-swing-scanner
PYTHONPATH=. pytest tests/
```

### 네이버 응답 변경

`core/data_sources/naver.py` 의 셀렉터/엔드포인트 업데이트 필요.
회귀 발생 시 `tests/fixtures/` 의 mock fixture 먼저 점검.

### `signals.json` 또는 `manifest.json` 없음

`--output-dir` 옵션 필수:
```bash
python cli.py --strategy all --format signals_ui --output-dir data
```

---

## 문서

- [Strategy D v2 spec](./docs/strategy_d_v2_spec.md) — 전략 진입/청산 규칙
- [Korean stock data sources](./docs/korean_stock_data_sources_guide.md) — 데이터 소스 가이드
- [Backtest engine](./backtest_engine/README.md) — 엔진 모듈 사용법
- [Cron 자동화](./docs/cron_examples.md) — schedule job 운영 예시
- [VM 배포 가이드](./docs/deploy.md) — DigitalOcean Droplet + signal-api/web + nginx + 로컬 dev 모드

## 면책 조항

본 도구는 정보 제공 및 학습 목적이며, 투자 조언이 아닙니다. 실제 투자 결정과 그 결과는 사용자 본인의 책임입니다.

## 라이선스

개인 사용. 상업적 사용 시 KRX 및 네이버 금융 데이터 사용 약관을 확인하세요.
