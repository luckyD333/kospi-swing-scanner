# sigbora 아키텍처

현재 코드의 실제 계층 구조와 확장 지점을 정리한다.
기존 API 경로·응답과 데이터 파일 형식은 호환을 유지하고, 새 기능은
엔드포인트·저장 종류를 추가하는 방식으로 붙였다.

## 데이터 흐름

```text
[수집 collector] 종류별 공급처 선택: DATA_SOURCE_<KIND> → DATA_SOURCE(봉·현재가만) → naver
      │  전략 경로: 유니버스·일봉·1분봉 / 판정 경로: 순위·기본정보·일봉·수급·재무·뉴스·공시
      │  주봉·월봉과 1h/2h/4h는 수집하지 않고 일봉·1분봉 리샘플·집계로 만든다
      ▼
[저장 store] SQLite(data/sigbora.sqlite3) + 호환 JSON, .cache parquet(OHLCV) 등 파일
      │  core.store 이중 기록·원자 쓰기, 기존 API 응답·파일 형식 유지
      ▼
[판정 engine] 조건식 77종·점수·단계, LLM 판정 검증·재판정, 계획 판정 계산
      │  core.engine.judge / llm_judgment / llm_delta / plan_judgments (순수 계산)
      ├──────────────► [web API] 공개 GET, 필터·정렬, 공개 가공
      │                     └─► signal-web (홈·후보·스크리너·AI 추천·시황·성과·상세)
      └──────────────► [외부 API] 등록·인증 조회·수신
                            └─► 외부 서비스(뮤즈·피클 등) LLM 분석·판정
                                뉴스·시황·AI 추천·LLM 판정·매매 계획·가격·추천 점수
```

흐름이 완전히 단방향은 아니다. 수집 배치는 저장된 판정·신호·가상 계좌·계획
원장을 읽어 수집 대상을 정하고(`scripts/collect.py`), 전략 스캔
(`cli.py` → `core/runner.py`)은 실행 중 collector로 시세를 다시 호출할 수 있다.
signal-api 수신 검증은 저장된 판정 화면·마감본을 읽고, 일부 공개 GET은
조회하면서 만료 표시·지난 이력 정리를 저장에 다시 쓴다
(`llm_judgments.observe_expiry`, muse-results·muse-market 지난 이력 정리).

## 계층

### 1. 수집 (collector)
- 유니버스가 두 벌이다. 판정 유니버스는 거래량 상위 500 ∩ 시가총액 상위 500,
  우선주·ETF·스팩·1,000원 미만 제외(`core/judge_data/universe.py`)이고, 전략
  유니버스는 전종목 목록에서 시총 하한 등 별도 필터로 구성한다
  (`core/universe.py`). 판정 입력 조립·변환은 `core/judge_data/`가 맡는다.
- 시세: 전략 경로는 분봉(1m)·일봉(1D)을 수집하고, 판정 경로는 분봉을 받지
  않는다(순위·기본 정보·일봉·지수 일봉·수급·재무·뉴스·공시). 주봉(1W)은
  일봉 리샘플(`core/cache/resampler.py`)과 판정 엔진 내부 집계로 만든다.
  주기별 증분은 디스크 캐시 gap fetch(`core/data_fetch.py` OhlcvCache)다.
- 소스 추상화: 계약은 `core/collector/types.py`(`DailyDataSource`, 종류 13종),
  선택은 `core/collector/registry.py`·`config.py`. 종류는 universe, ranking,
  etf, quote, daily, minute, index_quote, index_daily, macro, flow,
  financials, news, disclosure 이고, 설정 우선순위는 명시적 주입 →
  `DATA_SOURCE_<KIND>` → `DATA_SOURCE` → 기본 `naver`다. `DATA_SOURCE`는
  종목 봉과 현재가(daily, minute, quote)에만 적용하고 나머지 종류는 무시한다.
  판정 입력 수집(`create_judge_collector()`)은 quote와 daily도 `DATA_SOURCE`를
  보지 않는다. 판정은 전략용 일봉과 판정 일봉의 공급처 이름이 같을 때만 전략
  수집이 저장한 일봉 캐시(`.cache/1D`)를 읽고, 다르면 판정 공급처에서 일봉을
  받는다. 캐시 파일에는 공급처 구분이 없으므로 일봉이나 분봉 공급처를 바꿀
  때(되돌릴 때 포함) `.cache`의 봉을 비워야 두 공급처의 봉이 섞이지 않는다.
  백테스트용 일봉(`.cache_wf`)도 같다. 가상 계좌, 계획 원장, AI 판정에 주는
  종목 상태는 공급처를 가리지 않고 `.cache`의 봉을 읽으므로, 공급처를 바꾸면
  네이버 봉으로 만든 계획을 새 공급처의 봉으로 정산한다.
