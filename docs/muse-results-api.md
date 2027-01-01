# Muse 최종 추천 수신 API

Muse 앱이 고른 최종 추천 종목(원칙 10개)을 받아 저장하고 조회하는 signal-api 엔드포인트.

| 메서드 | 경로 | 인증 | 용도 |
|---|---|---|---|
| `POST` | `/api/muse-results` | 쓰기 토큰 | 추천 리스트 저장 |
| `GET` | `/api/muse-results` | 없음 | 최신 리스트만 반환 |

공용 토큰(`SIG_BORA_INGEST_TOKEN`)이나 [서비스 토큰](./external-service-api.md)을 `X-Sig-Bora-Token` 또는 `Authorization: Bearer`로 보낸다. 서비스 토큰에는 쓰기 권한이 필요하다. 서비스 토큰을 써도 서버에는 공용 토큰을 설정해야 한다.

POST는 서버 간 호출 전용이다. CORS는 GET만 허용하므로 브라우저에서는 호출할 수 없다.

## 서버 설정

| 환경변수 | 기본값 | 설명 |
|---|---|---|
| `SIG_BORA_INGEST_TOKEN` | 없음 | 공유 토큰. 없거나 비어 있으면 POST는 503 |
| `SIGNAL_API_DATA_DIR` | `data` | 저장 디렉터리 |
| `MUSE_DATA_DIR` | `SIGNAL_API_DATA_DIR` | Muse 전용 저장 디렉터리 |

운영에서는 토큰을 root 전용 파일에 넣고 Muse 전용 디렉터리에만 쓰기를 허용한다. 기존 설치라면 먼저 기존 이력을 새 경로에 복사하고 소유자를 www-data로 지정한다.

