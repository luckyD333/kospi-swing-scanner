# 외부 서비스의 종목 조회와 수정 API

## 한 줄 요약

종목은 누구나 조회할 수 있다. 서비스 토큰을 발급받으면 종목별 최종 값을 고치고 뉴스를 주고받거나 여러 종목의 봉을 조회할 수 있다.

## 1. 서비스 등록과 토큰 교체

signal-api 배포 후 서버의 저장소 루트에서 API 실행 계정으로 `python scripts/register_external_service.py <이름>`을 실행한다. DB가 없는 서버에서 root로 먼저 등록하면 API 계정이 DB에 쓰지 못할 수 있다. API와 같은 `SIGBORA_DB_PATH`를 쓰거나 이 변수가 없으면 `SIGNAL_API_DATA_DIR`을 같은 데이터 폴더로 맞춘다. 뮤즈 전용 폴더가 따로 있으면 `SIGBORA_DB_PATH`를 같은 절대 경로로 지정한다.

같은 이름으로 다시 등록하면 이전 토큰은 즉시 무효가 된다. 서비스가 다시 활성화되고 읽기와 쓰기 권한을 모두 받는다. 서버를 재시작할 필요는 없다. 토큰 원문은 표준 출력으로 한 번만 나오므로 비밀 저장소에 보관한다. 표준 오류에 나온 DB 경로를 확인한다.

아래 예시는 **로컬 테스트 DB에 실제로 쓴다**. 판정 목록에 `000020`이 있고 이 종목의 최종 값은 아직 없는 로컬 서버를 쓴다. 봉을 이어 받으려면 해당 종목의 일봉도 필요하다. Python 가상환경을 활성화하고 Bash에서 순서대로 실행한다. `curl`과 `jq`가 필요하다.

```bash
BASE=http://127.0.0.1:8000/api
CODE=000020
TOKEN=$(python scripts/register_external_service.py example-reader)
```

인증이 필요한 아래 주소는 `Authorization: Bearer <토큰>` 또는 `X-Muse-Token: <토큰>` 중 하나를 받는다. 서버에 설정한 공용 토큰(`MUSE_INGEST_TOKEN`)도 쓸 수 있다. 예시는 헤더를 표준 입력으로 전달하고 HTTP 상태 코드를 표준 오류에 출력한다.

```bash
request() {
    curl -sS -w '%{stderr}HTTP %{http_code}\n' "$@"
}
```

## 2. 종목 목록과 상세 조회

`GET /api/stocks`와 `GET /api/stocks/{code}`는 모두 200을 반환한다. 종목 코드는 영문 또는 숫자로 된 6자리다.

```bash
request "$BASE/stocks?type=stock&codes=$CODE" | jq .
DETAIL=$(request "$BASE/stocks/$CODE")
echo "$DETAIL" | jq .final
VERSION=$(echo "$DETAIL" | jq -r .final.version)
```

목록은 최신 판정의 주식과 판정에 실패한 주식, 수집한 ETF를 `items`에 담는다. `total`은 결과 수이고 `generated_at`은 판정 생성 시각이다. `type`은 `stock` 또는 `etf`이고 `codes`는 쉼표로 구분한다. 둘 다 생략하면 전체 목록을 준다. 목록에 없는 코드는 빠진다.

최종 값(`final`)으로 거르고 정렬할 수 있다. 다른 인자와 함께 쓸 수 있고, 값이 잘못되면 422를 반환한다. `total`은 거른 뒤의 결과 수다.

| 인자 | 뜻 |
|---|---|
| `min_confidence` | 신뢰도의 최솟값(0~100). 신뢰도가 없는 종목은 빠진다. 만료된 종목은 신뢰도가 남아 있으므로 포함된다 |
| `ai_pass` | `true`는 통과했고 만료되지 않은 종목이다. `false`는 나머지 전부(탈락, 만료, 값 없음)다 |
| `sort` | `confidence`만 쓸 수 있다. 신뢰도가 없는 종목은 방향과 관계없이 맨 뒤에 오고, 신뢰도가 같으면 원래 목록의 순서를 따른다 |
| `direction` | `desc`(기본값) 또는 `asc` |