- 네이버 구현은 `core/collector/naver.py` 하나다. 전략 수집
  (`core/data_fetch.py` DataClient), 실시간(`scripts/collect_live.py`),
  지수·매크로(`scripts/collect.py`), WF 일봉
  (`scripts/collect_wf_history.py`), 판정 입력(`create_judge_collector()`가
  종류별 공급처를 묶어 준다)이 모두 collector 진입점을 거친다. 예외는
  운영 배치가 아닌 조사용 `scripts/probe_naver_minute.py`의 직접 호출뿐이다.
- V-KOSPI(증권플러스 `core/collector/stockplus.py`), VIX(yfinance
  `core/collector/yfinance.py`), 다른 사이트 공포탐욕지수
  (`core/collector/peers.py`)는 고정 공급처라 이 설정들의 대상이 아니다.
- **확장 지점**: 새 공급처는 같은 프로세스 안에서
  `register_source(name, factory, kinds=[...])`로 등록한 뒤 `DATA_SOURCE`나
  종류별 환경변수로 지정한다. 플러그인 자동 로딩은 없어 환경변수만으로는 새
  공급처가 생기지 않는다. 미등록 공급처는 명시적 오류다. `toss`도
  아직 구현이 없어 등록하기 전에는 같은 오류가 난다. 토스의 1분봉 시각은 봉이
  끝난 시각이므로, 토스 공급처를 만들 때 시작 시각으로 바꿔야 한다.
  1분봉 거래량은 그날 누적 거래량이어야 한다. 분별 거래량을 주는 공급처는
  누적값으로 바꿔서 돌려준다.
  계약의 선택 메서드를 구현하지 않은 공급처를 그 종류로 지정하면 빈 결과(시총·펀더멘털·ETF
  목록)나 `NotImplementedError`(현재가·지수·매크로·순위·판정 입력)로
  드러나며, 조용히 다른 공급처로 넘어가지 않는다. 기존
  `core.data_sources.*`, `core.judge_data.client` import는 호환 shim이다.

### 2. 저장 (store)
- SQLite 문서 대상: judge_screen·judge_history, signals·signals_archive,
  market_snapshot, muse_results·muse_market, llm_judgments·llm_latest(대표
  색인), plan_judgments, paper_trading·plan_ledger,
  fear_greed_peers·holding_recommendations. 외부 서비스·추가 정보는 문서가
  아니라 전용 테이블 `external_services`·`external_information`에 둔다
  (서비스 토큰 해시와 추가 정보 버전 이력). 종목별 최종 값(`ticker_values`),
  종목과 링크별 뉴스(`ticker_news`), 수집한 종목 목록(`ticker_list`)도
  같은 DB의 전용 표에 저장한다. 이 세 표에는 호환 JSON 파일이 없다. 기본 DB는
  `data/sigbora.sqlite3`이고 `SIGBORA_DB_PATH`로 고정한다. 배치와
  signal-api는 같은 DB를 써야 하며, 데이터 디렉터리가 다르면 이 값을 같은
  절대 경로로 맞춘다(deploy/signal-api.service 참고). 데이터·캐시
  디렉터리 자체는 각 호출부의 옵션·전용 환경변수가 정한다.
- `scripts/collect.py`가 주식과 ETF 목록을 교체한다. 공개 목록은 최신 판정의
  주식(실패 포함)에 `ticker_list`의 ETF를 합친다.