```bash
# root로 최초 1회 실행
install -d -o www-data -g www-data -m 0700 /var/lib/signal-api-muse
(umask 077; set -C; echo "SIG_BORA_INGEST_TOKEN=$(openssl rand -hex 32)" > /etc/signal-api-muse.env)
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
| `edition` | string | `null` | 시간별 추천은 `intraday`, 마감 확정본만 `close`. 생략·null은 조회 전용 |
| `generated_at` | string | 필수 | ISO 8601 datetime. 시각 필수(`2026-12-28`, `2026-12-28Z`는 거부), offset 생략 시 KST. KST ISO 형식으로 반환하며 서버보다 5분 넘게 미래이면 422 |
| `picks` | array | 필수 | 1~10개, `rank` 및 종목 코드(대소문자 무시) 중복 불가 |
| `market_summary` | string | `""` | 최대 2,000자 |
| `discussion` | array | `[]` | 시간순 대화 최대 500턴 |
| `schema_version` | string | `"1.0"` | |
| `source` | string | `"muse"` | |

### discussion 항목

**배포 및 롤백 순서**

**배포와 롤백**

1. 확장 전문가 명단과 찬성 6표 초과를 허용하는 signal-api를 먼저 배포한다. 기존 이력 GET과 확장 입력 검증을 확인한 뒤 signal-web을 배포하고 마지막에 Muse의 확장 전송을 켠다.
2. 롤백 시 Muse 전송을 중지하고 `MUSE_DATA_DIR/muse_results.json`을 백업한다. 모든 `history[].picks[]`에서 구버전 한도를 넘는 `votes_detail.expert1`과 `expert1_votes`를 확인한다. 해당 항목은 구버전 호환 원본으로 복원하거나 확장 전 호환 백업을 사용한다. 표를 임의로 잘라내지 않는다. 백업 복원 시 이후 추천이 빠지므로 마감본과 정산 대상을 확인한다.
3. `discussion` 미지원 버전까지 되돌리면 작업 사본의 모든 `history[]`에서 해당 키도 제거한다. 구버전 스키마로 파일 전체를 검증한 후 호환 파일로 교체하고 웹과 API를 이전 버전으로 되돌린다. GET으로 이력을 확인하고 Muse에서 구버전 형식으로 전송을 재개한다.

종목 간 비교와 전체 합의를 한 번만 기록하기 위해 최상위 배열을 쓴다. 기존 버전과 필드는 그대로 유지한다. 빈 배열은 저장·조회 시 생략하고, 대화가 있으면 GET의 `latest`에만 포함한다. 생략한 과거본이나 빈 배열은 기존 종목별 투표 말풍선으로 표시한다.

| 필드 | 타입 | 기본값 | 제약 |
|---|---|---|---|
| `speaker` | string | 필수 | 발언자 이름 1~100자, 공백만 불가 |
| `role` | string | 필수 | 전문가, 거장, 의장 중 하나 |
| `stance` | string 또는 null | null | `for`, `against`, `neutral`, `hold`, `buy`, `sell`, `final` 중 하나. `final`은 의장만 가능 |
| `text` | string | 필수 | 발언 원문 1~2,000자, 공백만 불가 |
| `code` | string 또는 null | null | 영숫자 6자리. 전체 논의는 생략 |

- Muse는 Claude Code/Codex CLI와 Muse LLM 서브에이전트에 전문가·거장·의장 역할을 할당한다. 각 agent가 규칙 점수·핵심조합·수급·재무·뉴스·시황을 분석하고 선정 근거와 반론을 논의한다. 의장이 논의를 진행하고 근거와 이견을 종합해 최종 추천 및 선정 이유를 밝힌다.
- 판정단은 규칙 집계만 담당한다. LLM 논의에 참여시키지 않고 `discussion`에 판정단 발언을 넣지 않는다. 확장 관점(시장 분석가, 뉴스 분석가, 여론 분석가, 리서치 매니저, 중립형, 트레이더)의 발언은 `discussion`에 `"role": "전문가"`로 보낸다. API는 과거 이력의 판정단 역할을 허용한다. 웹은 이 중 확장 관점 화자의 발언만 전문가로 옮겨 추천 논의와 해당 종목 전문가 회의에 표시한다. 이때 과거 규칙의 `hold`는 유보다.
- 실제 agent 분석·논의 결과만 발언 순서대로 보낸다. 집계표에서 발언을 만들거나 누락된 의견을 보충하지 않는다. 종목별 발언마다 `code`를 반복한다. 코드가 바뀌면 새 라운드가 시작된다(대소문자 무시). 탈락 후보도 논의할 수 있어 추천 목록에 없는 코드는 코드만 표시한다.
- 최종 선정 발언에는 의장이 `stance`를 `final`로 명시한다. 그 외 의장 턴은 진행으로 표시한다. 마지막 발언이라는 이유로 합의를 추정하지 않는다. `hold`는 기존 투표와 동일하게 전문가·거장은 보유로 표시하며 실제 보유 여부와 무관하다.
- 순수 종목 추천만 다룬다. 개인 자산·잔고·계좌·보유 내역·평단·손익은 agent 입력과 선정 기준에서 완전히 제외하고 모든 턴에 관련 문구를 금지한다. Muse가 전송 전에 문맥을 검토한다. 서버도 모든 공개 문자열을 검사하고 금지 문장이 있으면 요청 전체를 422로 거부한다. 외국인 보유율 등 시장 지표는 허용한다. 정의되지 않은 턴 필드는 거부한다.
- 의견은 자르거나 일부 턴을 임의로 삭제하지 않는다. 턴 수·글자 수·전체 본문 상한을 넘으면 생성 단계에서 제한에 맞춰 완결된 논의를 다시 작성한다.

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
| `expert1_votes` | int \| null | `null` | 0 이상. `null`(생략 포함)은 회의 안건 아님, `0`은 안건이었으나 찬성 0표 |
| `expert2_votes` | object \| null | `null` | `short`, `mid`, `long` 각 0~4 또는 `null`. 객체가 `null`이거나 생략되면 거장 회의 안건 아님. 스타일별로 `null`(생략 포함)은 해당 스타일의 안건 아님, `0`은 안건이었으나 찬성 0표 |
| `judges24` | object \| null | `null` | `buy`, `neutral`, `sell`, `hold` 모두 필수, 각 0 이상, 합계 24 이하. 객체가 `null`이거나 생략되면 규칙 집계 없음. 네 값이 모두 `0`이면 집계된 표가 없음 |
| `group_conclusions` | object | `null` | `expert`(전문가), `masters`(거장). 과거 `judges`는 표시하지 않으며 신규 전송에서 생략한다. 각 키는 선택이며 비공백 문장 최대 2,000자 또는 null |
| `votes_detail` | object \| null | `null` | 개인별 투표 상세. 기존 집계만 전송해도 된다 |

### picks[].votes_detail

세 배열 모두 생략하거나 `null`로 보낼 수 있다. 배열 항목은 개인별 투표 객체다.

| 배열 | 최대 인원 | 필수 필드 | stance와 집계 기준 |
|---|---|---|---|
| `expert1` | 확장 가능 | `name`, `stance` | `for` 수가 `expert1_votes` |
| `masters` | 전체 12명, 스타일별 4명 | `name`, `style`, `stance` | 스타일별 `for` 수가 `expert2_votes[style]` |
| `judges24` | 24 | `name`, `stance` | 각 stance의 인원수가 `judges24[stance]` |

- `name`은 최대 100자의 문자열이며 빈 문자열이나 공백만 있는 이름은 거부한다.
- `reason`은 모든 그룹에서 선택 사항이다. 최대 500자까지 허용한다. 생략 시 `null`이다.
- `expert1`은 기존 6분야에 시장 분석가, 뉴스 분석가, 여론 분석가, 리서치 매니저, 중립형, 트레이더 등 새 관점을 추가할 수 있다. 과거 `votes_detail.judges24`에 섞인 위 여섯 관점은 웹에서 전문가로 옮긴다. 중복 시 전문가 명단을 우선한다. 옮긴 관점은 전문가 집계 제외로 표시하고 찬성자 칩과 일부 명단 인원에서 제외한다. 원본 규칙 집계와 유보 의미를 보존한다.
- 집계 필드 `expert1_votes`, `expert2_votes`, `judges24`는 저장만 하고 공개 GET 응답에서 뺀다. 웹은 투표 수를 표시하지 않으며, 명단·결론·발언 중 하나라도 있는 회의만 보여 준다. `votes_detail`의 명단은 그대로 공개한다.
- `expert1`과 `masters`의 `stance`는 `for`(찬성), `against`(반대), `neutral`(중립), `hold`(보유) 중 하나다. 찬성만 집계하되 나머지 의견도 구별한다.
- `masters`의 `style`은 `short`(단기), `mid`(중기), `long`(장기) 중 하나다.
- `judges24`의 `stance`는 기존 집계 키와 같은 `buy`(매수), `neutral`(중립), `sell`(매도), `hold`(유보) 중 하나다.

표의 집계 기준은 전체 명단 기준이다. 일부 명단만 보낼 수도 있어 서버는 집계와 상세를 대조하거나 집계를 다시 계산하지 않는다. 불일치만으로 422를 반환하지 않는다. 아래 예시는 각 그룹의 명단을 일부만 담았다.

### Muse 작성·전송 지침

- 의견은 중간에 자르지 않고 완결된 원문을 보낸다. 개인 의견 500자, 본문 262,144바이트를 넘으면 생성 단계에서 제한에 맞게 다시 작성한다.
- 모든 자유 문자열(시장 요약, 종목명, stage, core_matches 각 항목, 투표자 name, 개인 의견, reason, counter, 메타데이터 포함)에 평단·평균 매수가·계좌 정보나 보유 사실(보유 종목, 보유 중, 보유 유지 등)을 쓰지 않는다. 실제 계좌 상태를 투표 선택에 사용하지 않는다.
- 공개 텍스트 전체에 투표 수(매수 9명, 찬성 2/4 등)를 쓰지 않는다. 수치는 기존 집계 필드로만 보낸다. Muse는 최종 선정 후 추가 LLM 호출로 거장과 전문가 두 그룹의 실제 논의와 판정 근거를 한 문장씩 요약해 종목별 `group_conclusions`로 보낸다. 결론에도 개인 보유 여부·평단·수량·잔고와 투표 수를 금지한다. 생성 실패 시 해당 키를 생략하고 실패를 기록한다. 결론이 없는 그룹은 웹에서 결론 없이 명단과 발언만 표시한다.

### 예시

```bash
curl -X POST https://sigbora.com/api/muse-results \
  -H "Content-Type: application/json" \
  -H "X-Sig-Bora-Token: <YOUR_TOKEN>" \
  -d '{
    "generated_at": "2026-12-28T15:40:00+09:00",
    "edition": "close",
    "market_summary": "코스피 강보합",
    "discussion": [
      {"speaker": "김민준", "role": "전문가", "stance": "for", "code": "005930", "text": "삼성전자는 거래량이 늘면서 전고점을 돌파했습니다."},
      {"speaker": "이서연", "role": "전문가", "stance": "against", "code": "005930", "text": "단기 과열로 조정 가능성이 있습니다."},
      {"speaker": "의장", "role": "의장", "stance": "final", "text": "단기 과열 우려를 감안해도 거래량을 동반한 돌파가 뚜렷해 삼성전자를 최종 선정합니다."}
    ],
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
      "group_conclusions": {
        "expert": "거래량이 늘어 돌파 신뢰도가 높아졌습니다.",
        "masters": "단기 과열에 따른 조정을 경계합니다."
      },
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
          {"name": "한지호", "stance": "buy"}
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

