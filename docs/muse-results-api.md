# Muse 최종 추천 수신 API

Muse 앱이 고른 최종 추천 종목(원칙 10개)을 받아 저장하고 조회하는 signal-api 엔드포인트.

| 메서드 | 경로 | 인증 | 용도 |
|---|---|---|---|
| `POST` | `/api/muse-results` | `X-Muse-Token` | 추천 리스트 저장 |
| `GET` | `/api/muse-results` | 없음 | 최신 리스트 전체 + 지난 리스트 요약 |

POST는 서버 간 호출 전용이다. CORS는 GET만 허용하므로 브라우저에서는 호출할 수 없다.

## 서버 설정

| 환경변수 | 기본값 | 설명 |
|---|---|---|
| `MUSE_INGEST_TOKEN` | 없음 | 공유 토큰. 없거나 비어 있으면 POST는 503 |
| `SIGNAL_API_DATA_DIR` | `data` | 저장 디렉터리 |
| `MUSE_DATA_DIR` | `SIGNAL_API_DATA_DIR` | Muse 전용 저장 디렉터리 |

운영에서는 토큰을 root 전용 파일에 넣고 Muse 전용 디렉터리에만 쓰기를 허용한다. 기존 설치라면 먼저 기존 이력을 새 경로에 복사하고 소유자를 www-data로 지정한다.

```bash
# root로 최초 1회 실행
install -d -o www-data -g www-data -m 0700 /var/lib/signal-api-muse
(umask 077; set -C; echo "MUSE_INGEST_TOKEN=$(openssl rand -hex 32)" > /etc/signal-api-muse.env)
systemctl edit signal-api
# [Service]
# EnvironmentFile=/etc/signal-api-muse.env
# Environment=MUSE_DATA_DIR=/var/lib/signal-api-muse
systemctl restart signal-api
```

## POST /api/muse-results

본문은 JSON이다. 정의되지 않은 필드는 거부하고, 형 변환도 하지 않는다(`"3"`이나 `true`는 숫자로 받지 않음). "기본값"이 있는 필드는 생략할 수 있다.

본문 전체는 256KB(262,144바이트) 이하여야 하며, 넘으면 413을 반환한다. 아래 표의 길이 제한은 글자 수 기준이고, 넘으면 422를 반환한다. 한글을 `\uXXXX`로 이스케이프하면 글자당 6바이트가 되므로 UTF-8 그대로 보낸다(Python은 `ensure_ascii=False`).

### 최상위 필드

| 필드 | 타입 | 기본값 | 제약 |
|---|---|---|---|
| `generated_at` | string | 필수 | ISO 8601 datetime. 시각 필수(`2026-12-28`, `2026-12-28Z`는 거부), offset 생략 시 KST. KST ISO 형식으로 반환하며 서버보다 5분 넘게 미래이면 422 |
| `picks` | array | 필수 | 1~10개, `rank` 및 종목 코드(대소문자 무시) 중복 불가 |
| `market_summary` | string | `""` | 최대 2,000자 |
| `schema_version` | string | `"1.0"` | |
| `source` | string | `"muse"` | |

### picks 항목

