# LLM shadow 판정 API

스크리너 매매 계획을 Muse가 읽고 **승인·축소·거부**로 판정해 보내면 저장하고 화면에 표시한다. 판정은 비교용 기록(shadow)이다. 주문, 8계좌 모의매매, `trade_allowed`, 계획 원장의 체결·청산에는 반영하지 않는다.

| 메서드 | 경로 | 인증 | 용도 |
|---|---|---|---|
| `GET` | `/api/plan-candidates` | `X-Sig-Bora-Token` | 판정할 계획 후보와 `input_hash` |
| `POST` | `/api/plan-judgments` | `X-Sig-Bora-Token` | 판정 저장 |
| `GET` | `/api/plan-judgments` | 없음 | 저장된 판정 조회 |

공용 토큰(`SIG_BORA_INGEST_TOKEN`)이나 [서비스 토큰](./external-service-api.md)을 `X-Sig-Bora-Token` 또는 `Authorization: Bearer`로 보낸다. 서비스 토큰은 조회에 읽기 권한, 전송에 쓰기 권한이 필요하다. 후보에는 공개하지 않는 계획 가격이 들어 있으므로 조회에도 토큰이 필요하다. **Muse cron은 후보를 조회할 때도 인증 헤더를 보내야 한다.** 헤더가 없으면 401을 받아 그날 판정을 만들 수 없다.

```
data/judge_history/YYYY-MM-DD.json ─→ GET /api/plan-candidates ─→ Muse 판정
                 │                                                   │
                 └→ data/plan_ledger.json          POST /api/plan-judgments
                          │                                          │
                          │              <MUSE_DATA_DIR>/plan_judgments/YYYY-MM-DD.json
                          └──── 신호일 + 종목 + input_hash ───────────┤
                                      │                              └→ 스크리너·종목 상세
                                      └→ GET /api/plan-performance (판정별 성과)
```

`GET /api/judge-screen`에도 계획과 `block_reasons`가 있지만 판정 입력으로 쓰지 않는다. 장중 배치가 덮어써 원장의 계획과 달라질 수 있고, 투표 집계가 섞여 있으며, 날짜 키가 없다. 그 응답의 `input_hash`는 화면이 판정과 계획을 맞춰 보는 용도다.

## 판정 절차

1. 평일 16:10 마감 배치가 시작된 뒤 `X-Sig-Bora-Token` 헤더를 붙여 `GET /api/plan-candidates`를 조회한다. `date`가 오늘이 아니면 아직 마감본이 없는 것이므로 몇 분 뒤 다시 조회한다. 휴장일에는 바뀌지 않는다.
2. `candidates`의 각 종목을 판정한다. `plan.trade_allowed`가 `false`인 종목도 들어 있다. 판정해도 되지만 승인이 매매 차단을 풀지는 않는다.
3. 종목마다 `decision`과 `reason`을 정하고, 후보의 `code`와 `input_hash`를 그대로 붙인다.
4. `deadline`(다음 거래일 09:00 KST) 전에 `POST /api/plan-judgments`로 보낸다. 그 뒤에는 체결일 시세를 본 판정이 섞일 수 있어 받지 않는다.
5. 422에 `codes`가 있으면 해당 종목을 고쳐 **전체를 다시** 보낸다. 요청은 전부 저장되거나 전혀 저장되지 않는다.
6. `input_hash_mismatch`는 마감본이 다시 만들어졌다는 뜻이다. 그날 원장을 정산한 뒤에는 마감본이 바뀌지 않는다. 해시만 바꾸지 말고 1번부터 다시 판정한다.

### 판정 규칙

| `decision` | 뜻 |
|---|---|
| `approve` | 계획대로 진입해도 된다 |
| `reduce` | 진입하되 비중을 줄인다. 얼마나 줄일지는 보내지 않는다 |
| `reject` | 진입하지 않는다 |