같은 `source`와 KST로 정규화한 `generated_at`의 재전송은 최초 저장본과 수신 시각을 유지한다. 변경본은 새 생성 시각으로 전송한다. 서버는 최신본과 최신 마감본(`edition=close`)만 보관하므로 `history_count`는 최대 2다. 더 새로운 추천이 이미 있어 저장하지 않은 전송은 201과 `status=outside_history`로 응답하며 재전송하지 않는다. 정산기는 당일 KST 최신 `close`가 없으면 신규 AI 주문을 보류한다.

서버는 `SIGNAL_API_DATA_DIR`의 DB에 저장된 판정 문서의 주식 코드(stocks와 failed)로 검증한다. 판본과 관계없이 `generated_at` 당일 또는 직전 XKRX 거래일 판정을 허용한다. 평일 KST 08:45~15:45 매시 45분 AI 추천을 수신하며 홈·AI 추천 화면은 2분마다 재조회한다. 15:45 마감 확정본은 수신 시점의 최신 스크리너 목록으로 검증한다. ETF 등 목록 밖 코드는 422, 판정 문서 누락·날짜 불일치는 503이다. 마감본은 16:10 마감 배치 전에 도착해야 한다. 정산은 당일 목록으로 다시 확인하므로 당일 목록에서 빠진 종목은 주문하지 않는다.