- signal-api가 시작할 때 최종 값이 없는 종목만 대표 판정과 최신 AI 추천을
  시각 순으로 반영해 채운다. 이후 새 대표 판정과 최신 추천은 각각 원본과
  같은 DB 트랜잭션에서 최종 값을 갱신한다. 대표 판정은 점수를 유지하고
  나머지를 바꾼다. 추천은 보낸 통과 여부·신뢰도·점수와 유효한 세 가격을
  반영한다. 외부 서비스는 조회한 버전이 맞을 때만 같은 값을 수정한다.
  LLM 요약·상세와 [AI 추천 조회](muse-results-api.md)는 최종 값을 반영한다. 만료 전 추천의 통과 여부·점수·승률도 함께 바뀐다. 주문과 정산은 원본을 쓴다.
- `core.store.Store`가 문서(kind+key) 단위로 호환 JSON 파일을 원자 교체한
  뒤 SQLite(WAL·트랜잭션)에 쓴다. payload 전체를 `documents`에 보존해 기존
  응답을 재현하고, 종목·이력 색인 테이블(snapshot_items, llm_judgments,
  plan_judgments 등)을 같은 트랜잭션에서 갱신한다. 파일 교체 직후 DB 커밋 전에 중단되면 파일만 더 최신일 수 있다.
  DB 전용 조회와 종목별 최종 값은 이 차이를 자동으로 복구하지 않는다.
  판정·추천을 중복 전송해도 최종 값이 갱신되지 않을 수 있다. 실시간 부분 갱신(collect_live)은
  `Store.save_market` 트랜잭션 안에서 병합한다.
- 읽기 모드는 `SIGBORA_STORE_MODE`(기본 `sqlite`): `file`은 파일만, `dual`은
  파일 기준 읽기+이중 기록, `sqlite`는 DB 기준 읽기+이중 기록이다. 호환
  파일이 DB 기록 이후 외부에서 바뀌었으면 그 파일 값을 읽는다. 읽기는
  파일을 만들거나 바꾸지 않는다.
- 기본 `sqlite` 모드에서 signal-api와 `core.llm_state`는 신호(signals),
  시장 스냅샷(market_snapshot), 판정(judge_screen) 세 문서를 `Store(api=True)`로
  DB에서만 읽는다. 호환 JSON이 남아 있어도 읽지 않으므로, DB가 없거나 비어
  있으면 그 JSON이 없을 때와 같은 응답(판정은 `status: empty`, 신호는 503
  `signals_not_generated`, 시장은 빈 `market_indices`)을 준다. DB를 읽을 수
  없으면 JSON이 손상됐을 때와 같은 응답이다. 이 조회는 DB 파일을 만들지 않고
  빈 DB에 스키마도 쓰지 않는다. 다른 종류와 배치의 읽기는 위 규칙 그대로다.
- 파일로 유지하는 대상: parquet `.cache/{1D,1m}`·`.cache_wf`·
  `.cache/macro`·`.cache/factor_records.parquet`, judge_cache,
  `.cache/universe`, manifest·collect_timestamps·regime·dynamic_weights,
  scan_results, ranking_report.md와 archive, weights.yml. 운영 코드의
  접근은 `core.store.files`의 원자 쓰기·parquet 접근을 거치고, mtime
  신선도 판단은 그대로다. 백테스트·감사·최적화 같은 연구 스크립트의
  결과 파일 직접 쓰기와 거부 로그 append는 이 계층 밖이다.
- 이관·전환·롤백: `scripts/migrate_store.py import|verify|export
  [--group snapshots|judgments|accounts|all]`. import는 반복 실행해도
  중복이 없고, verify는 파일·DB 건수·내용을 대조하며, export는 DB
  최신본을 호환 파일로 복구한다. 롤백은 쓰기 중단 → export → verify →
  `SIGBORA_STORE_MODE=file` 복귀 순이다. 기존 파일과 DB는 지우지 않는다.
- **확장 지점**: 새 저장 종류는 `core/store/documents.py`의 kind 표와 색인
  projection에 추가한다.

