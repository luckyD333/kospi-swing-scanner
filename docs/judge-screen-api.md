# 판정단 스크리너 API

규칙 엔진(`core/judge`)이 유니버스 전 종목을 판정한 결과를 돌려주는 signal-api 엔드포인트. LLM은 쓰지 않는다.

| 메서드 | 경로 | 인증 | 용도 |
|---|---|---|---|
| `GET` | `/api/judge-screen` | 없음 | 최신 판정 결과 전체 |

쿼리 파라미터가 없으면 전체 판정을 저장된 순서로 준다. [거르기, 정렬, 목록용 보기](#거르기-정렬-목록용-보기)는 서버가 계산한다.

```
scripts/build_judge.py ──→ data/sigbora.sqlite3 의 판정 문서 ──→ GET /api/judge-screen
  (네이버 수집 + 판정)        (호환 파일 judge_screen.json 도 함께)   (계획 가격을 빼고 반환)
```

## 응답 상태

모든 응답에 `Cache-Control: no-cache`가 붙는다.

| 상황 | HTTP | 본문 |
|---|---|---|
| 정상 | 200 | 파일 내용 + `"status": "ok"`. `plan`의 `entry`·`stop`·`target`과 `algorithms[].exit`는 항상 `null`이며 투표 집계 숫자는 제외한다 |
| 파일 없음 (배치가 아직 돌지 않음) | 200 | `{"status": "empty", "generated_at": null, "universe": null, "algorithms": [], "stocks": [], "failed": []}` |
| 파일 손상 또는 읽기 실패 | 503 | `{"error": "judge_screen_malformed"}` |

손상으로 보는 경우는 JSON 파싱 실패, UTF-8이 아닌 파일, `NaN`·`Infinity` 포함, 최상위 필드(`generated_at`, `universe`, `algorithms`, `stocks`, `failed`)의 누락이나 타입 오류다. 종목 내부 필드는 API가 검사하지 않고 배치가 책임진다. API는 손상된 파일을 고치거나 지우지 않는다.

`status`는 API가 붙이는 값이며 파일에는 없다. `empty` 응답에는 `schema_version`이 없다. 아래 스키마와 예시는 파일 기준이다.

공개 응답에서 `stocks[].votes24`와 `stocks[].masters`는 각각 매수 수가 매도 수보다 많은지 `buy_dominant`(boolean)로 알려 준다. 동률은 `false`다. `masters.representative`와 개별 판정은 유지한다. `buy`, `neutral`, `sell`, `hold` 숫자는 저장 파일에만 남는다.

파일이 오래됐는지는 API가 판단하지 않는다. 배치가 실패하면 이전 파일이 그대로 남으므로, 화면은 `generated_at`으로 신선도를 표시해야 한다.

## 거르기, 정렬, 목록용 보기

| 인자 | 값 |
|---|---|
| `a`, `mode` | 쉼표로 구분한 알고리즘 `id`. `mode=and`(기본값)는 모두, `or`는 하나 이상 충족. 모르는 `id`는 무시한다 |
| `preset` | `score`(60점 이상) \| `masters`, `votes24`(매수 우세) |
| `min_score` | 타점 점수의 최솟값. 점수가 없는 종목은 빠진다 |
| `ai_pass` | `true`는 LLM 요약의 `status`가 `valid`인 종목, `false`는 나머지 전부(탈락, 만료, 값 없음) |
| `sort`, `direction` | `score`(기본값) \| `price` \| `pct_change` \| `ai`(신뢰도), `desc`(기본값) \| `asc`. 값이 없는 종목은 항상 뒤에 오고, 같은 값은 저장된 순서를 따른다 |
| `limit`, `offset` | 거르고 정렬한 결과에서 잘라 낼 개수와 시작 위치 |
| `view` | `full`(기본값) \| `list`(스크리너 목록용 보기) |

`a`, `preset`, `min_score`, `sort`, `ai_pass`, `limit` 중 하나를 보내거나 `mode`, `direction`, `offset`, `view`를 기본값과 다르게 보내면 최상위에 세 항목이 추가된다. `total`은 전체 종목 수, `filtered`는 `limit`을 적용하기 전의 결과 수, `unknown_count`는 확인 불가 때문에 결과에서 빠진 종목 수다. `algorithms`의 충족 수와 확인 불가 수는 항상 전체 종목 기준이다. `mode`, `preset`, `sort`, `direction`, `view`의 값이 틀리면 422와 `{"error": "invalid_filter"}`를 반환한다.

`view=list`는 다른 인자와 함께 쓸 수 있고 최상위 항목은 위와 같다. `stocks`의 각 행에는 아래 항목만 있다. 행을 펼친 상세는 [`GET /api/stocks/{code}`](./external-service-api.md#2-종목-목록과-상세-조회)의 `judgment`로 받는다.

| 항목 | 내용 |
|---|---|
| `code`, `name`, `market`, `price`, `pct_change`, `score`, `verdict`, `stage_name`, `stage_sub`, `matched`, `base_date`, `input_hash` | 전체 응답과 같다. 저장된 판정에 없는 항목은 `null`이다 |
| `masters` | `{representative}` |
| `plan` | `{trade_allowed}`. 계획이 없으면 `null` |
| `llm` | [`GET /api/llm-judgments/summary`](./llm-judgments-api.md)의 `judgments` 항목과 같다. 판정이 아직 없는 종목은 `status`가 `pending`이다. `null`이면 그 종목의 요약을 읽지 못한 것이다 |

최상위의 `llm_available`이 `false`면 LLM 요약을 하나도 읽지 못한 것이다. 이때도 200을 반환하고 모든 `llm`이 `null`이므로 `ai_pass=true`의 결과는 비고 `sort=ai`는 저장된 순서가 된다. 판정이 아직 없는 `empty` 응답에는 `llm_available`이 없다.

## 응답 스키마

### 최상위

| 필드 | 타입 | 설명 |
|---|---|---|
| `status` | string | `ok` \| `empty` |
| `schema_version` | string | 현재 `"1.0"` |
| `generated_at` | string | 배치 시작 시각. KST ISO 8601, 초 단위 (`2026-12-28T16:45:00+09:00`) |
| `universe` | object | 유니버스 요약 |
| `algorithms` | array | 알고리즘 77종의 정의와 집계 |
| `stocks` | array | 판정된 종목. `score` 내림차순, 같으면 `plan.rr` 내림차순. 값이 `null`이면 뒤로 간다 |
| `failed` | array | 판정하지 못한 종목. 없으면 `[]` |

### universe

| 필드 | 타입 | 설명 |
|---|---|---|
| `definition` | string | 화면에 표시할 유니버스 정의 문구 |
| `count` | int | 제외 규칙까지 적용한 종목 수. `stocks`와 `failed` 길이의 합과 같다 |
| `intersection_count` | int | 제외 규칙 적용 전 교집합 종목 수 |
| `excluded_count` | int | 제외된 종목 수 (`intersection_count - count`) |
| `excluded` | object | 사유별 제외 수: `etf`(주식이 아닌 상품 전체. 응답의 종목 유형이 비면 ETF 브랜드 이름으로 판정), `preferred`, `spac`, `low_price`(1,000원 미만). 한 종목은 이 순서에서 처음 걸린 사유로만 센다 |
| `partial` | bool | `true`면 순위 페이지 일부가 실패해 순위와 종목 구성이 평소와 다를 수 있다 |

### algorithms 항목

핵심 조합 4종, 조건식 23종, 개별 조건 50개 순서로 항상 77개다.

| 필드 | 타입 | 설명 |
|---|---|---|
| `id` | string | `R1`·`R5`·`R3`·`R4`, `P01`~`P23`, `K01`~`K50` |
| `kind` | string | `core` \| `strategy` \| `condition` |
| `name`, `desc`, `tag`, `group` | string | 표시용 이름, 설명, 태그, 묶음 |
| `computable` | bool | `false`면 공개 데이터가 없어 모든 종목에서 확인 불가 |
| `evidence`, `exit` | string \| null | 백테스트 근거와 청산 기준. `core`에만 있다 |
| `isCore` | bool | 상세 필수 조건 여부. 핵심 조합 4종과 스캔 핵심 S1·S6·S7만 `true`이며, 구형 배치 응답도 서버가 같은 규칙으로 보강한다 |
| `axis` | string | 상세 5축 분류(`trend`·`flow`·`momentum`·`value`·`risk`). 조건 80개(정의 77 + 스캔 S1·S6·S7)를 중복 없이 나누며 구형 배치 응답도 서버가 보강한다 |
| `matched_count` | int | 충족한 종목 수 |
| `unknown_count` | int | 확인 불가인 종목 수 |

미충족 종목 수는 `stocks` 길이에서 두 값을 뺀 것이다.

### stocks 항목

| 필드 | 타입 | 설명 |
|---|---|---|
| `code`, `name` | string | 종목 코드 6자리(영문 포함 가능), 종목명 |
| `market` | string | `KOSPI` \| `KOSDAQ` |
| `price` | number | 현재가. 장중이면 판정 기준 종가와 다르다 |
| `price_as_of`, `price_source`, `change_pct_verified` | string \| null, string \| null, bool | 가격의 실제 관측 시각과 출처(`screen_quote`·`confirmed_close`), 등락률 검증 여부. 배치 생성 시각과 다르다 |
| `pct_change` | number \| null | 전일 종가 대비 등락률(%), 소수 둘째 자리. 휴장일과 장 시작 전에는 마지막 거래일의 등락률 |
| `volume_rank`, `market_cap_rank` | int | KOSPI·KOSDAQ 합산 순위 (1~500) |
| `score` | int \| null | 타점 점수 0~100. 확인된 배점 대비 획득률 |
| `verdict` | string | `매수` \| `분할매수` \| `관망` \| `비중축소` \| `매도` \| `판정 보류` |
| `stage` | int | 시그널 단계 1~5 |
| `stage_name` | string | `대기` \| `매집` \| `수렴` \| `돌파` \| `과열` (1~5 순서) |
| `stage_sub` | string | 1단계에서만 `1-A 하락` \| `1-B 추세 진행` \| `1-C 방향 없음`, 그 외 `""` |
| `matched` | string[] | 충족한 알고리즘 `id` |
| `unknown` | string[] | 확인 불가인 알고리즘 `id`. 두 목록에 모두 없으면 미충족 |
| `core_parts` | object | 핵심 조합(`R1`, `R5`, `R3`, `R4`)별 부분 조건 목록 `{label, ok}[]`. `ok`는 bool \| null이고, 전부 `true`면 그 조합을 충족한다. `R3`·`R4`의 수급 항목은 데이터가 없으면 `ok: true`이면서 라벨 끝에 `(데이터 없으면 미적용)`이 붙는다. 이 필드가 생기기 전 파일에는 없다 |
| `votes24` | object | 판정단 24명 집계: `buy`, `neutral`, `sell`, `hold`. 합은 항상 24 |
| `masters` | object | 거장 12명(8~19번) 집계: `buy`, `neutral`, `sell`, `hold`(합 12)와 `representative` |
| `plan` | object \| null | 매매 계획. 진입 자리가 없으면 `null` |
| `input_hash` | string \| null | 계획 값(가격·허용 여부·차단 사유·점수·단계 등)의 SHA-256. 현재가와 등락률은 넣지 않는다. [plan-candidates의 `input_hash`](./plan-judgments-api.md#input_hash)와 같은 방법으로 계산하며, 화면이 LLM 판정과 같은 계획인지 비교할 때 쓴다. 계획이 없으면 `null`. 이 필드가 생기기 전 파일에는 없다 |
| `checklist` | array | `{label, ok}` 3개. `ok`는 bool \| null |
| `supports`, `resistances` | array | `{price, strength}` 최대 3개씩, 현재 판정 종가에 가까운 순. `strength`는 최근 120봉 거래량 중 비중(%) |
| `breakout_line` | number \| null | 돌파선. 최근 약 30거래일 안에서 종가가 직전 20일 최고가를 넘은 가장 최근 봉을 찾아, 그때의 20일 최고가를 쓴다. `R3` 청산(돌파선 97% 이탈 시 손절)의 기준이며 `R3` 충족 여부와 무관하게 채운다 |
| `exclusions` | string[] | 매매 제외 사유(급등, 과열, 거래대금 부족, 악재 공시 등). 사유가 있어도 종목은 목록에 남는다 |
| `judges` | array | 판정단 24명의 개별 판정, 번호순 |
| `base_date` | string | 판정에 쓴 마지막 확정 일봉 날짜 (`YYYY-MM-DD`) |
| `intraday_excluded` | bool | `true`면 장중이라 당일 미확정 봉을 빼고 판정했다 |
| `bars_source` | string | 일봉 출처. `cache`(Job A parquet) \| `chart`(네이버 차트 API) |
| `missing_inputs` | string[] | 조회에 실패한 입력. [확인 불가](#확인-불가null) 참고 |

`score`가 60 이상이어도 과열, 당일 +8% 이상 급등, 하락 상태(`1-A`), 진입 자리 없음, 손익비 1.0 미만 중 하나에 걸리면 `verdict`는 `관망`으로 낮춘다.

`masters.representative`는 `매수` \| `중립` \| `매도` \| `의견 갈림`(과반 없음) \| `판단 유보`(12명 모두 유보)다. 과반은 유보를 뺀 인원으로 계산한다.

#### plan

| 필드 | 타입 | 설명 |
|---|---|---|
| `entry`, `stop`, `target` | int | 진입가, 손절가, 1차 목표가. 호가 단위로 내림 |
| `rr` | number | 손익비, 소수 둘째 자리 |
| `rr_label` | string | `우수`(2 이상) \| `가능`(1.5 이상) \| `부족, 물량 축소 또는 대기`(1 이상) \| `진입 금지`(1 미만) \| `추정 목표(저항 없음, 2R 가정)` |
| `target_estimated` | bool | `true`면 위쪽 저항이 없어 위험 폭의 2배로 추정한 목표가. 이때 손익비도 추정이라 `우수`를 붙이지 않는다 |
| `trade_allowed` | bool | `false`면 계획은 참고용이고 매매는 막는다 |
| `block_reasons` | string[] | 차단 사유 전부. 허용이면 `[]` |

`target`은 진입가보다 높은 가장 가까운 저항이다. `rr_label`, `trade_allowed`, `block_reasons`는 이 필드가 생기기 전 파일에는 없다. 차단 조건과 원장 규칙은 [plan-ledger.md](./plan-ledger.md)에 있다. LLM이 계획을 판정할 때는 이 응답 대신 [plan-candidates](./plan-judgments-api.md)를 쓴다.

#### judges 항목

| 필드 | 타입 | 설명 |
|---|---|---|
| `no` | int | 1~24 |
| `name`, `group` | string | 이름, 묶음 |
| `verdict` | string | `매수` \| `중립` \| `매도` \| `판단 유보`. 6번(하락론자)은 `매수` 대신 `매도 근거 약함` |
| `confidence` | int \| null | 조건 충족 정도이며 수익 확률이 아니다. 판단 유보면 `null` |
| `reason` | string | 판정 근거 문장 |

`votes24`는 `매도 근거 약함`을 `neutral`로 센다. 24번(내 계좌 비중 점검)은 시드와 보유 수량이 배치에 없어 항상 `판단 유보`이고, 따라서 `votes24.hold`는 1 이상이다.

### failed 항목

`{code, name, reason}` 형식이다.

| `reason` | 뜻 |
|---|---|
| `기본 정보 조회 실패` | 종목 기본 정보 API 실패. 전체 제한 시간을 넘겨 요청을 생략한 종목도 여기에 해당 |
| `일봉 조회 실패` | parquet 캐시를 쓸 수 없고 차트 API도 실패 |
| `확정된 일봉 없음` | 당일 미확정 봉을 빼면 남는 봉이 없음 |
| `판정 오류: <예외 이름>` | 예상 밖 데이터로 계산 실패. 상세 내용은 배치 로그에 남는다 |

### 예시

값은 형식을 보이기 위한 것이다. `algorithms`, `checklist`, `judges`는 첫 항목만, `core_parts`는 일부만 적었다.

```json
{
  "status": "ok",
  "schema_version": "1.0",
  "generated_at": "2026-12-28T16:45:00+09:00",
  "universe": {
    "definition": "거래량 상위 500 ∩ 시가총액 상위 500 (KOSPI·KOSDAQ 합산), 우선주·ETF·스팩·1,000원 미만 제외",
    "count": 2,
    "intersection_count": 3,
    "excluded_count": 1,
    "excluded": {"etf": 0, "preferred": 1, "spac": 0, "low_price": 0},
    "partial": false
  },
  "algorithms": [
    {
      "id": "R1", "kind": "core", "name": "R1 저점권 급락 반전 핵심",
      "desc": "저점권(60일 최저가 +10% 이내) + …", "tag": "핵심", "group": "핵심 조합",
      "computable": true, "evidence": "백테스트: …", "exit": "청산 기준: 손절 -4% / 목표 +8% / 만기 10거래일",
      "matched_count": 0, "unknown_count": 0
    }
  ],
  "stocks": [
    {
      "code": "000010", "name": "가나", "market": "KOSPI",
      "price": 10000, "pct_change": -0.35,
      "volume_rank": 1, "market_cap_rank": 2,
      "score": 62, "verdict": "분할매수",
      "stage": 2, "stage_name": "매집", "stage_sub": "",
      "matched": ["K17", "K49"], "unknown": ["K25", "K26", "K29", "K45", "K50"],
      "core_parts": {"R4": [{"label": "3음봉 후 첫 양봉", "ok": false}]},
      "votes24": {"buy": 8, "neutral": 9, "sell": 5, "hold": 2},
      "masters": {"buy": 4, "neutral": 5, "sell": 3, "hold": 0, "representative": "의견 갈림"},
      "plan": {"entry": 10000, "stop": 9700, "target": 10600, "rr": 2.0, "rr_label": "추정 목표(저항 없음, 2R 가정)",
               "target_estimated": true, "trade_allowed": false,
               "block_reasons": ["매집 단계: 수렴 또는 돌파로 바뀌기 전까지 계획은 참고용"]},
      "input_hash": "0000000000000000000000000000000000000000000000000000000000000000",
      "checklist": [{"label": "기준 장대양봉 (+10%↑·최근 18거래일)", "ok": false}],
      "supports": [{"price": 9720, "strength": 22}], "resistances": [],
      "breakout_line": 9850,
      "exclusions": [],
      "judges": [
        {"no": 1, "name": "시장 분석가", "group": "기초 분석", "verdict": "매수", "confidence": 75, "reason": "…"}
      ],
      "base_date": "2026-12-28", "intraday_excluded": false,
      "bars_source": "cache", "missing_inputs": []
    }
  ],
  "failed": [{"code": "000020", "name": "다라", "reason": "기본 정보 조회 실패"}]
}
```

## 확인 불가(null)

입력이 없으면 미충족(`false`)으로 바꾸지 않고 확인 불가로 남긴다. 알고리즘은 `unknown` 목록에, 체크리스트는 `ok: null`로 나타난다. 여러 조건을 묶은 알고리즘은 하나라도 미충족이면 미충족이고, 미충족 없이 확인 불가가 섞이면 확인 불가다.

### 항상 확인할 수 없는 항목

| 항목 | 이유 |
|---|---|
| `K25` 연기금 순매수 | 기관 합계만 제공되고 연기금 구분이 없음 |
| `K26` 외국인 보유율 20거래일 연속 상승 | 수급 API가 최근 10거래일만 제공 |
| `K29` 프로그램 비차익 순매수 | 공개 데이터 없음 |
| `K45` 어닝 서프라이즈 예상 | 공개 데이터 없음 |
| `K50` 위험 종목 아님 | 관리종목·투자주의환기 지정 여부를 확인할 수 없음. 악재 공시가 있으면 미충족, 없으면 확인 불가이며 충족은 나오지 않는다 |
| `P07`, `P12`, `P15` | `K50`과 같은 조건을 포함해 충족이 나오지 않는다. 다른 조건이 미충족이면 미충족 |
| 판정단 24번 | 시드와 보유 수량을 배치가 모름 |

앞의 네 개만 `computable: false`다. 판정단 개별 조건 중 위험 일정, 투자자 여론, 전 종목 RS 순위, 금리·유동성, 이익 전망, ROIC, 해자, 경영진, 잉여현금흐름도 입력이 없다. 확인된 조건의 가중치 합이 50% 미만인 판정자는 `판단 유보`가 된다.

### 조회에 실패했을 때

`missing_inputs`의 값과 영향은 다음과 같다. 응답은 왔지만 값이 비어 있는 경우에도 해당 항목은 확인 불가가 되며, 이때는 `missing_inputs`에 나오지 않는다.

| 값 | 확인 불가가 되는 것 |
|---|---|
| `integration` | PER, PBR, EPS, 시가총액, 배당수익률 (`P02`·`P18`, `K37`~`K41`, `K48`) |
| `trend` | 외국인·기관·개인 5일 수급 (`K04`, `K23`, `K24`, `K27`) |
| `disclosure` | 악재 공시, 자사주 공시 (`K49`) |
| `news` | 호재성 뉴스 (판정단 2·9번의 조건) |
| `finance_annual` | ROE, 부채비율, 영업이익률, 매출 증가율, 유보율 등 (`K42`~`K44`, `K46`, `K47`) |
| `finance_quarter` | 분기 순이익, 분기 EPS 증가율 (`K40`, 판정단 14번의 조건) |
| `index_bars` | 지수 대비 강도, 지수 60일선 (판정단 조건). 일봉도 parquet 대신 차트 API로 받는다 |

예외로 `R3`와 `R4`는 수급이 없으면 확인 불가가 아니라 수급 필터를 적용하지 않고 판정한다. `unknown`에 `K04`가 있는 종목이 `R3`·`R4`를 충족했다면 수급은 확인되지 않은 것이다.

### 그 밖의 null

| 필드 | `null`인 경우 |
|---|---|
| `score` | 확인된 배점이 100점 중 70점 미만. `verdict`는 `판정 보류` |
| `plan` | 진입 자리가 없음. 데이터 누락과는 다르다 |
| `pct_change` | 비교할 전일 봉이 없음 |
| `breakout_line` | 최근 돌파가 없음. 데이터 누락과는 다르다 |
| `judges[].confidence` | 판단 유보 |

상장한 지 얼마 안 된 종목은 봉이 모자라 장기 이평선이나 52주 고저를 쓰는 항목이 확인 불가가 된다.

## 배치 실행

```bash
python scripts/build_judge.py --data-dir data --cache-root .cache
```

| 인자 | 기본값 | 설명 |
|---|---|---|
| `--data-dir` | `data` | `sigbora.sqlite3`·`judge_screen.json`과 `judge_cache/`를 둘 디렉터리. signal-api의 `SIGNAL_API_DATA_DIR`과 같아야 한다 |
| `--cache-root` | `.cache` | Job A가 만든 parquet 캐시 위치 |
| `--max-seconds` | `600` | 네이버 수집 전체 제한 시간(초). 넘으면 새 요청을 보내지 않는다 |
| `--save-history` | 꺼짐 | 마감 배치 전용. 거래일 15:30 이후면 `judge_history/YYYY-MM-DD.json`에도 저장한다. [보존 정책](./plan-ledger.md#1-마감본-보존-정책) |

| 종료 코드 | 상황 | `judge_screen.json` |
|---|---|---|
| 0 | 한 종목 이상 판정. 일부 실패는 `failed`에 기록 | 교체 |
| 1 | 거래량이나 시가총액 순위가 비었음, 또는 판정된 종목이 없음 | 유지 |

파일 쓰기 실패 같은 예상 밖 오류는 예외로 끝나며 이때도 기존 파일은 유지된다.

- 평일 KST 08:01~15:31에 30분 간격으로 재생성하고 16:10 마감 배치에서 수집·스캔 전에 다시 실행한다. 장중에는 공용 잠금이 바쁘거나 개장 전 거래량 순위가 비면 기존 파일이 유지된다. 홈·스크리너·후보 화면은 2분마다 재조회한다. [deploy.md](./deploy.md) 참고.
- 장 시작 전(08~09시)에는 네이버가 거래량 순위를 비워 두므로 종료 코드 1이 된다.
- 장중에도 실행할 수 있다. 당일 봉을 빼고 전일까지의 확정 봉으로 판정한다. 장중 여부는 종목의 `marketStatus`가 `OPEN`이거나 현재 시각이 15:30 전인지로 정한다.
- 네이버 동시 요청은 최대 12개, 요청당 제한 시간은 8초다. 연결 오류와 429·5xx만 0.5초 뒤 한 번 재시도한다.

## 입력 출처와 캐시

| 입력 | 출처 | 캐시 |
|---|---|---|
| 거래량·시가총액 순위 | `m.stock.naver.com/api/stocks/{quantTop,marketValue}/{KOSPI,KOSDAQ}` 시장별 100개 × 5페이지 | 없음 |
| 기본 정보 (현재가, 장 상태) | `m.stock.naver.com/api/stock/{code}/basic` | 없음 |
| 지수 일봉 (400일) | `api.stock.naver.com/chart/domestic/index/{market}/day` | 없음 |
| 종목 일봉 | `<cache-root>/1D/{code}.parquet`, 쓸 수 없으면 `api.stock.naver.com/chart/domestic/item/{code}/day` (3년) | Job A의 캐시를 읽기만 함 |
| `integration`, `trend`, `disclosure` | `m.stock.naver.com/api/stock/{code}/…` | 30분 |
| `news` | `m.stock.naver.com/api/news/stock/{code}` 최근 5건 | 30분 |
| `finance_annual`, `finance_quarter` | `m.stock.naver.com/api/stock/{code}/finance/{annual,quarter}` | 20시간 |

캐시는 `<data-dir>/judge_cache/{code}.json`에 종목별로 저장하며 항목마다 `{"fetched_at", "data"}`를 가진다. 성공한 응답만 저장하고, 만료된 값은 다시 받기에 실패해도 쓰지 않는다. 손상된 파일은 무시하고 다시 받는다. 지워도 다음 실행에서 새로 만든다. 유니버스에서 빠진 종목의 파일을 자동으로 지우지는 않는다.

지수는 같은 폴더에 두 파일로 남긴다. `KOSPI.json`은 모의 계좌 정산이 읽는 확정 종가이고, `index_bars.json`은 [LLM 입력 상태](./llm-judgments.md#지수-봉)가 읽는 KOSPI·KOSDAQ의 최근 일봉 10개다. 뒤의 파일에는 진행 중인 당일 봉도 들어 있다.

parquet 일봉은 다음을 모두 만족할 때만 쓴다. 하나라도 어긋나면 차트 API로 받는다.

- 파일을 읽을 수 있고 날짜 index와 시가·고가·저가·종가·거래량 컬럼이 모두 있다 (손상된 파일도 옮기거나 지우지 않는다)
- 유효한 봉이 400개 이상이고, 지수의 마지막 확정 거래일까지 있다
- 그 거래일 15:30 이후에 저장됐다
- 장 마감 후라면 마지막 종가가 기본 정보의 종가와 같다
- 전일 대비 종가 비율이 0.69~1.31을 벗어난 날이 없다 (분할·증자 전 가격이 섞인 캐시 방지)

### 유니버스를 새로 조회하는 이유

전 시장 순위를 만들려면 잘리지 않은 KOSPI·KOSDAQ 목록이 필요한데 기존 산출물에는 없다.

- `data/market_snapshot.json`: 거래량과 시가총액은 있지만, 시가총액 5,000억~3조 원 범위에서 거래량 상위 100종목과 ETF 30개로 이미 잘린 목록이다.
- `.cache/universe/`: 운영 수집이 KOSPI만 대상으로 하고, 거래량과 종목 유형이 없다.