| 필드 | 타입 | 기본값 | 제약 |
|---|---|---|---|
| `rank` | int | 필수 | 1 이상 |
| `code` | string | 필수 | 영숫자 6자리 |
| `name` | string | 필수 | 최대 100자, 공백만은 불가 |
| `reason` | string | 필수 | 선정 이유. 최대 2,000자, 공백만은 불가 |
| `counter` | string | `""` | 반대 근거. 최대 2,000자 |
| `price`, `entry`, `stop`, `target` | number \| null | `null` | 0 초과 |
| `pct_change` | number \| null | `null` | 등락률(%) |
| `score` | number \| null | `null` | 0~100 |
| `stage` | string \| null | `null` | |
| `core_matches` | string[] | `[]` | 충족한 핵심조합. 최대 20개, 항목당 100자 |
| `filter_passed` | bool \| null | `null` | 50% 필터 통과 여부 |
| `win_prob` | number \| null | `null` | 추정 승률 0~100 |
| `expert1_votes` | int \| null | `null` | 0~6. `null`(생략 포함)은 회의 안건 아님, `0`은 안건이었으나 찬성 0표 |
| `expert2_votes` | object \| null | `null` | `short`, `mid`, `long` 각 0~4 또는 `null`. 객체가 `null`이거나 생략되면 거장 회의 안건 아님. 스타일별로 `null`(생략 포함)은 해당 스타일의 안건 아님, `0`은 안건이었으나 찬성 0표 |
| `judges24` | object \| null | `null` | `buy`, `neutral`, `sell`, `hold` 모두 필수, 각 0 이상, 합계 24 이하. 객체가 `null`이거나 생략되면 판정단 회의 안건 아님. 네 값이 모두 `0`이면 안건이었으나 집계된 표가 없음 |
| `votes_detail` | object \| null | `null` | 개인별 투표 상세. 기존 집계만 전송해도 된다 |

### picks[].votes_detail

세 배열 모두 생략하거나 `null`로 보낼 수 있다. 배열 항목은 개인별 투표 객체다.

| 배열 | 최대 인원 | 필수 필드 | stance와 집계 기준 |
|---|---|---|---|
| `expert1` | 6 | `name`, `stance` | `for` 수가 `expert1_votes` |
| `masters` | 전체 12명, 스타일별 4명 | `name`, `style`, `stance` | 스타일별 `for` 수가 `expert2_votes[style]` |
| `judges24` | 24 | `name`, `stance` | 각 stance의 인원수가 `judges24[stance]` |

- `name`은 최대 100자의 문자열이며 빈 문자열이나 공백만 있는 이름은 거부한다.
- `reason`은 모든 그룹에서 선택 사항이다. 한 줄 요약(60자 안팎)을 권장하며 최대 500자까지 허용한다. 생략 시 `null`이다.
- `expert1`과 `masters`의 `stance`는 `for`(찬성), `against`(반대), `neutral`(중립), `hold`(판단 유보) 중 하나다. 찬성만 집계하되 나머지 의견도 구별한다.
- `masters`의 `style`은 `short`(단기), `mid`(중기), `long`(장기) 중 하나다.
- `judges24`의 `stance`는 기존 집계 키와 같은 `buy`(매수), `neutral`(중립), `sell`(매도), `hold`(보유) 중 하나다.

표의 집계 기준은 전체 명단 기준이다. 일부 명단만 보낼 수도 있어 서버는 집계와 상세를 대조하거나 집계를 다시 계산하지 않는다. 불일치만으로 422를 반환하지 않으며, 표시할 총계와 회의 안건 여부는 기존 집계 필드를 따른다. 아래 예시는 각 그룹의 명단을 일부만 담았다.

### 예시

```bash
curl -X POST https://sigbora.com/api/muse-results \
  -H "Content-Type: application/json" \
  -H "X-Muse-Token: <YOUR_TOKEN>" \
  -d '{
    "generated_at": "2026-12-28T15:40:00+09:00",
    "market_summary": "코스피 강보합",
    "picks": [{
      "rank": 1,
      "code": "005930",
      "name": "삼성전자",
      "price": 100000,
      "pct_change": 1.2,
      "score": 82.5,
      "stage": "매수",
      "core_matches": ["추세+수급"],
      "filter_passed": true,
      "win_prob": 57.1,
      "expert1_votes": 5,
      "expert2_votes": {"short": 3, "mid": 4, "long": 2},
      "judges24": {"buy": 15, "neutral": 5, "sell": 2, "hold": 2},
      "votes_detail": {
        "expert1": [
          {"name": "김민준", "stance": "for", "reason": "거래량 증가"},
          {"name": "이서연", "stance": "against", "reason": "단기 과열"}
        ],
        "masters": [
          {"name": "박지우", "style": "short", "stance": "hold", "reason": null},
          {"name": "최유진", "style": "mid", "stance": "for"}
        ],
        "judges24": [
          {"name": "한지호", "stance": "buy", "reason": "전고점 돌파"}
        ]
      },
      "entry": 99000,
      "stop": 95000,
      "target": 108000,
      "reason": "거래량을 동반한 돌파",
      "counter": "단기 과열"
    }]
  }'
```