- **새 가격을 만들지 않는다.** 진입가·손절가·목표가를 새로 제안하거나 고치지 않는다. 계획이 마음에 들지 않으면 `reduce`나 `reject`로 답한다. 가격 필드를 보내면 422로 거부한다. `reason` 문장 속의 가격은 서버가 검사하지 않으므로 Muse가 지켜야 한다.
- 세 값 말고 다른 판정은 없다. 판단할 수 없으면 그 종목을 빼고 보낸다. 원장에서는 무판정으로 집계된다.
- **`reason`에 보유 정보를 쓰지 않는다.** 평단, 계좌, 잔고, 보유 여부, 매수 수량이 해당한다. 실제 보유 상태를 판정 입력으로도 쓰지 않는다. 외국인 보유율 같은 시장 지표는 쓸 수 있다.
- **`reason`에 투표 수를 쓰지 않는다.** "매수 15명", "찬성 4/6" 같은 표현이 해당한다.
- 비중을 줄이는 이유는 "수량" 대신 "비중"으로 쓴다. "매수 수량"은 보유 정보로 걸린다.
- 공개되는 문장이다. 500자 안에서 완결된 문장으로 쓴다.

## GET /api/plan-candidates

```bash
curl https://sigbora.com/api/plan-candidates -H "X-Sig-Bora-Token: <YOUR_TOKEN>"
```

토큰이 없거나 틀리면 401 `{"error":"unauthorized"}`, 서버에 토큰이 없으면 503 `{"error":"muse_ingest_not_configured"}`이다. 토큰은 환경변수나 비공개 파일에서 읽고 로그에 남기지 않는다.

| 쿼리 | 설명 |
|---|---|
| `date` | `YYYY-MM-DD`. 생략하면 가장 최근 마감본 |

| 필드 | 설명 |
|---|---|
| `status` | `ok` \| `empty`(마감본 없음) |
| `date` | 마감본 거래일. 판정을 보낼 때 그대로 쓴다 |
| `generated_at` | 마감본 생성 시각 |
| `deadline` | 판정 접수 마감. 다음 거래일 09:00 KST |
| `candidates` | 계획이 있고 `base_date`가 `date`와 같은 종목. 원장 등록 조건과 같다 |

