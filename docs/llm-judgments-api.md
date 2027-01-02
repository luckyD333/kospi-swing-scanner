# LLM 필터·가격 판정 API

원시 상태를 내주고, LLM이 낸 필터·가격 판정을 받아 검증·저장하고, 종목 상세에 공개한다. 판정 규칙은 [llm-judgments.md](./llm-judgments.md), 호출 절차는 [llm-agent.md](./llm-agent.md)를 따른다. 판정은 기록과 표시에만 쓴다. 주문, 8계좌 모의매매, [계획 판정](./plan-judgments-api.md)에는 반영하지 않는다.

| 메서드 | 경로 | 인증 | 용도 |
|---|---|---|---|
| `GET` | `/api/llm-state/{ticker}` | 토큰 | 판정에 넣을 원시 상태 |
| `GET` | `/api/llm-judgments/targets` | 토큰 | 판정할 종목 목록 |
| `POST` | `/api/llm-judgments` | 토큰 | 판정 1건 저장 |
| `POST` | `/api/llm-judgments/batch` | 토큰 | 판정 여러 건 저장 |
| `GET` | `/api/llm-judgments/summary` | 없음 | 종목별 대표 판정의 신뢰도·상태·진입가·손절가·목표가 |
| `GET` | `/api/llm-judgments/{ticker}` | 없음 | 종목의 대표 판정과 최신 판정(공개 필드) |

**대표 판정**은 `source`가 `universe`, `timeframe`이 `1D`, `style`이 `swing`인 판정 중 `judged_at`이 가장 늦은 1건이다.

공용 토큰(`SIG_BORA_INGEST_TOKEN`)이나 [서비스 토큰](./external-service-api.md)을 `X-Sig-Bora-Token` 또는 `Authorization: Bearer`로 보낸다. 서비스 토큰은 조회에 읽기 권한, 전송에 쓰기 권한이 필요하다. 서버에 공용 토큰이 없으면 서비스 토큰을 보내도 503이다.

새 대표 판정을 저장하면 종목별 최종 값에서 점수만 유지한다. 다른 서비스가 수정한 값도 새 판정의 값으로 바뀐다. 탈락한 판정의 가격도 저장한다. 판정에 쓸 수 있는 가격이 없으면 만료되지 않은 기존 가격을 유지한다. 중복 전송이나 대표가 되지 않은 판정은 최종 값을 바꾸지 않는다.

## GET /api/llm-state/{ticker}

`build_state`의 결과를 그대로 준다. 배치가 저장한 DB 문서와 파일을 읽고 외부를 호출하지 않는다. 읽지 못한 항목은 `missing`에 사유와 함께 남으므로, 처음 보는 종목 코드도 200이다.

쿼리 `timeframe`은 `1D`(기본값) 또는 `10m`이다. 다른 값은 422 `{"error":"invalid_timeframe"}`이다.

| 환경변수 | 기본값 | 설명 |
|---|---|---|
| `SIGNAL_API_DATA_DIR` | `data` | `sigbora.sqlite3`와 호환 JSON이 있는 디렉터리 |
| `SIGNAL_API_CACHE_ROOT` | `SIGNAL_API_DATA_DIR` 옆의 `.cache` | 일봉과 1분봉 캐시. signal-api 실행 계정에 읽기 권한이 필요하다 |

## GET /api/llm-judgments/targets

판정 유니버스 전체와 화면에 나오는 종목(최신 AI 추천, 현재 보유 종목, 전략 신호)을 합쳐 중복 없이 준다. 스크리너는 유니버스 전체를 보이고, 홈과 후보 화면의 종목은 모두 이 목록에서 나온다. 저장된 파일만 읽는다.

쿼리 `mode`는 `full`(기본값, 전체) 또는 `delta`(다시 판정할 종목만)다. 다른 값은 422 `{"error":"invalid_mode"}`이다.

```json
{
  "mode": "delta", "generated_at": "2026-12-30T10:00:00+09:00",
  "universe_generated_at": "2026-12-30T09:50:00+09:00", "count": 1,
  "targets": [{"code": "005930", "name": "삼성전자", "sources": ["universe", "strategy"],
               "reasons": ["price_move_2pct"], "input_hash": "<sha256 16진수 64자>"}],
  "unavailable": [], "unavailable_sources": []
}
```