성공 시 `201`:

```json
{
  "status": "stored",
  "generated_at": "2026-12-28T15:40:00+09:00",
  "received_at": "2026-12-28T15:40:03.120000+09:00",
  "history_count": 1
}
```

같은 리스트를 다시 보내면 중복 제거 없이 새 이력으로 쌓인다.

## GET /api/muse-results

```bash
curl https://sigbora.com/api/muse-results
```

| 필드 | 설명 |
|---|---|
| `status` | `ok` 또는 `empty` |
| `latest` | 생성 시각이 가장 최근인 리스트 전체(`received_at` 포함). 없으면 `null` |
| `history` | 최신순 요약(최신본 포함). `generated_at`, `received_at`, `market_summary`, `picks[].rank/code/name/price` |

저장된 리스트가 없으면 `200 {"status":"empty","latest":null,"history":[]}`. 503을 포함한 모든 GET 응답에 `Cache-Control: no-cache`가 붙는다.

## 저장 파일

`<MUSE_DATA_DIR>/muse_results.json`

```json
{
  "history": [
    {
      "schema_version": "1.0",
      "source": "muse",
      "generated_at": "2026-12-28T15:40:00+09:00",
      "market_summary": "코스피 강보합",
      "picks": [],
      "received_at": "2026-12-28T15:40:03.120000+09:00"
    }
  ]
}
```

(`picks` 내용은 생략)

- 생성 시각 기준 최신순(동일하면 나중에 수신한 건 우선), 최대 50건. 초과분은 오래된 것부터 삭제한다.
- `received_at`은 서버 수신 시각(KST)이다.
- 임시 파일에 쓴 뒤 교체하므로 조회 중에 반쯤 쓰인 파일이 보이지 않는다. 교체에 실패하면 기존 파일은 그대로 남는다.
- 읽을 때마다 모든 이력을 POST와 같은 스키마(`received_at` 추가 필수)로 검증한다. 한 건이라도 어긋나거나 `NaN`/`Infinity`가 있으면 손상으로 보고 GET과 POST 모두 503을 반환하며, 파일은 수정하지 않는다.
- 동시 저장은 같은 디렉터리의 `.muse_results.lock`으로 막는다. uvicorn worker가 여러 개여도 이력이 유실되지 않는다. 이 파일은 비어 있는 것이 정상이다.

## 오류 코드

| 상태 | 본문 | 원인과 조치 |
|---|---|---|
| 401 | `{"error":"unauthorized"}` | 헤더 없음 또는 토큰 불일치 |
| 413 | `{"error":"payload_too_large"}` | 본문이 256KB 초과 |
| 422 | `{"error":"generated_at_in_future"}` | 생성 시각이 서버보다 5분 넘게 미래 |
| 422 | `{"detail":[...]}` | JSON 오류 또는 스키마 위반(길이·개수 상한 포함). `detail[].loc`에서 위치 확인 |
| 500 | | 저장 실패. 디렉터리 쓰기 권한과 디스크 용량 확인 |
| 503 | `{"error":"muse_ingest_not_configured"}` | 서버에 `MUSE_INGEST_TOKEN` 없음 |
| 503 | `{"error":"muse_results_malformed"}` | 저장 파일 손상(스키마 위반 포함) 또는 읽기 실패. GET과 POST 공통. 파일은 덮어쓰지 않으므로 복구하거나 다른 곳으로 옮긴 뒤 재전송 |

토큰은 본문보다 먼저 확인하므로, 미인증 요청은 본문이 잘못되거나 너무 커도 401(또는 503)을 받는다.
