# 시황·뉴스 API

## POST /api/muse-market

`Content-Type: application/json`을 지정한다. 공용 토큰(`SIG_BORA_INGEST_TOKEN`)이나 [서비스 토큰](./external-service-api.md)을 `X-Sig-Bora-Token` 또는 `Authorization: Bearer`로 보낸다. 서비스 토큰에는 쓰기 권한이 필요하다.

[전송 예시](muse-market-guide.md)의 여섯 필드는 모두 필수다. 최상위와 뉴스 객체 모두 추가 필드를 거부한다.

| 필드 | 조건 |
| --- | --- |
| generated_at | 시각을 포함하고 +09:00으로 끝나는 ISO 8601 문자열. 소수 초는 최대 6자리까지 허용. 서버보다 5분 넘게 앞선 시각은 거부 |
| source | 공백 이외의 문자가 있는 앱 식별 문자열 |
| kind | premarket, intraday, close 중 하나 |
| title | 공백 이외의 문자가 있는 제목 문자열 |
| body_markdown | UTF-8 기준 최대 200KB(204,800 bytes)인 문자열 |
| news_items | title과 url이 각각 공백 이외의 문자를 포함하는 문자열인 객체 배열. 빈 배열 허용 |

서버는 Markdown을 원문 그대로 저장한다. 공개 화면에서는 HTML을 차단하고 링크를 검증해야 한다.

### 응답

| HTTP | 의미 |
| --- | --- |
| 200 | 처리 성공. 아래 응답의 status로 보관 여부 확인 |
| 400 | JSON 본문을 UTF-8로 디코딩할 수 없음 |
| 401 | 토큰 누락 또는 불일치 |
| 413 | 전체 JSON이 256KB(262,144 bytes)를 초과 |
| 422 | UTF-8 디코딩 후 JSON 구문 오류 또는 스키마 오류, 본문 상한 초과, 미래 시각 제한 위반 |
| 503 | 서버 토큰 미설정 또는 저장 파일 읽기·검증 실패. 손상 파일은 덮어쓰지 않는다 |

```json
{
  "status": "stored",
  "id": "fa3d96668e664a9285adba034c2c5662",
  "generated_at": "2026-12-29T09:00:00+09:00",
  "received_at": "2026-12-29T09:00:01+09:00",
  "history_count": 2,
  "duplicate_news": [{"title": "헤드라인 제목", "url": "https://example.org/news"}]
}
```

생성 시각 내림차순으로 정렬하며 동률이면 나중에 수신한 건이 앞선다.
생성 시각이 오늘(KST) 이전 날짜이면 저장하지 않고 `status=outside_history`로 응답하며 해당 ID는 이력에 남지 않는다. 보관 범위를 벗어난 전송은 원래 200으로 응답했으므로 상태 코드는 그대로다.

### 중복 판정

두 앱이 같은 뉴스를 번갈아 전송할 수 있어 source와 kind를 구분하지 않는다.
저장 직전 오늘(KST) 항목 중 최신 20건의 news_items에서 URL 또는 제목 하나라도 일치하면 이번 요청의 해당 객체를
입력 순서대로 duplicate_news에 기록한다. 두 조건이 모두 맞아도 입력 항목당 한 번만 기록한다.
양끝 공백만 제거해 비교하며 대소문자와 URL 쿼리는 유지한다. 같은 요청 안의 항목끼리는 비교하지 않는다.
오탐으로 내용이 사라지지 않도록 본문과 news_items는 보존하고 전송마다 새 ID를 부여한다.

## GET /api/muse-market

오늘(KST) 시황만 반환한다. 오늘 자료가 없으면 지난 자료로 대신하지 않고 `status=empty`다.
`?date=latest` 또는 오늘 날짜(`?date=YYYY-MM-DD`)는 오늘의 전체 객체를 최신순으로 `briefings` 배열에 추가한다. 다른 날짜는 항상 빈 배열이다.

인증 없이 조회한다. 모든 조회 응답에 `Cache-Control: no-cache`를 설정한다.
선택적으로 `?id=<브리핑 ID>`를 지정하면 200 응답에 `selected`가 추가된다. 보관 중인 항목이면 latest와 같은 형식의 전체 객체를, 없으면 null을 반환한다. latest는 항상 최신 항목을 가리킨다.

- 200에서 `status=ok`이면 latest는 요청 필드에 id, received_at, duplicate_news를 추가한 최신 항목이다.
  history는 최신 항목을 포함하며 각 항목의 id, generated_at, received_at, source, kind, title을 반환한다.
- 파일이 없거나 오늘 항목이 없으면 200과 `{"status":"empty","latest":null,"history":[]}`를 반환한다.
- 읽기 실패 또는 구조 손상이 있으면 503과 `{"error":"muse_market_malformed"}`를 반환한다.

## 저장 위치

`MUSE_DATA_DIR`, `SIGNAL_API_DATA_DIR`, 기본값 `data` 순으로 디렉터리를 선택한다.
`muse_market.json`의 history 배열에 전체 항목을 저장한다. thread 잠금과
`.muse_market.lock`의 flock으로 읽기·중복 판정·갱신을 보호하고 같은 디렉터리의 임시 파일을
flush 및 fsync한 뒤 os.replace로 원자적으로 교체한다.

## 날짜별 브리핑 작성

공통 소제목은 `### 시장 해석`, `### 주요 뉴스`, `### 다가오는 일정`을 쓴다.
뉴스는 한 줄에 한 건씩 `- [기사 제목](https://example.org/articles/123) — 요약` 형식으로 작성한다.
본문 링크와 `news_items`에 동일한 제목과 **개별 기사 주소**를 사용한다. 언론사 홈이나 목록 주소를 공유하면 서로 다른 뉴스도 한 건으로 표시된다.
일정은 한 줄에 하나씩 KST로 적고 연도가 바뀌면 연도도 쓴다(예시 `- 2027/01/02 15:30 행사`).
기존 형식도 수신하며 핵심 지표 표를 포함한 원문은 보존한다.

`generated_at` 기준 오늘(KST) 전송분만 건수 제한 없이 조회할 수 있다.
지난 날짜 전송은 `outside_history`로 저장하지 않으며 기존 지난 항목은 다음 조회나 전송 때 파일에서 삭제한다.
