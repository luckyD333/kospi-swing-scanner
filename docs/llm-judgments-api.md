# LLM 필터·가격 판정 API

원시 상태를 내주고, LLM이 낸 필터·가격 판정을 받아 검증·저장하고, 종목 상세에 공개한다. 판정 규칙은 [llm-judgments.md](./llm-judgments.md), 호출 절차는 [llm-agent.md](./llm-agent.md)를 따른다. 판정은 기록과 표시에만 쓴다. 주문, 8계좌 모의매매, [계획 판정](./plan-judgments-api.md)에는 반영하지 않는다.

| 메서드 | 경로 | 인증 | 용도 |
|---|---|---|---|
| `GET` | `/api/llm-state/{ticker}` | `X-Muse-Token` | 판정에 넣을 원시 상태 |
| `POST` | `/api/llm-judgments` | `X-Muse-Token` | 판정 1건 저장 |
| `GET` | `/api/llm-judgments/{ticker}` | 없음 | 종목의 최신 판정(공개 필드) |

토큰은 [muse-results](./muse-results-api.md#서버-설정)와 같은 `MUSE_INGEST_TOKEN`이다.

## GET /api/llm-state/{ticker}

`build_state`의 결과를 그대로 준다. 배치가 저장한 파일만 읽고 외부를 호출하지 않는다. 읽지 못한 항목은 `missing`에 사유와 함께 남으므로, 처음 보는 종목 코드도 200이다.

쿼리 `timeframe`은 `1D`(기본값) 또는 `10m`이다. 다른 값은 422 `{"error":"invalid_timeframe"}`이다.

| 환경변수 | 기본값 | 설명 |
|---|---|---|
| `SIGNAL_API_DATA_DIR` | `data` | `judge_screen.json` 등이 있는 디렉터리 |
| `SIGNAL_API_CACHE_ROOT` | `SIGNAL_API_DATA_DIR` 옆의 `.cache` | 일봉과 1분봉 캐시. signal-api 실행 계정에 읽기 권한이 필요하다 |

## POST /api/llm-judgments

정의되지 않은 필드는 `filter`와 `price` 안에서도 거부한다. 보유 정보와 투표 필드가 여기서 걸린다. `filter.passed`는 LLM의 판단으로 저장할 뿐이다. 최종 통과 여부는 서버가 `validate_judgment`로 정하며 보낼 수 없다.

| 필드 | 제약 |
|---|---|
| `id` | 필수. 요청 식별자, 1~100자. 종목마다 한 번만 저장한다 |
| `code` | 필수. 영숫자 6자리 |
| `name` | 종목명. 다른 출처에 없는 종목의 상세 제목에 쓴다 |
| `source` | 필수. `final`(최종 추천), `strategy`(전략 신호), `screener`(스크리너) |
| `strategy`, `timeframe` | `source`가 `strategy`이면 필수. `timeframe`은 `1D`, `1W`, `1h`, `10m` 같은 형식 |
| `style` | 필수. `swing` 또는 `day` |
| `filter` | 필수. `passed`, `win_prob`, `reason` 또는 `null` |
| `price` | 필수. `action`, `entryPrice`, `chaseLimit`, `stopPrice`, `targetPrice`, `excludeCode`, `reason`, `win_prob` 또는 `null` |
| `state_summary` | 필수. 공개되는 상태 요약, 1~500자 |
| `reason` | 공개되는 근거, 1~500자. 생략하면 응답의 `reason`을 쓴다. 이전 형식의 응답이 있으면 필수 |
| `state` | 판정에 넣은 원시 상태 전체. 비공개로 저장한다. `stock.code`가 `code`와 같아야 한다. 생략하거나 `null`이면 통과할 판정도 `state_missing`으로 탈락한다. 다른 사유로 이미 탈락했으면 `state_missing`을 덧붙이지 않는다 |
| `judged_at` | 필수. ISO 8601 datetime. offset 생략 시 KST. 서버보다 5분 넘게 미래이면 거부 |
| `model`, `prompt_version` | 필수. 1~100자. 공개하지 않는다 |

`filter`와 `price`는 LLM 응답 원문이다. JSON이 아닌 응답은 `null`로 보낸다. 값이 틀리면(예: 문자열 승률) 422가 아니라 탈락으로 저장한다. 두 응답의 `reason`은 최대 500자이며, 다른 문자열 값은 최대 100자다. [이전 형식](./llm-judgments.md#이전-형식)의 필드도 받지만 두 형식을 한 응답에 섞으면 422다.

본문 전체는 `state`를 포함해 256KB 이하여야 한다. `state`에는 [허용한 필드](./llm-judgments.md#금지-필드-검사)만 넣을 수 있다.

성공 시 `201`. 탈락도 201이므로 `passed`를 확인한다.

```json
{
  "status": "stored", "id": "req-1", "code": "005930", "duplicate": false,
  "received_at": "2026-12-30T10:05:03+09:00", "history_count": 1,
  "passed": false, "reject_reasons": ["rr_insufficient"], "prices": null
}
```

같은 `id`와 같은 본문을 다시 보내면 최초 결과를 `duplicate: true`로 돌려준다. `state`도 비교 대상이다.

| 상태 | 본문 | 원인 |
|---|---|---|
| 401 | `{"error":"unauthorized"}` | 토큰 없음 또는 불일치 |
| 409 | `{"error":"judgment_conflict"}` | 같은 `id`로 다른 본문을 보냄 |
| 413 | `{"error":"payload_too_large"}` | 본문이 256KB 초과 |
| 422 | `{"detail":[...]}` | 스키마 위반 |
| 422 | `{"error":"forbidden_public_text"}` | 문장에 보유 정보나 투표 수가 있음. "현재 100주 갖고 있어", "현재 100주 매수한 상태", "24인 중 15인이 매수 의견", "찬성은 총 15명" 같은 문장도 해당한다 |
| 422 | `{"error":"invalid_state"}` | `state`가 빈 객체이거나, 허용하지 않은 필드나 JSON으로 저장할 수 없는 값이 있음 |
| 422 | `{"error":"state_code_mismatch"}` | `state.stock.code`가 없거나 `code`와 다름 |
| 422 | `{"error":"state_summary_required"}` | `state_summary`가 없음 |
| 422 | `{"error":"reason_required"}` | 이전 형식의 응답인데 최상위 `reason`이 없음 |
| 422 | `{"error":"judged_at_in_future"}` | 판정 시각이 미래 |
| 503 | `{"error":"muse_ingest_not_configured"}` | 서버에 토큰 없음 |
| 503 | `{"error":"llm_judgments_malformed"}` | 저장 파일 손상. 덮어쓰지 않는다 |

문장 검사는 `state`를 제외한 모든 문자열에 적용한다. "외국인 보유율" 같은 시장 지표와 "외국인이 100만 주를 샀다"처럼 외국인·기관 등이 주체인 매매는 허용한다. 주체와 수량 사이에 다른 내용이 끼면 막을 수 있다.

## GET /api/llm-judgments/{ticker}

`status`(`ok` 또는 `empty`), `code`, `name`, `judgments`를 준다. `judgments`에는 출처·전략·시간봉·매매 유형마다 `judged_at`이 가장 늦은 1건이 있다. `final`이 먼저이고 나머지는 최신순이다.

| 필드 | 설명 |
|---|---|
| `source`, `strategy`, `timeframe`, `style` | 판정을 구분하는 값 |
| `passed`, `reject_reasons` | 서버의 검증 결과와 [탈락 사유](./llm-judgments.md#검증-규칙) |
| `action`, `excludeCode`, `win_prob` | [최종 결과](./llm-judgments.md#검증-결과). 손익비 미달이면 LLM이 진입을 골랐어도 `skip`, `rr_insufficient`다 |
| `prices` | 호가 단위로 보정한 가격. 탈락이면 `null` |
| `reason` | 보낸 `reason`. 없으면 최종 결과의 근거 |
| `state_summary`, `judged_at` | 보낸 값 |

승률과 진입 판단을 저장하지 않던 이전 이력은 원문에서 `win_prob`, `action`, `excludeCode`, `reason`을 복원해 보여 준다. 원장은 고치지 않으며, 통과 여부와 탈락 사유, 가격은 수신 시점의 결과를 유지한다.

`state`, 두 응답의 원문, `model`, `prompt_version`은 공개하지 않는다.

## 저장

`<MUSE_DATA_DIR>/llm_judgments/<종목코드>.json`이 비공개 원장이다. 받은 원문, 입력 상태, 그 시점의 검증 결과를 한 건으로 저장한다. `MUSE_DATA_DIR`이 없으면 `SIGNAL_API_DATA_DIR`을 쓴다. 이력은 자동으로 지우지 않는다. 판정마다 상태 전체가 쌓이므로 파일 크기를 주기적으로 확인한다.
