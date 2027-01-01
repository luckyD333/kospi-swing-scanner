# KOSPI Swing Scanner

KOSPI·KOSDAQ 주식과 ETF를 수집하고 전략 신호와 판정 결과를 제공한다. FastAPI가 저장된 결과를 조회하고 Next.js가 스크리너, 종목 상세, 가상 계좌 성과를 표시한다. 외부 서비스는 종목별 신뢰도와 매매 계획을 수정하고 뉴스를 전송할 수 있다.

## 빠른 시작

저장소 루트에서 실행한다. 배치만 실행할 때는 첫 번째 requirements 파일만 설치하면 된다.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt -r signal-api/requirements.txt
(cd signal-web && npm ci)
```

### 로컬 데이터 생성

아래 명령은 외부 시세를 요청하고 로컬 `data/`와 `.cache/`를 갱신한다. 테스트만 할 때는 [검증 명령](CLAUDE.md#verification)으로 건너뛴다.

```bash
python scripts/build_judge.py --data-dir data --cache-root .cache
python scripts/collect.py --market ALL --cache-root .cache
python cli.py --market ALL --strategy all --cache-root .cache --output-dir data --format signals_ui
```

[로컬 실행 안내](docs/deploy.md#10-로컬-개발-모드)에 따라 API와 웹을 각각 시작한다. `GET /api/health`는 서버가 실행 중인지 확인한다. 실제 신호와 갱신 상태는 `GET /api/signals`의 `generated_at`, `scan_freshness_warning`으로 확인한다.

### 저장과 조회

| 데이터 | 저장 위치와 사용처 |
|---|---|
| 주식·ETF 봉 | `.cache/`의 Parquet 파일을 전략과 봉 조회에 사용한다. |
| 판정·시장 스냅샷·신호 | 기본 모드에서 API는 `data/sigbora.sqlite3`의 문서를 읽는다. 배치는 호환용 JSON도 기록한다. |
| 종목 목록·최종 값·뉴스 | SQLite의 `ticker_list`, `ticker_values`, `ticker_news`에 저장한다. 주식 목록은 최신 판정에서 가져오고 ETF를 더한다. |
| 가상 계좌·계획 원장 | 마감 배치가 정산한다. 외부 서비스의 가격 수정은 기존 체결과 정산에 쓰지 않는다. |

`/api/signals`가 `503 signals_not_generated`를 반환하면 배치와 API의 DB 경로 및 신호 생성 로그를 확인한다. `signals.json`만 복사해도 DB의 신호 문서가 복구되지는 않는다. [저장 모드와 경로](docs/architecture.md)를 참고한다.

## 배치 운영

[마감 배치](deploy/close.sh)는 평일 16:10 KST에 판정 이력을 보존하고 시장 수집과 스캔을 실행한다. 당일 판정을 검증한 뒤 가상 계좌와 계획 원장을 순서대로 정산한다. 위 로컬 명령은 정산을 생략한다.

장중에는 [판정과 스캔](deploy/intraday.sh)을 실행하며 `scripts/collect_live.py`가 별도로 현재가와 지수를 갱신한다. [운영 시간표](docs/architecture.md#운영-주기)와 [cron 등록 및 실패 복구](docs/deploy.md)를 참고한다.

## 외부 서비스 연동

1. `GET /api/stocks`와 `GET /api/stocks/{code}`로 종목과 현재 `final.version`을 확인한다. 두 조회는 공개다.
2. 서비스 토큰으로 `PATCH /api/stocks/{code}`에 버전과 바꿀 필드를 보낸다. 409가 오면 응답의 최신 값과 변경 내용을 비교한 뒤 다시 요청한다.
3. `final.prices_valid`가 참일 때만 가격을 사용한다. 뉴스 송수신과 여러 종목의 봉 조회도 [토큰 등록 및 요청 예시](docs/external-service-api.md)에 있다.

## 전략 운영 규칙

### 전략별 진입 패턴 + 청산 logic

| # | 전략 | 진입 패턴 (T 종가 조건) | 청산 logic |
|---|---|---|---|
| S1 | Mean Reversion | RSI<30 + BB 하단 터치 + 쌍바닥 + 장악형 양봉 | ATR 기반 손절, Donchian 폭 목표 |
| S6 | Channel Grid | 하락 추세선 상향 돌파 후 격자선/지지선 리테스트 | 목표가는 상단 격자선 값 |
| S7 | CFI | 하이킨아시 추세 전환 + 매물대 POC 상단 또는 피보나치 61.8% 밴드 | 추적 손절선(tsl)을 손절 하한으로 사용 |

전략별 진입 조건은 [CLAUDE.md](CLAUDE.md#available-strategies), 가상 계좌의 체결과 청산 규칙은 [성과 API](docs/performance-api.md)를 참고한다. 신규 전략은 자동 탐색과 별도로 [정책 맵 등록](CLAUDE.md#conventions)이 필요하다.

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

### 캐시를 활용한 단일 전략 스캔

```bash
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

## 문서

- [아키텍처](docs/architecture.md) · [배포 및 복구](docs/deploy.md) · [실제 cron 설정](deploy/crontab.example)
- [스크리너](docs/judge-screen-api.md) · [모의매매](docs/performance-api.md) · [계획 원장](docs/plan-ledger.md) · [계획 판정](docs/plan-judgments-api.md)
- [외부 서비스](docs/external-service-api.md) · [LLM 판정](docs/llm-judgments-api.md) · [Muse 추천](docs/muse-results-api.md) · [시황과 뉴스](docs/muse-market-api.md)
- [전략 D](docs/strategy_d_v2_spec.md) · [백테스트](backtest_engine/README.md) · [데이터 소스 조사](docs/korean_stock_data_sources_guide.md)

## 면책 조항

본 도구는 정보 제공 및 학습 목적이며, 투자 조언이 아닙니다. 실제 투자 결정과 그 결과는 사용자 본인의 책임입니다.

## 라이선스

개인 사용. 상업적 사용 시 KRX 및 네이버 금융 데이터 사용 약관을 확인하세요.