### 3. 판정 (engine)
- 규칙 판정 `core/engine/judge/`: 네트워크·파일을 모르는 순수 계산. 핵심
  조합 4 + 조건식 23 + 개별 조건 50 = 77종, 점수, 단계, 판정단·거장
  (규칙 계산이며 LLM이 아니다).
- LLM 판정 검증 `core/engine/llm_judgment.py`: 호가 보정, 하드 캡, 손익비,
  win_prob 검증. 입력에 가공 수치 금지 원칙 유지.
- 재판정 판단 `core/engine/llm_delta.py`: input_hash와 변경 사유로 증분
  갱신 대상을 정한다.
- 계획 판정 계산 `core/engine/plan_judgments.py`: 후보·입력 해시·판정 기한.
- 운영 호출처(판정 배치, signal-api 수신·대상 선정, 계획 원장, 출력)는
  `core.engine` 진입점 또는 하위 모듈을 쓴다. 기존 `core.judge`,
  `core.llm_judgment`, `core.llm_delta`, `core.plan_judgments` import는
  같은 모듈을 가리키는 호환 shim이다.
- engine 밖 판정성 코드는 그대로 남아 있다: 전략(`strategies/`), 의사결정
  (`core/decision/` 앙상블·국면·공포탐욕 등, 일부는 파일을 읽고 쓴다),
  스캔 오케스트레이션(`core/runner.py`, 수집과 판정이 한 클래스에 있다),
  신호 페이로드 조립(`output/`), LLM 원시 상태 조립(`core/llm_state.py`,
  저장 파일을 읽는다), 계획 원장·가상 계좌 정산(`core/plan_ledger.py`,
  `core/paper_trading.py`). engine은 위 네 계산 모듈만 가리킨다.
- **확장 지점**: 새 조건식은 `core/engine/judge/definitions.py`에, 새
  전략은 `strategies/` registry에 추가한다.

### 4. 외부 제공/수신 API (external)
라우터 모음 `signal-api/app/api/external.py`. 인증은 대상에 따라 갈린다.

- 관리자: `SIGNAL_API_ADMIN_TOKEN`(없으면 기존 `MUSE_INGEST_TOKEN`)을
  `X-Admin-Token` 또는 Bearer 로 받는다. 서비스 등록·권한 변경·토큰
  교체·폐기는 관리자만 한다.
- 서비스: 등록 때 1회 발급하는 서비스별 Bearer 토큰. 해시만 SQLite
  (`external_services`)에 저장하고, 교체하면 이전 토큰은 즉시 무효,
  폐기하면 인증이 거부된다. 서비스별 `scopes`(read/write)와
  `allowed_kinds`(추가 정보 종류)를 검사한다. 이 토큰은
  `/api/external/*`와 종목·봉 API, 아래 기존 전용 API에 통하고 관리자 주소에는 통하지
  않는다. 서버에서 `python scripts/register_external_service.py <이름>`으로도
  등록하며, 같은 이름을 다시 등록하면 토큰을 새로 발급한다.
- 기존 전용 API(판정 대상·원시 상태·계획 후보 조회와 LLM 판정·AI 추천·
  시황·계획 판정 수신)는 공유 토큰(`MUSE_INGEST_TOKEN`)과 서비스 토큰을
  모두 받는다. 헤더는 `X-Muse-Token`과 `Authorization: Bearer` 둘 다 된다.
  기존 전용 API는 공유 토큰을 설정하지 않으면 서비스 토큰을 보내도 503이다.
- [종목 수정·뉴스·봉 조회](./external-service-api.md)는 같은 두 헤더와 두 종류의
  토큰을 받는다. 공유 토큰을 설정하지 않아도 서비스 토큰을 쓸 수 있다.