| 필드 | 설명 |
|---|---|
| `sources` | `universe`, `final`(최신 AI 추천), `strategy`(전략 신호) 중 해당하는 것. `TARGET_REACHED`는 해당 전략 신호만 제외한다 |
| `reasons` | 다시 판정할 사유. `full`에서는 빈 배열일 수 있다 |
| `input_hash` | 지금 상태의 해시. 판정을 보낼 때 그대로 붙인다 |
| `unavailable` | 판정 이력 파일이 손상돼 저장할 수 없는 종목. `targets`에서 빠진다 |
| `unavailable_sources` | 파일이 손상돼 읽지 못한 출처. 이 값이 있으면 목록이 완전하지 않다 |

| 사유 | 조건 |
|---|---|
| `new_member` | 받은 판정이 전혀 없음 |
| `missing` | 다른 판정은 있으나 대표 판정이 없음 |
| `input_changed` | `input_hash`가 대표 판정과 다름 |
| `price_move_2pct` | 현재가가 판정 때보다 2% 이상 움직임. `live_quote`와 `quote`(스크리너) 중 가장 최신 값을 쓰며 기준 시각이 `judged_at`보다 이르면 비교하지 않는다 |
| `new_news`, `new_disclosure` | 판정 때 없던 뉴스나 공시가 있음 |
| `expired` | 대표 판정의 상태가 `expired` 또는 `delayed` |
| `retry` | 대표 판정의 결과가 `invalid` |

가격, 뉴스, 공시는 저장된 `state`와 비교한다. 대표 판정에 `state`가 없으면 이 세 사유는 나오지 않는다.

`input_hash`는 종목 코드, 최근 확정 봉 60개, 수급, 지지·저항, 52주 고저의 SHA-256이다. 조회 시각, 진행 중인 봉, 현재가, 순위, 거래대금은 넣지 않는다. 지수나 환율 같은 시장 공통 자료도 빠지므로 시장만 움직였을 때 전 종목이 대상이 되지 않는다.

판정 문서가 DB에 없거나 손상됐으면 503 `{"error":"stock_universe_unavailable"}`이다. 일부 종목만 주지 않는다. 인증 오류는 아래 표와 같다.

## POST /api/llm-judgments

정의되지 않은 필드는 `filter`와 `price` 안에서도 거부한다. 보유 정보와 투표 필드가 여기서 걸린다. `filter.passed`는 LLM의 판단으로 저장할 뿐이다. 최종 통과 여부는 서버가 `validate_judgment`로 정하며 보낼 수 없다.

| 필드 | 제약 |
|---|---|
| `id` | 필수. 요청 식별자, 1~100자. 종목마다 한 번만 저장한다 |
| `code` | 필수. 영숫자 6자리 |
| `name` | 종목명. 다른 출처에 없는 종목의 상세 제목에 쓴다 |
| `source` | 필수. `final`(최종 추천), `strategy`(전략 신호), `screener`(스크리너), `universe`(유니버스 전체 판정) |
| `strategy`, `timeframe` | `source`가 `strategy`이면 둘 다 필수. `universe`이면 `timeframe`은 필수이고 `strategy`는 보낼 수 없다. `timeframe`은 `1D`, `1W`, `1h`, `10m` 같은 형식 |
| `style` | 필수. `swing` 또는 `day` |
| `filter` | 필수. `passed`, `win_prob`, `reason` 또는 `null` |
| `price` | 필수. `action`, `entryPrice`, `chaseLimit`, `stopPrice`, `targetPrice`, `excludeCode`, `reason`, `win_prob` 또는 `null` |
| `state_summary` | 필수. 공개되는 상태 요약, 1~500자 |
| `reason` | 공개되는 근거, 1~500자. 생략하면 응답의 `reason`을 쓴다. 이전 형식의 응답이 있으면 필수 |
| `state` | 판정에 넣은 원시 상태 전체. 비공개로 저장한다. `stock.code`가 `code`와 같아야 한다. 생략하거나 `null`이면 통과할 판정도 `state_missing`으로 탈락한다. 다른 사유로 이미 탈락했으면 `state_missing`을 덧붙이지 않는다 |
| `judged_at` | 필수. ISO 8601 datetime. offset 생략 시 KST. 서버보다 5분 넘게 미래이면 거부 |
| `expires_at` | `universe`이면 필수. 판정이 만료되는 시각. 형식은 `judged_at`과 같고 `judged_at`보다 뒤여야 한다 |
| `input_hash` | `universe`이면 필수. `targets`에서 받은 값. 소문자 16진수 64자 |
| `model`, `prompt_version` | 필수. 1~100자. 공개하지 않는다 |