```bash
request "$BASE/stocks?ai_pass=true&min_confidence=60&sort=confidence" | jq '.items[].code'
```

상세는 목록 밖이라도 신호나 최종 값이 있으면 조회할 수 있다. 재무와 수급 등은 `info`에 있다. `judgment`는 목록에서는 판정 요약이고 상세에서는 전체 판정이다. 판정이 없으면 `null`이다.

**`final.prices_valid`가 `true`일 때만 진입가·손절가·목표가를 사용한다.** 통과했고 만료되지 않았으며 세 가격이 모두 있어야 한다. 유효하지 않으면 토큰 없는 조회의 세 가격은 모두 `null`이다. 읽기 권한이 있는 서비스 토큰이나 공용 토큰을 함께 보낸 조회와 수정 응답(200, 409)에는 통과하지 않았거나 일부가 빈 종목의 저장된 가격이 남는다. 값을 고치기 전에 확인하는 용도다. 이 두 조회는 토큰이 틀려도 401을 반환하지 않고 토큰 없는 요청과 같이 응답한다. 만료되면 토큰과 관계없이 `expired`가 `true`이고 세 가격은 `null`이지만 신뢰도는 남는다.

## 3. 종목별 최종 값 수정

`PATCH /api/stocks/{code}`에는 쓰기 권한이 필요하다. 최종 값은 모든 서비스가 공유한다. 뮤즈가 기존 주소로 보낸 새 판정이 대표 판정이 되면 점수만 남기고 다른 서비스가 고친 값도 새 판정 값으로 바뀐다. 기존 `/api/external/information`으로 보낸 `trade_plan`, `price`, `recommendation`은 서비스별로 따로 표시하며 최종 값에 반영하지 않는다.

조회한 `final.version`과 고칠 항목을 하나 이상 보낸다. 처음에는 버전이 0이다. 성공하면 200과 함께 `code`, 수정 뒤의 `final`을 받는다. 값이 바뀌면 버전이 1 증가한다.

```bash
patch_stock() {
    request -X PATCH "$BASE/stocks/$CODE" -H @- -H 'Content-Type: application/json' \
        -d "$1" <<< "Authorization: Bearer $TOKEN"
}
UPDATED=$(patch_stock "{\"version\":$VERSION,\"passed\":true,\"confidence\":75,\"entry\":1000,\"stop\":950,\"target\":1100}")
echo "$UPDATED" | jq .
```

| 항목 | 허용 값 |
|---|---|
| `passed` | `true` 또는 `false`. 처음 저장하거나 만료 뒤 다시 저장할 때 필수 |
| `confidence`, `score` | 신뢰도와 점수. 각각 0~100 |
| `stop`, `entry`, `target` | 1~10억 원 정수. 남아 있는 가격끼리도 손절가 < 진입가 < 목표가 순서 |
| `reason` | 근거 500자 이내. 2차 목표가 등 공개 금지 문구가 있으면 422 |
| `expires_at` | 시간대가 있는 미래 시각을 ISO 8601로 표시 |

유효한 값을 고칠 때 생략한 항목은 유지한다. `null`은 그 항목을 비운다. `passed`와 `expires_at`은 비울 수 없다. 만료 뒤에도 버전은 이어진다. 처음 저장하거나 만료된 뒤에는 보낸 항목으로 값을 새로 구성한다. 이때 만료 시각을 생략하면 다음 거래일 08:10 KST가 된다. 대표 판정은 가격 변동이나 새 뉴스·공시로 더 일찍 만료될 수 있다.

이전 버전으로 다시 요청하면 409와 현재 `final`이 온다. 현재 값과 수정 내용을 비교한 뒤 새 버전으로 다시 요청한다. 예시에서는 다른 요청이 없어 직전 성공 응답과 버전이 같다. 아래 두 번째 요청은 신뢰도 범위를 벗어나 422가 된다. 마지막 요청은 신뢰도만 비우고 200을 받는다.

```bash
patch_stock "{\"version\":$VERSION,\"confidence\":80}" | jq .
VERSION=$(echo "$UPDATED" | jq -r .final.version)
patch_stock "{\"version\":$VERSION,\"confidence\":101}" | jq .
patch_stock "{\"version\":$VERSION,\"confidence\":null}" | jq .
```