| 방향 | 엔드포인트 | 내용 |
|---|---|---|
| 등록 | POST /api/external/services | 관리자 등록, 최초 1회 토큰 발급 |
| 등록 | GET /api/external/services, /{service_id} (`me`=자기 정보) | 관리자 목록·상세, 자기 정보 |
| 등록 | PATCH /api/external/services/{service_id} | 권한·허용 종류·활성 변경 |
| 등록 | POST·DELETE /api/external/services/{service_id}/token | 토큰 교체·폐기 |
| 제공 | GET /api/bars | 여러 종목의 1분·10분·1시간·일·주봉 조회 |
| 조회 | GET /api/stocks/{code}/news | 종목 뉴스 최신순 조회 |
| 수정 | PATCH /api/stocks/{code} | 종목별 최종 값 일부 수정 |
| 수신 | POST /api/stocks/{code}/news | 종목 뉴스 저장, 같은 링크 교체 |
| 제공 | GET /api/external/stocks, /{ticker} | 저장 종목 목록·검색, 상세·판정 요약(보유·투표 수·계획 가격 제외) |
| 제공 | GET /api/external/stocks/{ticker}/candles | 저장된 일봉·분봉 기간 조회 |
| 제공 | GET /api/external/stocks/{ticker}/inputs | 수급·재무·뉴스·공시 추가 입력(저장 데이터만) |
| 제공 | GET /api/llm-judgments/targets | 판정 대상 종목 목록(full/delta, 증분 사유·입력 해시) |
| 제공 | GET /api/llm-state/{ticker} | 종목 원시 상태 패키지 |
| 제공 | GET /api/plan-candidates | 마감본 계획 후보와 input_hash |
| 수신 | POST /api/external/information, /batch | 추가 정보 단건·일괄 수신(아래 envelope) |
| 조회 | GET /api/external/information | 자기 서비스 최신본·이력 |
| 수신 | POST /api/llm-judgments, /batch | LLM 필터·가격 판정 종목별 저장 |
| 수신 | POST /api/muse-results | AI 추천 최종 10종목 |
| 수신 | POST /api/muse-market | 시황·뉴스 |
| 수신 | POST /api/plan-judgments | 계획 shadow 판정 |

추가 정보는 공통 envelope(`schema_version=1`, `external_id`, `ticker`,
`kind`, `as_of`, `expires_at`, `payload`)로 받는다. 종류는
`trade_plan`·`price`·`recommendation`·`news`·`market_commentary`(시장
전체 시황만 ticker 생략)이고, 종류별 payload 필드 외 임의 필드는
거부한다. 서비스별 `external_id` 중복은 저장하지 않고, 내용이 바뀐
재전송은 버전 이력으로 남긴다(`external_information` 테이블). 공개 금지
정보(보유·평단·잔고·수량·투표 수)는 키와 문장 모두 수신 단계에서
거부한다. 수신 정보는 종목 상세·시황에 출처와 기준 시각을 붙여 표시만
하고 종목별 최종 값·판정·정산에는 반영하지 않는다.

- **확장 지점**: 새 외부 서비스(뮤즈·피클 등)는 관리자 등록으로 토큰과
  권한을 발급받는다. 새 추가 정보 종류는
  `signal-api/app/models/external.py`의 payload 모델과
  `layers.ENDPOINT_LAYERS`에 등록한다.

### 5. web API
토큰 없는 공개 GET. 라우터 모음 `signal-api/app/api/web.py`(일부 web GET은
외부 라우터 파일에 함께 있다). 공개 가공(`public_prices.py`, 수식 가격과
금지 문장 제거)은 signals·judge-screen·muse-results·performance·plan
계열 응답에 적용된다. health·market·muse-market GET에는 이 가공이 없다.
muse-market은 수신할 때 형식을 검사하며 금지 문구를 검사하지 않는다.
information은 공개용 변환을 거친다. muse-results는 가공 뒤 유효한 최종 가격을
채운다. 종목 조회의 `final`은 토큰이 없으면 유효한 가격만 주고, 토큰이
있으면 수정에 쓰도록 탈락한 종목의 가격도 준다(`prices_valid`로 구분).
홈·스크리너·후보의 필터·정렬은 서버 API가 수행하고 프론트는 선택 상태와
표시를 맡는다. 홈과 후보는 요청이 실패하면 기존 프론트 계산으로 표시를 유지한다.
기본값에서는 기존 목록·순서와 같다.
스크리너는 서버가 거르고 정렬한 목록(`view=list`)만 받고, 행을 펼치면 그 종목의
상세를 `GET /api/stocks/{code}`로 받는다. 목록 요청이 실패하면 직전 목록을 유지하고
다시 시도하라는 안내를 표시한다.