새로 저장한 추천이 최신본이면 종목별 최종 값에 `filter_passed`, `win_prob`, `score` 중 값이 있는 항목을 반영한다. 세 가격은 원 단위로 반올림한 뒤 1~10억 원 범위이고 손절가 < 진입가 < 목표가 순서일 때만 함께 반영한다. 중복 전송은 최종 값을 바꾸지 않는다.

기존 값이 없거나 만료됐으면 새로 구성한다. 이때 통과 여부를 생략하면 통과로 본다. 새로 구성하거나 세 가격을 교체하면 근거를 비우고 추천 생성일 다음 거래일 08:10 KST에 만료한다. 그 외에는 기존 기한을 유지한다.

## GET /api/muse-results

```bash
curl https://sigbora.com/api/muse-results
```

| 필드 | 설명 |
|---|---|
| `status` | `ok` 또는 `empty` |
| `latest` | 생성 시각이 가장 최근인 리스트 전체(`received_at` 포함). 없으면 `null` |
| `history` | 항상 빈 배열. 지난 추천은 제공하지 않으며 하위호환을 위해 필드만 유지한다 |

`picks[]`의 `entry`, `stop`, `target`은 [LLM 요약](llm-judgments-api.md#get-apillm-judgmentssummary)과 같은 가격이다. 탈락하거나 만료돼도 주고, 최종 가격이 없으면 추천 원본의 가격을 쓴다. 진입·손절·목표 가격이 든 문장은 빠진다.

만료 전에는 `filter_passed`, `score`, `win_prob`에 각각 종목별 최종 통과 여부, 점수, 신뢰도를 넣는다. 비운 점수나 신뢰도는 `null`이다. 최종 값이 없거나 만료되면 세 필드는 추천 원본을 사용한다. [종목별 수정](external-service-api.md)은 원본 추천으로 정산하는 가상 계좌에 영향을 주지 않는다.

투표 수 집계인 `expert1_votes`, `expert2_votes`, `judges24`는 필드 자체가 없다. 저장 파일에는 받은 값이 그대로 남는다.

저장된 리스트가 없으면 `200 {"status":"empty","latest":null,"history":[]}`. 503을 포함한 모든 GET 응답에 `Cache-Control: no-cache`가 붙는다.

## 저장 파일

기본 모드에서 SQLite의 `muse_results` 문서와 호환 파일 `<MUSE_DATA_DIR>/muse_results.json`에 함께 기록한다. 아래는 호환 파일의 구조다.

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

- 생성 시각 기준 최신순(동일하면 나중에 수신한 건 우선)으로 최신본 1건과 최신 마감본(`edition=close`) 1건, 최대 2건만 남긴다. 최신본이 마감본이면 1건이다. 마감본은 `scripts/paper_trade.py`가 당일 주문에 쓴다. 나머지는 다음 조회나 전송 때 파일에서 삭제한다.
- `received_at`은 서버 수신 시각(KST)이다.
- 임시 파일에 쓴 뒤 교체하므로 조회 중에 반쯤 쓰인 파일이 보이지 않는다. 교체에 실패하면 기존 파일은 그대로 남는다.
- 읽을 때마다 모든 이력을 POST와 같은 스키마(`received_at` 추가 필수)로 검증한다. 한 건이라도 어긋나거나 `NaN`/`Infinity`가 있으면 손상으로 보고 GET과 POST 모두 503을 반환하며, 파일은 수정하지 않는다.
- 동시 저장은 같은 디렉터리의 `.muse_results.lock`으로 막는다. uvicorn worker가 여러 개여도 이력이 유실되지 않는다. 이 파일은 비어 있는 것이 정상이다.

## 오류 코드

| 상태 | 본문 | 원인과 조치 |
|---|---|---|
| 401 | `{"error":"unauthorized"}` | 헤더 없음 또는 토큰 불일치 |
| 403 | `{"error":"scope_forbidden"}` | 서비스에 쓰기 권한 없음 |
| 413 | `{"error":"payload_too_large"}` | 본문이 256KB 초과 |
| 422 | `{"error":"generated_at_in_future"}` | 생성 시각이 서버보다 5분 넘게 미래 |
| 422 | `{"detail":[...]}` | JSON 오류 또는 스키마 위반(길이·개수 상한 포함). `detail[].loc`에서 위치 확인 |
| 500 | | 저장 실패. 디렉터리 쓰기 권한과 디스크 용량 확인 |
| 503 | `{"error":"muse_ingest_not_configured"}` | 서버에 `SIG_BORA_INGEST_TOKEN` 없음 |
| 503 | `{"error":"muse_results_malformed"}` | 저장 파일 손상(스키마 위반 포함) 또는 읽기 실패. GET과 POST 공통. 파일은 덮어쓰지 않으므로 복구하거나 다른 곳으로 옮긴 뒤 재전송 |

토큰은 본문보다 먼저 확인하므로, 미인증 요청은 본문이 잘못되거나 너무 커도 401(또는 503)을 받는다.

## 기존 이력 정리 절차

먼저 송신 측에서 위 작성 지침을 적용하고 전송을 일시 중지한다. 아래 명령은 표준 배포 경로와 전용 저장 디렉터리 기준이다. 운영자가 서버에서 dry-run 결과를 검토한다.

```bash
cd /opt/apps/kospi-scanner/signal-api
sudo -u www-data env MUSE_DATA_DIR=/var/lib/signal-api-muse ../.venv/bin/python clean_muse_results.py
```

전체 history에서 평단·평균 단가·매입가·매입단가·매수단가, 보유·들고 있는 종목·이미 매수한 종목·홀딩 유지, 계좌 수익률 등을 검색한다. 공개 금지 문장 검사와 같은 규칙으로 투표 수와 그룹 결론도 검사한다. 간접 표현은 놓칠 수 있다.

- 기본 출력에는 생성시각, 종목코드(이력 공통 필드와 code 없는 발언은 `-`), 배열 인덱스를 포함한 필드 위치와 분류별 건수가 나온다. 원문은 로그가 남지 않는 접근 제한 환경에서만 dry-run 명령 끝에 `--show-text`를 붙여 검토한다.
- 한 번이라도 검출되면 세 그룹의 개인 의견은 전체를 `null`로 바꾸고 종목 reason, counter, market_summary는 각각 ‘선정 이유 삭제됨’, ‘반대 근거 삭제됨’, ‘시장 요약 삭제됨’으로 필드 전체를 교체한다.
- `discussion[n].text`가 검출되면 `discussion.text`로 집계하고 발언 전체를 ‘발언 삭제됨’으로 교체한다.
- `discussion[n].speaker`, 종목명, stage, core_matches 각 항목, 투표자 name, source, schema_version은 ‘검토’로 집계하고 자동 변경하지 않는다. 합계에는 검토 건도 포함된다. 실제 민감 정보가 발견되면 공개를 보류하고 해당 이력을 수정하거나 재생성한다.

### 배포 전 확인

1. 송신 측에서 과거 hold 생성 조건과 계좌 입력 사용 여부를 확인한다. 제한된 환경에서 생성시각별 추천 종목과 당시 실제 보유 목록을 대조하고 그룹별로 보유·미보유 종목의 hold 비율을 비교한다. 실제 계좌 자료는 전송하거나 로그에 남기지 않는다.
2. 상관이 있거나 독립성을 확인할 수 없으면 공개 GET과 화면에서 해당 이력 공개를 보류한다. stance와 집계가 남으므로 문구 교체만으로 해결되지 않는다. 배포 전에 이력을 비공개로 유지할지, 계좌와 독립적으로 재생성하고 재검증할지 결정한다.
3. 이전 `MUSE_DATA_DIR`, 기본 `SIGNAL_API_DATA_DIR`, 구 배포 디렉터리와 백업 저장소에서 옛 `muse_results.json` 사본과 백업을 확인한다. 공개 접근을 차단하고 현재 사용 파일과 구분한 뒤 불필요한 사본은 승인된 폐기 절차에 따라 폐기한다. 보존이 필요한 사본은 접근을 제한하고 보존 기간 종료 시 폐기한다.

### 승인 후 적용

승인 후에만 다음 두 번째 단계로 진행한다. API와 같은 파일 잠금을 잡고 원본과 결과를 검증한 후 같은 디렉터리에 원본 바이트를 권한 0600의 고유한 `muse_results.json.*.bak` 파일로 백업하고 원자적으로 교체한다. 변경 대상이 없으면 백업과 교체를 생략한다.

```bash
cd /opt/apps/kospi-scanner/signal-api
sudo -u www-data env MUSE_DATA_DIR=/var/lib/signal-api-muse ../.venv/bin/python clean_muse_results.py --apply
sudo -u www-data env MUSE_DATA_DIR=/var/lib/signal-api-muse ../.venv/bin/python clean_muse_results.py
```

마지막 dry-run에서 자동 변경 대상 0건을 확인하고 남은 검토 건은 각각 오탐 여부를 확인한다. 출력된 백업과 현재 파일을 비교해 개인 의견 및 reason, counter, market_summary, discussion[n].text 외 변경이 없는지 확인한다. 민감 정보가 남지 않고 배포 전 확인을 마친 뒤 전송을 재개한다. 백업은 공개 경로에 복사하지 않고 복구 기간 이후 폐기한다.