후보 필드는 `code`, `name`, `market`, `base_date`, `price`, `pct_change`, `score`, `verdict`, `stage`, `stage_name`, `stage_sub`, `matched`, `unknown`, `plan`, `checklist`, `supports`, `resistances`, `breakout_line`, `exclusions`, `missing_inputs`, `input_hash`다. `input_hash` 외에는 [judge-screen의 stocks 항목](./judge-screen-api.md#stocks-항목)과 뜻이 같다. `matched`의 조건 이름은 `/api/judge-screen`의 `algorithms`에서 찾는다. 투표 집계와 개별 판정(`votes24`, `masters`, `judges`)은 넣지 않는다.

진행 중인 계획이 이미 있는 종목은 원장이 새 계획을 등록하지 않는다([중복 규칙](./plan-ledger.md#3-원장-규칙)). 그런 종목의 판정은 저장되고 화면에도 나오지만 성과 집계에는 들어가지 않는다.

### input_hash

**후보의 `input_hash`를 그대로 복사해 보내면 된다.** 직접 계산해 확인하려면 다음 순서를 따른다.

1. 후보에서 `code`, `base_date`, `score`, `verdict`, `stage`, `stage_sub`, `plan`만 남긴다. `plan`은 안의 필드를 모두 넣고, 값이 `null`인 필드도 남긴다.
2. 모든 단계의 키를 정렬하고, 공백 없이(구분자 `,`와 `:`), 비ASCII 문자를 이스케이프하지 않은 JSON으로 만든다.
3. UTF-8 바이트의 SHA-256을 소문자 16진수 64자로 적는다.

```python
import hashlib, json

FIELDS = ("code", "base_date", "score", "verdict", "stage", "stage_sub", "plan")

def input_hash(candidate: dict) -> str:
    body = {k: candidate.get(k) for k in FIELDS}
    text = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
```

나머지 후보 필드는 판정에 참고할 수 있지만 해시에는 넣지 않는다. `price`와 `pct_change`는 장중에 계속 바뀌고, `matched`와 `unknown`에는 현재가로 계산한 PER·PBR·시가총액 조건이 섞여 있으며, `missing_inputs`는 조회 실패에 따라 달라진다. 이 값들을 넣으면 같은 계획인데도 해시가 달라진다.

JavaScript는 `2.0`을 `2`로 바꿔 쓰므로 다시 계산하면 값이 달라진다. 이때는 받은 값을 복사한다. 뉴스 등 후보에 없는 자료를 추가로 참고했더라도 해시에는 넣지 않는다. 그 차이는 `prompt_version`으로 구분한다.

## POST /api/plan-judgments

정의되지 않은 필드는 거부하고 형 변환을 하지 않는다. 본문은 256KB 이하여야 한다. 넘으면 종목을 나눠 여러 번 보낸다.

| 필드 | 제약 |
|---|---|
| `date` | 필수. 후보의 `date` |
| `judgments` | 필수. 1~500개, `code` 중복 불가 |

`judgments` 항목은 모두 필수다.

| 필드 | 제약 |
|---|---|
| `code` | 영숫자 6자리. 후보에 있는 종목 |
| `decision` | `approve` \| `reduce` \| `reject` |
| `reason` | 1~500자, 공백만은 불가 |
| `judged_at` | ISO 8601 datetime. offset 생략 시 KST. 서버보다 5분 넘게 미래이면 거부 |
| `model` | 판정한 모델 이름, 1~100자 |
| `prompt_version` | 프롬프트 버전, 1~100자. 프롬프트나 입력 자료를 바꾸면 값을 올린다 |
| `input_hash` | 후보의 `input_hash` |

```bash
curl -X POST https://sigbora.com/api/plan-judgments \
  -H "Content-Type: application/json" \
  -H "X-Sig-Bora-Token: <YOUR_TOKEN>" \
  -d '{
    "date": "2026-12-28",
    "judgments": [{
      "code": "005930",
      "decision": "reduce",
      "reason": "돌파는 유효하지만 가까운 저항이 있어 비중을 줄이는 편이 낫습니다.",
      "judged_at": "2026-12-28T16:40:00+09:00",
      "model": "<MODEL_NAME>",
      "prompt_version": "plan-v1",
      "input_hash": "<후보의 input_hash>"
    }]
  }'
```

성공 시 `201`:

```json
{
  "status": "stored",
  "date": "2026-12-28",
  "received_at": "2026-12-28T16:40:03.120000+09:00",
  "stored_count": 1,
  "duplicate_count": 0,
  "history_count": 1
}
```

- `code`, `judged_at`, `model`, `prompt_version`, `input_hash`가 판정 키다. 키와 `decision`, `reason`이 모두 같은 재전송은 최초 저장본을 유지하고 `duplicate_count`로 센다. 응답을 받지 못했으면 같은 본문을 다시 보내면 된다.
- 키는 같은데 `decision`이나 `reason`이 다르면 409 `judgment_conflict`로 요청 전체를 거부하고 저장본을 바꾸지 않는다.
- 판정을 바꾸려면 새 `judged_at`으로 보낸다. 이전 판정은 이력에 남고 `judged_at`이 가장 늦은 판정을 화면과 성과 비교에 쓴다.

### 오류

| 상태 | 본문 | 원인과 조치 |
|---|---|---|
| 401 | `{"error":"unauthorized"}` | 토큰 없음 또는 불일치 |
| 409 | `{"error":"judgment_conflict","codes":[...]}` | 같은 판정 키로 다른 내용을 보냄. 정정이면 새 `judged_at`으로 전체를 다시 전송 |
| 413 | `{"error":"payload_too_large"}` | 본문이 256KB 초과. 나눠서 전송 |
| 422 | `{"detail":[...]}` | 스키마 위반. 가격 필드 등 정의되지 않은 필드 포함 |
| 422 | `{"error":"forbidden_public_text","codes":[...]}` | [공개 금지 문구](./llm-judgments-api.md#공개-금지-문구)가 있음. `reason`을 고쳐 재전송 |
| 422 | `{"error":"judged_at_in_future","codes":[...]}` | 판정 시각이 미래 |
| 422 | `{"error":"candidates_not_found"}` | 그 날짜의 마감본이 없음 |
| 422 | `{"error":"judgment_window_closed"}` | 다음 거래일 09:00이 지남. 재전송하지 않는다 |
| 422 | `{"error":"outside_plan_candidates","codes":[...]}` | 후보에 없는 종목 |
| 422 | `{"error":"input_hash_mismatch","codes":[...]}` | 다른 입력을 보고 한 판정. 후보를 다시 받아 판정 |
| 503 | `{"error":"muse_ingest_not_configured"}` | 서버에 `SIG_BORA_INGEST_TOKEN` 없음 |
| 503 | `{"error":"judge_history_malformed"}` | 마감본 손상 |
| 503 | `{"error":"plan_judgments_malformed"}` | 판정 파일 손상. 덮어쓰지 않으므로 복구한 뒤 재전송 |

## GET /api/plan-judgments

| 쿼리 | 설명 |
|---|---|
| `date` | `YYYY-MM-DD`. 생략하면 판정이 있는 가장 최근 날짜 |

| 필드 | 설명 |
|---|---|
| `status` | `ok` \| `empty` |
| `shadow` | 항상 `true`. 주문에 반영하지 않는다는 표시 |
| `date`, `dates` | 조회한 날짜, 판정이 있는 날짜 목록(최신순) |
| `judgments` | 종목별 마지막 판정. POST 필드에 `received_at`을 더한 형식. `reason`에서 진입·손절·목표 가격이 든 문장은 빠진다 |
| `history` | `date`를 지정했을 때만. 그날 받은 판정 전체, 수신순 |

모든 GET 응답에 `Cache-Control: no-cache`가 붙는다.

## 저장과 화면

- `<MUSE_DATA_DIR>/plan_judgments/YYYY-MM-DD.json`에 날짜별로 저장한다. `MUSE_DATA_DIR`이 없으면 `SIGNAL_API_DATA_DIR`을 쓴다. 자동으로 지우지 않는다.
- 스크리너의 규칙 계획 칸, 펼친 행, 종목 상세의 스크리너 구역에 판정과 근거를 표시하고 주문 미반영임을 적는다. 판정 날짜와 종목의 `base_date`, 종목 코드, `input_hash`가 모두 같고 계획이 있을 때만 표시한다. 해시에 현재가와 등락률이 없으므로 다음 거래일 장중 배치가 현재가를 바꿔도 전날 판정은 남는다. 악재 공시나 수급 갱신으로 차단 사유·점수·단계 같은 계획 값이 바뀌면 다른 계획으로 보고 표시하지 않는다. 판정이 없거나 조회에 실패하면 표시하지 않는다.

## 판정별 성과

`GET /api/plan-performance`가 응답 시점에 원장과 판정을 **신호일 + 종목 코드 + `input_hash`** 로 맞춰 승인·축소·거부·무판정 성과를 나눈다([필드](./plan-ledger.md#5-get-apiplan-performance)). 원장 배치는 판정 파일을 읽지 않으므로 판정이 정산보다 늦게 도착해도 된다.

- 거부한 계획도 원장은 계획대로 체결됐다고 보고 계산한다. 거부가 손실을 피했는지 비교하기 위해서다.
- 축소도 같은 비중으로 계산한다. 비중을 줄인 효과는 반영하지 않는다.
- 판정을 시작하기 전의 계획은 모두 무판정이다. 기간이 다르므로 무판정과 직접 비교하지 않는다.
- 거래 수가 적으면 차이가 우연일 수 있다. 프롬프트를 바꿨다면 `prompt_version`별로 나눠 봐야 하며, 이 집계는 API가 제공하지 않는다.