| 엔드포인트 | 화면 |
|---|---|
| GET /api/stocks | 주식·ETF 목록과 판정 요약, 최종 값. AI 통과·최소 신뢰도 필터와 신뢰도 정렬 |
| GET /api/stocks/{code} | 종목 정보와 전체 판정, 최종 값. 스크리너의 펼친 행 |
| GET /api/catalog | 홈 카드 출처·자산군·AI 통과·점수·차단·만료·목표 도달 필터와 6종 정렬 |
| GET /api/judge-screen | 스크리너. 파라미터 없으면 기존 전체 응답, 있으면 조건식 AND/OR·프리셋·최소 점수·AI 통과 필터와 4종 정렬(조건별 ETag). `view=list`는 목록 행의 항목과 AI 판정 요약만 준다 |
| GET /api/candidates | 후보 단계·AI 통과 필터와 점수·신뢰도 정렬 |
| GET /api/information | 외부 추가 정보 공개 최신본(종목 상세·시황, 출처·기준 시각 포함, 만료·비활성 제외) |
| GET /api/signals, /api/signals/{ticker} | 전략 신호(홈 카드 원본 중 하나)·상세. 홈은 judge-screen·muse-results·llm summary도 함께 쓴다 |
| GET /api/muse-results | AI 추천 |
| GET /api/muse-market | 시황 화면 |
| GET /api/market | 지수·매크로 표시(시황 화면이 아니다) |
| GET /api/performance, /api/plan-performance | 성과 |
| GET /api/llm-judgments/summary, /{ticker} | AI 매매 신뢰도·계획 표시 |
| GET /api/plan-judgments | 계획 판정 표시 |
| GET /api/health | 상태 확인 |

엔드포인트별 계층 표는 `signal-api/app/api/layers.py`가 고정하고 테스트가
실제 라우트와의 일치를 강제한다. FastAPI 기본 `/docs`·`/openapi.json`은
표에 없다.

## 운영 주기
기준은 `deploy/crontab.example`이다(공용 flock으로 장중·마감·배포 배치를
직렬화하고, collect_live는 flock 없이 돈다).

- 평일 08:01·08:31: 판정 스크리너 재생성만(`deploy/intraday.sh`).
- 평일 09:01~15:31 매시 1·31분: 판정 → 수집(1h) → 전략 스캔.
- 평일 14:00: 1D 포함 수집(smart-skip 없음) → 전략 스캔 추가.
- 평일 08:00~19:58 2분마다 + 16:15·16:30(16:30은 두 예약이 겹침): 현재가·지수·매크로 부분 갱신
  (`scripts/collect_live.py`, 공포탐욕 피어는 55분 간격).
- 평일 16:10 마감(`deploy/close.sh`): 마감본 저장 → 수집 → 스캔 → 당일
  판정 검증 → 가상 계좌 정산(`paper_trade.py`) → 계획 원장 정산
  (`plan_ledger.py`).
- 토요일 02:00: WF 장기 이력 수집 → holding 추천 집계.
- LLM 판정 10분 증분은 이 저장소의 cron이 아니라 외부 스크립트가
  targets·llm-state·llm-judgments API로 수행한다.
- 배포: `docs/deploy.md`. `deploy/deploy.sh`는 git pull → 판정 → 수집 →
  스캔 → signal-web 빌드 → systemd 재시작 순이고 정산은 하지 않는다.
  signal-api와 signal-web은 systemd 서비스다.

## 남은 부채 (후속)
- `signal-api`가 `sys.path`로 core를 import한다(signal-api/app 20파일,
  scripts도 29파일이 같은 방식). 패키지 경계 정리는 후속.
- 전략 추가 시 정책 맵 여러 곳을 함께 고쳐야 한다.
- 기존 전용 외부 API는 공유 토큰과 서비스 토큰을 모두 받지만 어느
  서비스가 보냈는지는 기록하지 않는다.
