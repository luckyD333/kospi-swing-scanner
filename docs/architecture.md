# sigbora 아키텍처

처음부터 구현한다고 가정한 계층 구조와 현재 코드의 대응, 확장 지점을 정리한다.
**깨지는 변경은 없다.** 기존 API 경로·응답·데이터 파일 형식은 그대로 유지한다.

## 데이터 흐름

```text
[수집 collector] 유니버스 선정, 분봉·일봉·주봉 증분 수집 (현재 네이버, 추후 toss)
      │  DailyDataSource 인터페이스, core.collector registry (DATA_SOURCE 환경변수)
      ▼
[저장 store] .cache parquet(OHLCV), data/*.json(신호·판정·스냅샷), judge_history
      │  core.store.JsonFileStore 원자 쓰기, 파일 형식이 모듈 간 계약
      ▼
[판정 engine] 조건식 50·조건식 조합·점수·단계, LLM 판정 검증, 재판정 필요 여부
      │  core.judge(순수), core.llm_judgment, core.llm_delta, 진입점 core.engine
      ├──────────────► [web API] 공개 GET, 공개 가공(가격 문장·원장 가격·보유·투표 수 제거)
      │                     └─► signal-web (홈·후보·스크리너·AI 추천·시황·성과·상세)
      └──────────────► [외부 API] 인증 GET으로 종목 제공, 인증 POST로 추가 정보 수신
                            └─► 외부 서비스(뮤즈·피클 등) LLM 분석·판정
                                뉴스·시황·AI 추천·LLM 판정·매매 계획·가격·추천 점수
```

## 계층

### 1. 수집 (collector)
- 유니버스: 거래량 500 ∩ 시가총액 500, 우선주·ETF·스팩·1,000원 미만 제외 (`core/judge_data/universe.py`, `core/universe.py`).
- 시세: 분봉(1m)·일봉(1D) 수집, 주봉(1W)은 일봉 리샘플 (`core/cache/resampler.py`). 주기별 증분은 디스크 캐시 gap fetch (`core/data_fetch.py` OhlcvCache).
- 소스 추상화: `DailyDataSource`(`core/data_sources/base.py`)가 인터페이스, `core.collector.create_source()`가 선택 지점. 환경변수 `DATA_SOURCE` 기본 `naver`.
- **확장 지점**: toss open api는 `DailyDataSource` 구현 후 `core.collector.register_source("toss", ...)` 등록과 `DATA_SOURCE=toss`로 교체한다. 현재 `toss` 선택 시 명시적 `NotImplementedError`.
- 판정 입력 수집(`core/judge_data/`)은 두 번째 수집 경로다. 소스 교체 시 함께 옮겨야 한다.

### 2. 저장 (store)
- OHLCV: `.cache/{1D,1m}/*.parquet`. 판정: `data/judge_screen.json`, 마감본 `data/judge_history/YYYY-MM-DD.json`.
- 신호·스냅샷: `data/signals.json`, `data/market_snapshot.json`. 외부 수신: muse-results, muse-market, llm-judgments, plan-judgments 저장 파일.
- `core.store.JsonFileStore`가 원자 쓰기(임시 파일+replace)와 읽기 기본값을 제공한다. 경로는 `SIGBORA_DATA_DIR`·`SIGBORA_CACHE_DIR`로 바꿀 수 있다.
- **확장 지점**: DB로 옮길 때는 JsonFileStore와 파일 로더를 같은 인터페이스의 DB 구현으로 교체한다. 파일 형식이 계약이므로 생산자·소비자를 함께 바꾼다.

### 3. 판정 (engine)
- 조건식 엔진 `core/judge/`: 네트워크·파일을 모르는 순수 계산. 조건 50, 조합, 점수, 단계, 규칙 판정.
- LLM 판정 검증 `core/llm_judgment.py`: 호가 보정, 하드 캡, 손익비, win_prob 검증. 입력에 가공 수치 금지 원칙 유지.
- 재판정 판단 `core/llm_delta.py`: input_hash와 변경 사유로 증분 갱신 대상을 정한다.
- 진입점 `core/engine/__init__.py`가 공개 함수를 재수출한다.
- **확장 지점**: 새 조건식은 `core/judge/definitions.py`에, 새 전략은 `strategies/` registry에 추가한다.

### 4. 외부 제공/수신 API (external)
인증: `X-Muse-Token` 헤더. 라우터 모음 `signal-api/app/api/external.py`.

| 방향 | 엔드포인트 | 내용 |
|---|---|---|
| 제공 | GET /api/llm-judgments/targets | 판정 대상 종목 목록(full/delta, 증분 사유·입력 해시) |
| 제공 | GET /api/llm-state/{ticker} | 종목 원시 상태 패키지 |
| 제공 | GET /api/plan-candidates | 마감본 계획 후보와 input_hash |
| 수신 | POST /api/llm-judgments, /batch | LLM 필터·가격 판정(매매 계획·가격·신뢰도) 종목별 저장 |
| 수신 | POST /api/muse-results | AI 추천 최종 10종목 |
| 수신 | POST /api/muse-market | 시황·뉴스 |
| 수신 | POST /api/plan-judgments | 계획 shadow 판정 |

- **확장 지점**: 새 외부 서비스는 같은 토큰 인증으로 위 API를 쓴다. 새 추가 정보 종류는 수신 엔드포인트와 저장 모델을 추가하고 `layers.ENDPOINT_LAYERS`에 등록한다.
- 공개 금지 정보(보유·평단·잔고·투표 수)는 수신 단계에서 거부한다.

### 5. web API
토큰 없는 공개 GET. 라우터 모음 `signal-api/app/api/web.py`. 공개 가공 규칙(`public_prices.py`)으로 투표 수, 원장의 가격, 금지 문장을 제거한 응답만 나간다. 신호, AI 추천, 스크리너의 진입·손절·1차 목표 가격은 화면이 쓰므로 그대로 준다.

| 엔드포인트 | 화면 |
|---|---|
| GET /api/signals, /api/signals/{ticker} | 홈·후보·상세 |
| GET /api/judge-screen | 스크리너(조건 조회·필터링) |
| GET /api/muse-results | AI 추천 |
| GET /api/muse-market, /api/market | 시황 |
| GET /api/performance, /api/plan-performance | 성과 |
| GET /api/llm-judgments/summary, /{ticker} | 신뢰도·AI 매매 계획 표시 |
| GET /api/plan-judgments | 계획 판정 표시 |
| GET /api/health | 상태 확인 |

엔드포인트별 계층 표는 `signal-api/app/api/layers.py`가 고정하고 테스트가 실제 라우트와의 일치를 강제한다.

## 운영 주기
- 장중: 판정 스크리너 30분 재생성, 현재가 2분 갱신, LLM 판정 10분 증분(외부 스크립트).
- 마감 16:10: 마감본 저장, 전략·계획 원장 정산.
- 배포: `docs/deploy.md`. signal-api와 signal-web은 systemd 서비스.

## 남은 부채 (후속)
- 수집이 두 벌(전략용·판정용)이라 소스 교체 시 양쪽을 옮겨야 한다.
- `signal-api`가 `sys.path`로 core를 import한다. 패키지 경계 정리는 후속.
- 전략 추가 시 정책 맵 여러 곳을 함께 고쳐야 한다.
