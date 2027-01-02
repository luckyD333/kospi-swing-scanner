# Muse 종목 상세 연동

기존 `POST /api/muse-results`는 최종 추천 10개 전용으로 유지한다. 종목별 분석을 이 배열에 추가하지 않는다.

## Muse에서 할 일

1. 인증된 `GET /api/llm-judgments/targets?mode=full`에서 유니버스, 추천, 전략, 현재 보유 종목을 가져온다. 보유 출처는 `holding`이다. 기존 LLM 판정의 delta만으로는 24인 분석 누락을 알 수 없다.
2. 종목별로 [거장](masters-prompts.md)과 [전문가](experts-prompts.md) 각각 12명의 의견을 생성한다. 자료가 부족한 관점은 확인 불가와 이유를 적는다. 같은 사람을 중복 전송하지 않는다.
3. `POST /api/stocks/{code}/analysis`에 한 종목씩 JSON으로 전송한다. code는 영문·숫자 6자리다. 기존 `X-Sig-Bora-Token` 또는 쓰기 권한이 있는 Bearer 토큰을 쓴다. 토큰은 브라우저에 보내지 않는다.

| 필드 | 값 |
|---|---|
| generated_at | 시간대가 포함된 분석 완료 시각. 예시 `2027-01-01T15:40:00+09:00` |
| summary, risks | 종합 판단과 위험요인. 각각 최대 2,000자 |
| agreement, disagreement | 공통 의견과 이견. 각각 최대 1,500자 |
| masters, experts | 각각 정확히 12개. 항목마다 name(60자), verdict(30자), reason(1,500자) |
| evidence | 선택. 분석에 사용한 공시와 뉴스의 근거를 합쳐 최대 20건 |
| fundamentalsInjected | 선택. 실제 재무 입력을 사용한 경우에만 `true`. 생략하거나 구형 전송본이면 서버가 `false`로 정규화한다 |

### 원문 근거 한 건의 형식

아래 값은 형식 설명용이다. 실제 문서에서 확인한 항목만 보낸다.

```json
{
  "kind": "disclosure",
  "title": "공급계약 체결",
  "url": "https://example.org/document",
  "published_at": "2027-01-01T14:00:00+09:00",
  "source": "공시 발행처",
  "section": "계약 조건 제3항",
  "clause": "계약 상대방의 승인 후 공급을 시작한다.",
  "impact": "승인 일정에 따라 공급 시작일이 바뀔 수 있다."
}
```

kind는 `disclosure` 또는 `news`다. 뉴스는 section에 해당 문단이나 소제목을 쓴다. HTTPS 원문 주소에 공시 접수번호나 기사 ID가 드러나게 한다. clause는 해당 조항의 짧은 발췌, impact는 별도 해석이다. 원문을 확인하지 못했다면 해당 항목을 생략한다. 전문이나 비공개 데이터, 계좌 정보, 내부 프롬프트는 보내지 않는다. 전송된 분석은 공개된다.

## 서버가 직접 조회하는 항목

먼저 `GET /api/stocks/{code}/snapshot`에서 일봉·수급·뉴스·공시 저장본을 받아 표시한다. 최신 조회가 실패하면 저장 시각과 함께 유지한다. 시세, 5거래일 수급, 최대 60개 일봉, 공시와 뉴스는 화면에서 `GET /api/stocks/{code}/analysis/{section}`을 병렬 호출한다. section은 quote, flow, chart, disclosure, news 중 하나다. Muse에서 이 원시 데이터를 중복 전송할 필요는 없다. 서버는 식별자가 있는 문서의 원문을 확인하고, 원문을 읽지 못하면 미확인으로 표시한다. 분석 시점에 Muse가 사용한 근거는 최신 조회와 구분해서 유지한다.

## 결과 확인

성공은 201이며, GET의 `fundamentalsInjected`가 실제 주입 여부와 같은지 확인한다. 종목별 최신 분석을 SQLite에 저장하며 같은 생성 시각을 재전송하면 교체한다. 오래된 분석은 409, 잘못된 필드나 미래 시각은 422다. 교체할 때 evidence도 함께 전송한다. 공개 `GET /api/stocks/{code}/analysis`는 저장한 분석 또는 null을 반환한다. 상세 화면은 null이면 대기 중으로 표시한다. 기존 주문과 정산에는 영향을 주지 않는다.