[대표 LLM 판정](llm-judgments-api.md)과 [최신 AI 추천](muse-results-api.md)도 같은 종목의 최종 값을 갱신한다. 기존 `POST /api/external/information`은 별도의 추가 정보 이력을 남기므로 이 주소로 보낸 가격은 `final`과 다를 수 있다.

## 4. 종목 뉴스 전송과 조회

`POST /api/stocks/{code}/news`는 쓰기 권한으로 한 번에 1~100건을 보낸다. 필수 항목은 제목(`title`, 200자), 호스트가 있는 HTTP 또는 HTTPS 링크(`url`, 2,000자), 시간대가 있는 발행 시각(`published_at`)이다. 언론사(`publisher`, 200자)와 요약(`summary`, 2,000자)은 선택이다. 한 건이라도 잘못 보내면 전체를 거부한다.

```bash
request "$BASE/stocks/$CODE/news" -H @- -H 'Content-Type: application/json' \
    -d '{"items":[{"title":"실적 발표 일정","url":"http://127.0.0.1:8000/news/1","published_at":"2026-12-30T09:00:00+09:00"}]}' \
    <<< "X-Muse-Token: $TOKEN" | jq .
request "$BASE/stocks/$CODE/news?limit=10" -H @- <<< "X-Muse-Token: $TOKEN" | jq .
```

전송하면 201과 받은 건수(`received_count`)를 준다. 같은 종목에 같은 링크를 다시 보내면 내용을 교체한다. `GET /api/stocks/{code}/news`는 읽기 권한으로 호출한다. 200 응답의 `items`는 최신순이고 발행 시각은 UTC다. `limit`은 1~100이며 기본값은 100이다.

## 5. 봉 조회와 이어 받기

`GET /api/bars`는 읽기 권한이 필요하다. `codes`에 종목을 쉼표로 구분해 최대 50개까지 넣는다. `timeframe`은 `1m`, `10m`, `1h`, `1D`, `1W` 중 하나다. `limit`은 종목당 1~500이고 기본값은 120이다. 아래 두 요청 모두 200을 받는다.

```bash
BARS="$BASE/bars?codes=$CODE&timeframe=1D&limit=2"
PAGE=$(request "$BARS" -H @- <<< "Authorization: Bearer $TOKEN")
echo "$PAGE" | jq .
END=$(echo "$PAGE" | jq -r --arg code "$CODE" '.bars[$code][0].date // empty')
if [ -n "$END" ]; then
    request "$BARS" -G --data-urlencode "end=$END" -H @- <<< "Authorization: Bearer $TOKEN" | jq .
fi
unset TOKEN
```

`bars` 아래 종목별 배열은 오래된 봉부터 시작한다. 빈 배열이면 더 받을 봉이 없거나 파일을 읽지 못한 경우다. 가장 오래된 봉의 `start`(일봉·주봉은 `date`)를 다음 `end`로 보내면 그보다 먼저 시작한 봉만 받는다. 시간대가 없으면 한국 시각이며 날짜만 주면 그날 자정이다. 종목마다 따로 이어 받는다.

주봉 날짜는 그 주 월요일이다. 분봉이 빠져 앞 봉의 거래가 섞였을 수 있으면 거래량(`volume`)이 `null`이다. 특히 09시 1시간봉에서 자주 나타난다.

## 오류 코드

| HTTP | 원인과 조치 |
|---|---|
| 401 | 토큰이 없거나 틀렸다. 재등록했다면 새 토큰을 쓴다. |
| 403 | 서비스의 읽기 또는 쓰기 권한을 확인한다. |
| 404 | 상세 조회가 불가능한 종목이다. 수정과 뉴스도 같은 기준을 쓴다. |
| 409 | `version_conflict` 응답의 `final`을 확인하고 수정 내용을 다시 정한다. |
| 413 | 본문이 1 MiB를 넘었다. UTF-8로 보내고 뉴스 건수를 줄인다. |
| 422 | 항목 형식·범위, 가격 순서, 공개 금지 문구, 종목 코드나 봉 조회 시각을 확인한다. |
| 503 | 종목 자료를 읽거나 저장하지 못했다. DB 경로와 권한, 저장 자료 손상 여부를 확인한다. |
