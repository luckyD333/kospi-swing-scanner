# 외부 앱의 sigbora API 연동 안내

## 한 줄 요약

기존 공용 토큰 값을 그대로 쓰고 헤더 이름만 `X-Sig-Bora-Token`으로 바꾸면 모든 외부 연동 API를 쓸 수 있다.

## 바꿀 내용

| 항목 | 이전 | 지금 |
|---|---|---|
| 인증 헤더 | `X-Muse-Token` | `X-Sig-Bora-Token` |
| 토큰 값 | 기존 공용 토큰 | 그대로 |
| 종목별 가격, 추천, 뉴스 전송 | `/api/external/information` | 삭제. 아래 주소를 쓴다 |

- 이전 헤더로 보내면 401이다. `Authorization: Bearer <토큰>`으로 보내던 요청은 고치지 않아도 된다.
- 헤더 이름에는 밑줄(`_`)이 아니라 붙임표(`-`)를 쓴다. nginx가 밑줄이 든 헤더를 버린다.
- 앱에 토큰을 저장하는 환경변수 이름은 `SIG_BORA_INGEST_TOKEN`을 권한다. 토큰을 코드, 로그, 프롬프트에 남기지 않는다.

## 할 일별 주소

기본 주소는 `https://sigbora.com`이다.

| 할 일 | 주소 | 토큰 |
|---|---|---|
| 홈에 나오는 종목(전략 신호, AI 추천, 스크리너 70점 이상) 조회 | `GET /api/catalog`의 `items[].ticker` | 선택 |
| 종목 목록과 최종 값 조회 | `GET /api/stocks`, `GET /api/stocks/{code}` | 선택 |
| 신뢰도, 매매 계획 가격, 근거 수정 | `PATCH /api/stocks/{code}` | 필요 |
| 종목 뉴스 전송과 조회 | `POST`, `GET /api/stocks/{code}/news` | 필요 |
| 1분, 10분, 1시간, 일, 주봉 조회 | `GET /api/bars` | 필요 |
| 시황 전송 | [`POST /api/muse-market`](./muse-market-guide.md) | 필요 |
| 최종 추천 10종목 전송 | [`POST /api/muse-results`](./muse-results-api.md) | 필요 |
| 판정할 종목과 원시 상태 조회 | [`GET /api/llm-judgments/targets`, `GET /api/llm-state/{code}`](./llm-judgments-api.md) | 필요 |
| LLM 판정 전송 | [`POST /api/llm-judgments`, `/batch`](./llm-judgments-api.md) | 필요 |
| 매매 계획 후보 조회와 판정 전송 | [`GET /api/plan-candidates`, `POST /api/plan-judgments`](./plan-judgments-api.md) | 필요 |

주소에 남은 `muse`는 그대로 쓴다. 어느 앱이 보내도 되는 공용 주소다.

## 종목 최종 값 수정

종목마다 최종 값은 하나이고 모든 앱이 함께 쓴다. 마지막에 고친 값이 화면에 나온다.

1. 종목을 조회해 `final.version`을 확인한다.

   ```bash
   curl -sS https://sigbora.com/api/stocks/005930 -H "X-Sig-Bora-Token: $SIG_BORA_INGEST_TOKEN"
   ```

2. 조회한 버전과 고칠 항목만 보낸다.

   ```bash
   curl -sS -X PATCH https://sigbora.com/api/stocks/005930 \
     -H "X-Sig-Bora-Token: $SIG_BORA_INGEST_TOKEN" -H 'Content-Type: application/json' \
     -d '{"version": 3, "passed": true, "confidence": 75, "entry": 70000, "stop": 67000, "target": 76000, "reason": "거래량을 동반해 20일 고점을 넘었다"}'
   ```

3. 409가 오면 그사이 다른 앱이 고친 것이다. 응답의 `final`을 검토한 뒤 새 버전으로 다시 보낸다.

- 화면은 통과 여부와 관계없이 세 가격과 판정 결과를 함께 보여 준다. 탈락으로 판정해도 가격을 보낸다.
- 매매에는 `final.prices_valid`가 `true`일 때만 진입가, 손절가, 목표가를 쓴다.
- 손절가 < 진입가 < 목표가 순서를 지킨다.
- 처음 저장하거나 만료된 뒤에는 `passed`를 반드시 보낸다.
- 새 대표 LLM 판정이나 최신 최종 추천이 들어오면 최종 값이 그 내용으로 바뀐다. 가격 없는 판정이면 만료되지 않은 기존 가격은 남는다.

항목별 허용 값, 뉴스와 봉 조회의 요청 예시는 [외부 서비스 API](./external-service-api.md)에 있다.

## 보내지 않을 내용

보유 종목, 평단, 잔고, 투표 수, 2차 목표가는 공개하지 않는다. 시황 본문은 서버가 검사하지 않으므로 보내는 앱이 확인한다. 나머지 공개 문장에 이런 내용이 있으면 422 `forbidden_public_text`로 거절한다. [거절하는 문장의 예](./llm-judgments-api.md#공개-금지-문구)를 참고한다.

## 전환 확인

1. 헤더 이름을 바꾼 뒤 아래 요청이 200인지 확인한다. 401이면 헤더 이름과 토큰 값을 확인한다.

   ```bash
   curl -sS -o /dev/null -w '%{http_code}\n' https://sigbora.com/api/plan-candidates \
     -H "X-Sig-Bora-Token: $SIG_BORA_INGEST_TOKEN"
   ```

2. 다음 정기 전송의 응답이 성공인지 확인한다. 401이 난 전송은 저장되지 않았으므로 다시 보낸다.