`filter`와 `price`는 LLM 응답 원문이다. JSON이 아닌 응답은 `null`로 보낸다. 값이 틀리면(예: 문자열 승률) 422가 아니라 탈락으로 저장한다. 두 응답의 `reason`은 최대 500자이며, 다른 문자열 값은 최대 100자다. [이전 형식](./llm-judgments.md#이전-형식)의 필드도 받지만 두 형식을 한 응답에 섞으면 422다.

본문 전체는 `state`를 포함해 256KB 이하여야 한다. `state`에는 [허용한 필드](./llm-judgments.md#금지-필드-검사)만 넣을 수 있다.

성공 시 `201`. 탈락도 201이므로 `passed`를 확인한다. `prices`는 탈락해도 세 가격의 순서가 맞으면 준다.

```json
{
  "status": "stored", "id": "req-1", "code": "005930", "duplicate": false,
  "received_at": "2026-12-30T10:05:03+09:00", "history_count": 1,
  "passed": false, "reject_reasons": ["rr_insufficient"],
  "prices": {"entry": 10000, "stop": 9600, "target": 10100, "chaseLimit": 10100}
}
```

같은 `id`와 같은 본문을 다시 보내면 최초 결과를 `duplicate: true`로 돌려준다. `state`도 비교 대상이다. JSON 타입까지 비교하므로 `1`과 `true`, `1`과 `1.0`은 다른 본문이다.

| 상태 | 본문 | 원인 |
|---|---|---|
| 401 | `{"error":"unauthorized"}` | 토큰 없음 또는 불일치 |
| 403 | `{"error":"scope_forbidden"}` | 서비스 권한 부족 |
| 409 | `{"error":"judgment_conflict"}` | 같은 `id`로 다른 본문을 보냄 |
| 413 | `{"error":"payload_too_large"}` | 본문이 256KB 초과 |
| 422 | `{"detail":[...]}` | 스키마 위반 |
| 422 | `{"error":"forbidden_public_text"}` | [공개 금지 문구](#공개-금지-문구)가 있음 |
| 422 | `{"error":"invalid_state"}` | `state`가 빈 객체이거나, 허용하지 않은 필드나 JSON으로 저장할 수 없는 값이 있음 |
| 422 | `{"error":"state_code_mismatch"}` | `state.stock.code`가 없거나 `code`와 다름 |
| 422 | `{"error":"state_summary_required"}` | `state_summary`가 없음 |
| 422 | `{"error":"reason_required"}` | 이전 형식의 응답인데 최상위 `reason`이 없음 |
| 422 | `{"error":"judged_at_in_future"}` | 판정 시각이 미래 |
| 503 | `{"error":"muse_ingest_not_configured"}` | 서버에 토큰 없음 |
| 503 | `{"error":"llm_judgments_malformed"}` | 저장 파일 손상. 덮어쓰지 않는다 |

### 공개 금지 문구

판정 근거, 추천 이유, 최종 값의 `reason`처럼 공개하는 모든 문장에 같은 검사를 쓴다. 시황 본문(`/api/muse-market`)은 검사하지 않는다.

| 종류 | 거절하는 예 |
|---|---|
| 보유 정보 | "현재 100주 갖고 있어", "현재 100주 매수한 상태", "내 매수가는 71,200원이다" |
| 투표 수 | "24인 중 15인이 매수 의견", "찬성은 총 15명", "판정단 매수 15 · 중립 5" |
| 2차 목표가 | "2차 목표가 12,500원", "2차 목표가 +10%", "두 번째 목표가는 1만2천원", "target2 12500" |
| 2차 목표에 이어 적은 금액 | "2차 목표 12,500원", "Target 2 12,500원", "1차 목표 12,000원, 2차 12,500원" |

"1차·2차 목표가 같아 한 번에 매도"처럼 2차 목표가가 같거나 없다고만 적고 글 전체에 다른 숫자나 가격 단위가 없으면 받는다. "2차 목표까지 10거래일", "2차 목표에서 50% 매도"처럼 "목표가"라고 쓰지 않고 금액도 잇지 않은 문장은 받는다.

문장 검사는 `state`를 제외한 모든 문자열에 적용한다. "외국인 보유율" 같은 시장 지표와 "외국인이 100만 주를 샀다"처럼 외국인·기관 등이 주체인 매매는 허용한다. 주체와 수량 사이에 다른 내용이 끼면 막을 수 있다.

## POST /api/llm-judgments/batch

본문은 `{"judgments": [...]}`이고 항목은 1~100건이다. 각 항목은 단건 전송과 같은 형식이며 같은 검사를 거친다. 항목마다 따로 저장하므로 틀린 항목이 있어도 나머지는 저장된다. 필터 제외와 가격 `skip`도 저장한다. 본문 전체는 1MB, 항목 하나는 256KB 이하여야 한다.

처리했으면 항목이 모두 실패해도 200이다. 거래일 달력 범위보다 오래된 판정이나 SQLite 정수 범위를 넘는 목표가는 해당 항목만 거절한다. `status`와 항목별 결과를 확인한다.

```json
{
  "status": "partial", "stored_count": 1, "duplicate_count": 0, "failed_count": 1,
  "results": [
    {"index": 0, "status": "stored", "id": "req-1", "code": "005930",
     "received_at": "2026-12-30T10:05:03+09:00", "history_count": 1,
     "passed": false, "reject_reasons": ["price_skip"], "prices": null},
    {"index": 1, "status": "rejected", "id": "req-2", "code": "000660", "error": "forbidden_public_text"}
  ]
}
```

| 항목 `status` | 의미 | 다시 보내기 |
|---|---|---|
| `stored` | 저장함. 탈락도 포함하므로 `passed`를 확인한다 | 불필요 |
| `duplicate` | 같은 `id`와 본문이 이미 있어 최초 결과를 돌려줌 | 불필요 |
| `conflict` | 같은 `id`로 다른 본문을 보냄(`judgment_conflict`) | 새 `id`로 |
| `rejected` | 항목이 틀림. `error`는 단건의 422 코드, `payload_too_large`, `invalid_judgment`(스키마 위반, 보통 `detail` 포함) 중 하나 | 고친 뒤 |
| `failed` | 서버가 저장하지 못함(`llm_judgments_malformed`, `storage_failed`) | 원인을 해결한 뒤 같은 `id`로 |

스키마 위반과 `payload_too_large` 항목에는 `id`와 `code`가 없으므로 `index`로 찾는다. 본문 형식이나 항목 수가 틀리면 요청 전체가 422이고, 1MB를 넘으면 413이다. 인증 오류는 단건과 같다.

## GET /api/llm-judgments/summary

쿼리 `codes`는 쉼표로 구분한 종목 코드 1~500개다. 형식이나 개수가 틀리면 422 `{"error":"invalid_codes"}`이다. 요청한 순서로 주고 중복은 합친다.

```json
{
  "judgments": [{"code": "005930", "status": "valid", "confidence": 72, "price_confidence": 64,
                 "entry": 70000, "stop": 67000, "target": 76000, "price_source": "final",
                 "judged_at": "2026-12-30T10:05:00+09:00", "expires_at": "2026-12-30T15:30:00+09:00"}],
  "unavailable": []
}
```

요약과 상세의 `representative`는 종목별 최종 값을 쓴다. 대표 판정이 없어도 추천이나 외부 서비스의 수정으로 최종 값이 생길 수 있다. `confidence`는 최종 신뢰도다. `price_confidence`는 가격 판정의 승률이며 판정이 계산한 가격이 아니면 `null`이다. `entry`, `stop`, `target`은 탈락하거나 만료돼도 주므로 `status`와 함께 판단한다. 세 가격은 항상 같은 곳의 값이며 어디서 왔는지는 `price_source`에 있다. 이력 파일이 손상된 종목은 `judgments`에서 빠지고 `unavailable`에 들어간다.

| `price_source` | 가격을 계산한 곳. 위에서부터 먼저 있는 것을 쓴다 |
|---|---|
| `final` | 종목별 최종 값(LLM 판정, 새 추천, 외부 서비스의 수정) |
| `recommendation` | 저장된 최신 AI 추천 |
| `strategy` | 전략 신호의 매매 계획 |
| `screener` | 스크리너의 매매 계획 |
| `null` | 세 가격을 모두 계산한 곳이 없음 |

| `status` | 의미 |
|---|---|
| `pending` | 대표 판정과 최종 값이 모두 없음 |
| `delayed` | 최종 값이 만료됐고 대표 판정 뒤 2거래일 이상 지남 |
| `expired` | 최종 값이 [만료](#만료)됨 |
| `excluded` | 필터가 제외했거나 필터 승률이 기준 미만. 최종 값만 탈락한 경우도 포함 |
| `skip` | 가격 응답이 `skip`이거나, 가격 승률 또는 손익비가 기준 미만 |
| `invalid` | 응답 형식이나 가격 규칙이 틀렸거나 `state`가 없음 |
| `valid` | 최종 값이 통과했고 만료되지 않음. 가격이 없을 수도 있음 |

### 만료

아래 중 하나라도 해당하면 만료다. 전략 등 다른 출처의 판정에도 같은 규칙을 쓴다. 만료돼도 가격은 계속 보여 준다.

- `expires_at`이 지났다.
- 판정일의 다음 거래일 08:10 KST에 도달했다. `expires_at`이 더 늦거나 없어도 마찬가지다.
- 현재가가 판정 때보다 2% 이상 움직였다. `price_move_2pct`와 같은 가격을 비교한다. 판정 이후 시세를 확인할 수 없으면 가격 변동으로 만료시키지 않는다.
- 판정에 사용한 `state`에 없던 뉴스나 공시를 감지했다. 제목과 발행 시각을 함께 비교한다.

요약·상세·판정 대상, 종목과 AI 추천 조회에서 감지한 조기 만료 시각을 해당 판정 이력에 저장한다. 시세가 돌아오거나 문서가 목록에서 빠져도 새 판정을 받기 전까지 만료가 유지된다. 최종 값이 해당 판정에서 파생됐으면(가격을 PATCH로 바꾼 경우 포함) 최종 값도 조기 만료된다. 다른 출처(Muse 추천 등)의 값은 판정 시각이 우연히 같아도 만료시키지 않는다.

### 공시 보류

차입·증자·채무보증·실적·관리종목 등 고중요 유형 공시가 판정 입력에 없으면 조기 만료와 함께
미검토 공시 전체 집합을 판정 이력에 저장한다(`held`). 정정·취소·철회 공시도 제외하지 않는다.
캐시에서 공시가 사라지거나 조회에 실패해도 보류는 풀리지 않으며, `targets` delta에
`disclosure_unreviewed` 사유로 남는다. 해제는 새 대표 판정이 저장되는 시점에 판단한다. 기존
미검토 집합과 현재 확인 가능한 고중요 공시의 합집합에서 새 판정 `state.stock.disclosures`에
실제로 포함된 공시만 빼고, 나머지는 새 판정에 승계한다. 입력 공시를 확인할 수 없으면 기존
보류를 유지한다. 보류가 남은 판정은 실행 가능한 최종 값으로 활성화되지 않는다. 요약은 판정 시각과 실제 만료 시각이 대표 판정과 같으면 전송된 `expires_at`을 주고 그 외에는 최종 값의 기한을 준다. 상세는 실제 적용되는 기한을 준다.

요약과 판정별 응답에는 메타데이터가 함께 있다. `input_price`·`input_as_of`는 판정 당시 입력 기준가,
`result_status`는 시간과 무관한 판정 결과, `has_data_error`·`expired`·`delayed`·`held`는 각각 독립된
유효 사실, `disclosure_status`는 공시 반영 여부(`reflected`·`unreviewed`·`unknown`),
`fundamentals_injected`는 재무 반영 사실이다. 과거 기준가는 최신 시세로 덮어쓰지 않는다.

홈, 후보, AI 추천이 이 응답으로 신뢰도, 상태, 가격 승률, 세 가격을 표시한다. 스크리너는 같은 요약을 `GET /api/judge-screen?view=list` 의 `llm` 으로 받는다. 응답에 사유가 없으므로 제외와 `skip` 사유는 종목 상세에서만 보여 준다.

## GET /api/llm-judgments/{ticker}

`status`(`ok` 또는 `empty`), `code`, `name`, `representative`, `judgments`를 준다.

대표 판정 없이 최종 값이나 출처의 가격만 있어도 `status`는 `ok`이고 `representative`가 있다. 같은 판정을 `judgments`에는 넣지 않는다.

| 필드 | 설명 |
|---|---|
| `status` | [summary](#get-apillm-judgmentssummary)와 같은 상태 |
| `confidence`, `price_confidence` | 최종 신뢰도와 가격 응답의 승률. 가격이 대표 판정과 다르면 가격 승률은 `null` |
| `reason` | 외부 서비스가 근거를 바꾸면 수정한 값. 대표 판정에서 서버 규칙으로 탈락했으면 "손익비 1.5 미만" 같은 탈락 사유, LLM이 거부했으면 LLM의 사유. |
| `prices`, `price_source` | 요약과 같은 가격과 출처. 가격이 대표 판정과 다르면 `chaseLimit`은 진입가다. 가격이 없으면 둘 다 `null` |
| `judged_at`, `expires_at` | 최종 값의 판정 시각과 실제 기한. 대표 판정은 전송한 기한, 다음 거래일 08:10 KST, 조기 만료 시각 중 가장 이른 시각을 적용한다 |

`judgments`에는 출처·전략·시간봉·매매 유형마다 `judged_at`이 가장 늦은 1건이 있다. `final`이 먼저이고 나머지는 최신순이다.

| 필드 | 설명 |
|---|---|
| `source`, `strategy`, `timeframe`, `style` | 판정을 구분하는 값 |
| `passed`, `reject_reasons` | 서버의 검증 결과와 [탈락 사유](./llm-judgments.md#검증-규칙) |
| `action`, `excludeCode`, `win_prob` | [최종 결과](./llm-judgments.md#검증-결과). 손익비 미달이면 LLM이 진입을 골랐어도 `skip`, `rr_insufficient`다 |
| `prices` | 호가 단위로 보정한 가격. 탈락했거나 [만료](#만료)돼도 주고, 쓸 수 있는 가격이 없으면 `null` |
| `reason`, `state_summary` | 보낸 값. `reason`이 없으면 최종 결과의 근거. 2차 목표가 등 금지 문구가 있는 항목은 기존 이력이라도 전체를 `null`로 준다 |
| `judged_at` | 보낸 값 |

승률과 진입 판단을 저장하지 않던 이전 이력은 원문에서 `win_prob`, `action`, `excludeCode`, `reason`을 복원해 보여 준다. 원장은 고치지 않으며, 통과 여부와 탈락 사유, 가격은 수신 시점의 결과를 유지한다.

`state`, 두 응답의 원문, `model`, `prompt_version`은 공개하지 않는다.

### 상세 계약 (`?view=detail`)

`GET /api/llm-judgments/{ticker}?view=detail`은 대표 판정 원본과 최종 값을 분리해 준다.

| 필드 | 설명 |
|---|---|
| `representativeJudgment` | 대표 판정 원본. 입력 기준가·생성 시각·유효 사실·공시 반영·재무 반영 메타데이터 포함 |
| `finalValue` | 저장된 최종 값. `priceOrigin`(`llm`·`muse`·`patch`·`unknown`)과 대표 판정 연결 여부 `representativeLinked` 포함. 내부 판정 식별자는 공개하지 않는다 |
| `referencePlan` | 기존 공개 정책에서 허용된 대체 가격(추천·전략·스크리너). 대표 판정의 신뢰도·승률·입력가를 붙이지 않으며 `chaseLimit`을 만들지 않는다 |
| `judgments` | 전략별 판정 원본과 같은 메타데이터 |
| `disclosureObservation` | 공시 관측 상태(`ok`·`empty`·`partial`·`unavailable`)와 보류·만료·오류 사실 |
| `quoteSnapshot` | 단일 최신 시세. 아래 참고 |
| `validity` | 차단 > 데이터 오류 > 신규 공시 미검토 > 만료 우선순위로 합성한 상태와 `planEnabled` |

`GET /api/stocks/{code}?view=detail`도 같은 `quoteSnapshot`을 준다. 기준가·등락·`asOf`·세션·출처를
한 객체로 주며, 실제 관측 시각이 가장 새로운 후보를 고른다. 배치 생성 시각만 있는 가격과 등락 근거를
확인할 수 없는 값은 제공하지 않는다(실제 보합 `0.0`과 미제공 `null`을 구분한다). 시간외와 NXT는
수집하지 않으므로 `afterHours`·`nxt`는 항상 `null`(미제공)이다. 실시간 공시
`GET /api/stocks/{code}/analysis/disclosure`는 전체 문서를 관측·저장한 뒤 표시 문서(중요도·시각 순
5건)와 `observation`을 함께 주며 공유 캐시를 쓰지 않는다.

`GET /api/stocks/{code}?view=detail`은 서버 규칙 선별 찬반 근거 `bulls`·`bears`(각 방향 최대 3개)도
준다. 실제 조건 정의 80개·수급·저장 공시/뉴스·대표 판정 보류 사실만 입력으로 쓰며, 확인 불가
자료와 AI 생성 문장은 근거로 쓰지 않는다. 근거가 부족하면 배열이 짧아지고 문장을 만들지 않는다.
차트 조회(`analysis/chart`와 저장본 `snapshot`)는 실측 종가와 거래량을 최대 119봉(60일 화면 +
MA60 선행 59봉)까지 주며, 거래량 결측은 `null`(미제공)로 실제 `0`과 구분한다.

## 저장

기본 모드에서 비공개 원장은 SQLite에 저장하고 `<MUSE_DATA_DIR>/llm_judgments/<종목코드>.json`에도 함께 기록한다. 받은 원문, 입력 상태, 그 시점의 검증 결과를 한 건으로 저장한다. `MUSE_DATA_DIR`이 없으면 `SIGNAL_API_DATA_DIR`을 쓴다. 판정마다 상태 전체가 쌓이므로 파일 크기를 주기적으로 확인한다.

`llm_judgments/latest/<종목코드>.json`은 `summary`와 `targets`가 이력 대신 읽는 대표 판정 색인이다. 이력을 저장할 때 함께 갱신한다. 색인이 없거나 이력과 맞지 않으면 이력에서 다시 만드므로 지워도 된다.

batch로 새 판정을 저장하면 그 종목에서 30거래일이 지난 `universe` 판정을 지운다. 시간봉·매매 유형별 최신본, 다른 `source`의 이력, 같은 요청에서 받은 판정은 오래돼도 남긴다. 지운 판정과 같은 `id`를 다시 보내면 새 판정으로 저장한다. 단건 전송은 정리하지 않는다.

더 판정하지 않는 종목까지 정리하려면 아래 명령을 쓴다. 지운 판정은 복구할 수 없으므로 먼저 dry-run 결과를 확인한다.

```bash
# 저장소 루트에서 서버와 같은 데이터 디렉터리를 지정해 실행한다
export SIGNAL_API_DATA_DIR="$PWD/data"   # 서버가 MUSE_DATA_DIR 을 쓰면 그 값도 지정
cd signal-api
../.venv/bin/python prune_llm_judgments.py           # dry-run. 지울 건수만 출력
../.venv/bin/python prune_llm_judgments.py --apply   # 실제 삭제
```

손상된 파일은 건너뛰고 나머지를 처리한 뒤 오류로 끝난다.

## 다른 공개 API의 가격

수식으로 계산한 진입·손절·목표 가격은 공개하지 않는다. 아래 응답은 저장 파일의 복사본에서 가격을 `null`로 바꾸고 가격이 든 문장을 뺀다. 저장 파일, 주문, 원장은 원래 값을 유지한다.

- `/api/signals`, `/api/signals/{ticker}`
- `/api/judge-screen`
- `/api/muse-results`는 이 가공 뒤 [유효한 최종 가격](./muse-results-api.md#get-apimuse-results)을 채운다
- `/api/plan-performance`, `/api/plan-judgments`
- `/api/performance`

`GET /api/plan-candidates`는 계획 판정의 입력이라 가격을 그대로 주며, 읽기 권한이 있는 토큰이 필요하다.
