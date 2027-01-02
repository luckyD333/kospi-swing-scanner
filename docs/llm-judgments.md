# LLM 필터·가격 판정 계약

LLM이 낸 필터 판정과 가격 판정의 형식, 검증 규칙, 입력 상태를 정의한다. 이 저장소는 LLM을 호출하지 않는다. 호출 절차는 [llm-agent.md](./llm-agent.md)에 있다.

| 코드 | 역할 |
|---|---|
| `core/llm_state.py` | `build_state(code, now, timeframe="1D")`가 DB의 판정·시장 스냅샷과 저장된 자료로 원시 상태를 만든다 |
| `core/llm_judgment.py` | `validate_judgment(filter_raw, price_raw, style)`가 두 응답을 검증하고 가격을 보정한다 |
| `tests/fixtures/llm_prices.json` | 다른 구현과 함께 쓰는 경계값 사례 |

두 모듈은 signal-api가 부른다. 전송과 조회 형식은 [llm-judgments-api.md](./llm-judgments-api.md)에 있다.

## 확정이 필요한 항목

지시서에 값이 없어 다음과 같이 정했다. Space와 연결하기 전에 확인한다.

| 항목 | 현재 구현 |
|---|---|
| 필터의 통과 여부 필드 이름 | `passed` |
| 하드 캡의 기준 | 진입가 대비 손절폭. 넘으면 가격을 고치지 않고 탈락시킨다 |
| `chaseLimit`의 상한 | 없다. 목표가보다 높아도 통과한다 |

## 필터 응답

| 필드 | 제약 |
|---|---|
| `passed` | 필수. bool. LLM의 판단이며 최종 통과 여부가 아니다 |
| `win_prob` | 필수. 0~100 숫자. 문자열과 bool은 거부 |
| `reason` | 필수. 근거 문장 |

## 가격 응답

| 필드 | 제약 |
|---|---|
| `action` | 필수. `enter_now`, `limit_pullback`, `skip` 중 하나 |
| `entryPrice`, `stopPrice`, `targetPrice` | 숫자(원). `skip`이 아니면 필수. `skip`이어도 보내면 화면에 표시한다 |
| `chaseLimit` | 숫자. 생략하거나 `null`이면 `entryPrice`와 같다 |
| `excludeCode` | `skip`이면 필수. 그 외에는 `null`이거나 생략 |
| `reason` | 필수. 근거 문장 |
| `win_prob` | 필수. 0~100 숫자. 필터의 값과 별개다 |

`excludeCode`는 다음 7종이다.

| 값 | 뜻 |
|---|---|
| `overheated_chase` | 단기 과열이라 추격이 됨 |
| `market_headwind` | 시장 흐름이 불리함 |
| `low_liquidity` | 거래대금 부족 |
| `disclosure_risk` | 공시 위험 |
| `rr_insufficient` | 손익비 1.5 미만. 서버가 붙이기도 한다 |
| `support_unclear` | 손절 기준으로 삼을 지지선이 불명확함 |
| `other` | 그 밖의 이유 |

`validate_judgment`는 두 응답에서 표에 없는 필드를 무시한다. 전송 API는 그런 필드가 있으면 요청을 거부한다.

### 이전 형식

필터 `{action, win_prob, excludeCode}`와 가격 `{entry, stop, target, chaseLimit, win_prob}`도 받는다. 같은 규칙으로 검증하지만 근거 필드가 없으므로 새 연동에는 쓰지 않는다. 전송 API는 이전 형식이 하나라도 있으면 최상위 `reason`을 요구한다. 승인 계약의 필터에 이전 형식의 가격을 붙이면 `action`이 없으므로 `price_invalid:action`으로 탈락한다. 필터에 `passed`가 있으면 승인 계약으로 읽는다. 가격에 `action`, `entryPrice`, `stopPrice`, `targetPrice`, `excludeCode`, `reason` 중 하나라도 있으면 승인 계약으로 읽는다.

## 검증 규칙

가격을 호가 단위로 먼저 보정하고, 보정한 가격으로 나머지 규칙을 검사한다. `chaseLimit`만 제출한 값으로 진입가와 비교한다. 보정하면 같은 호가가 되어 위반이 가려질 수 있기 때문이다.

| 가격 구간 | 호가 단위 |
|---|---|
| 2,000원 미만 | 1원 |
| 5,000원 미만 | 5원 |
| 20,000원 미만 | 10원 |
| 50,000원 미만 | 50원 |
| 200,000원 미만 | 100원 |
| 500,000원 미만 | 500원 |
| 500,000원 이상 | 1,000원 |

진입가, `chaseLimit`, 목표가는 내리고 손절가는 올린다. 단위는 각 가격이 속한 구간에서 따로 정한다.

| 규칙 | 탈락 사유 |
|---|---|
| 필터 응답 형식이 맞다 | `filter_invalid:<필드>` |
| 필터가 진입을 제외하지 않았다 | `filter_skip` |
| 필터 `win_prob`가 50 이상이다 | `filter_win_prob_low` |
| 가격 응답이 있다 | `price_missing` |
| 가격 응답 형식이 맞다 | `price_invalid:<필드>` |
| 가격 `action`이 `skip`이 아니다 | `price_skip` |
| 가격 `win_prob`가 50 이상이다 | `price_win_prob_low` |
| `0 < 손절가 < 진입가 < 목표가` | `price_order_invalid` |
| 제출한 `chaseLimit >= entryPrice` | `chase_limit_below_entry` |
| 손절폭이 스윙(`swing`) 8%, 단타(`day`) 4% 이하다 | `stop_cap_exceeded` |
| `(목표가 - 진입가) / (진입가 - 손절가) >= 1.5` | `rr_insufficient` |

응답 전체가 객체가 아니면 `<필드>` 자리에 `response`가 들어간다. 필터 형식 오류, 필터 제외, 가격 `skip`이면 가격 규칙을 검사하지 않는다. 이때도 세 가격의 형식과 순서가 맞으면 화면 표시용으로 `prices`에 남긴다. 가격 순서가 틀리면 손절폭과 손익비를 계산하지 않는다.

## 검증 결과

`ValidationResult`의 필드는 다음과 같다. 최종 표시 값은 LLM 원문과 다를 수 있다. 원문은 바꾸지 않고 따로 저장한다.

| 필드 | 설명 |
|---|---|
| `passed` | 모든 규칙을 통과했는지 |
| `reasons` | 탈락 사유 목록. 통과하면 비어 있다 |
| `prices` | 보정한 `entry`, `stop`, `target`, `chaseLimit`(정수). 계산하지 못했으면 `null` |
| `rr` | 보정한 가격의 손익비 |
| `action` | 최종 판단. 필터나 가격이 진입을 제외했거나 손익비가 미달이면 `skip` |
| `excludeCode` | LLM이 `skip`과 함께 낸 코드. 손익비가 미달이면 `rr_insufficient` |
| `win_prob`, `reason` | 가격 판정의 값. 필터에서 탈락했거나 쓸 수 있는 가격 판정이 없으면 필터의 값 |

탈락해도 `prices`가 남을 수 있다. 화면에는 판정 결과와 함께 표시하고, 주문에는 `passed`가 `true`일 때만 쓴다.

## 원시 상태

`build_state`는 네트워크를 쓰지 않고 파일도 만들지 않는다. 직전 거래일보다 오래된 자료와 `now` 뒤의 자료는 쓰지 않는다. `as_of`는 자료의 기준 시각이다.

| 상태 필드 | 출처 |
|---|---|
| `timeframe` | 요청한 시간봉. `1D` 또는 `10m` |
| `calendar` | XKRX 캘린더. `session`은 `pre_open`, `regular`, `after_close`, `holiday` |
| `market.indices.KOSPI`, `market.indices.KOSDAQ` | `data/judge_cache/index_bars.json`의 최근 일봉 5개. [지수 봉](#지수-봉) 참고 |
| `market.live_indices` | DB의 market_snapshot 문서에 있는 KOSPI·KOSDAQ 현재값. 장중에는 2분마다 갱신된다. `as_of`는 지수마다 실제로 받은 시각(`quoted_at`)이다 |
| `market.breadth` | DB의 market_snapshot 문서에 있는 상승 종목 비율과 20일선 상회 비율 |
| `market.macro` | DB의 market_snapshot 문서에 있는 원·달러 환율, VIX, VKOSPI |
| `stock.quote`, `stock.levels`, `stock.ranks` | DB의 judge_screen 문서에 있는 판정 시점 가격, 지지·저항·돌파선, 거래량·시가총액 순위 |
| `stock.live_quote` | DB의 market_snapshot 문서에 있는 현재가. 전략 신호나 모의 계좌에 있는 종목만 2분마다 갱신되므로 `as_of`를 확인한다 |
| `stock.range_52w` | DB의 market_snapshot 문서 |
| `stock.candles` | 최근 60봉. [봉](#봉) 참고 |
| `stock.flow` | `data/judge_cache/<코드>.json`의 최근 5일 투자자별 순매수 수량. 단위는 주 |
| `stock.trading_value` | 같은 파일의 integration 응답. 단위가 붙은 원문 문자열 |
| `stock.news`, `stock.disclosures` | 같은 파일의 제목, 본문(있을 때), 게시 시각 |
| `stock.fundamentals` | 같은 파일의 integration·연간 재무 응답에서 `parse_finance`로 산출한 원시 재무. [재무 산출 기준](#재무-산출-기준) 참고 |

읽지 못한 항목은 상태에 넣지 않고 `missing`에 `{"field", "reason"}`으로 남긴다. 일부만 읽은 항목은 값과 사유가 함께 있다. 다음 항목은 저장하는 배치가 없어 항상 `missing`에 있다.

- 시장 전체 투자자별 수급
- 미국 10년물 금리
- 섹터(업종), 회전율, 배당락 일정
- 종목 분봉 (`timeframe`이 `1D`일 때만 표시)

### 지수 봉

`build_judge.py`가 실행될 때마다 두 시장의 최근 일봉 10개를 저장하고, 상태에는 최근 5개를 넣는다. 장중에는 진행 중인 당일 봉도 들어가며 `confirmed`가 `false`다. 봉마다 `date`, `open`, `high`, `low`, `close`, `volume`, `as_of`, `confirmed`가 있다. 한 시장을 받지 못하면 그 시장은 이전 봉과 이전 시각을 유지한다.

| `missing` 항목 | 뜻 |
|---|---|
| `market.indices.<시장>` | 저장된 봉이 없거나, 5개가 안 되거나, 기준 시각에 알 수 없던 봉을 뺐다 |
| `market.indices.<시장>.current_bar` | 거래일 09시가 지났는데 당일 봉이 없다 |
| `market.indices.KOSPI.open_high_low_volume` | 지수 일봉이 없어 `data/judge_cache/KOSPI.json`의 확정 종가로 대신했다 |

### 봉

| 필드 | 설명 |
|---|---|
| `timeframe` | `1D`는 `.cache/1D/<코드>.parquet`, `10m`은 `.cache/1m/<코드>.parquet`의 1분봉을 묶은 값 |
| `as_of` | 마지막 자료의 기준 시각 |
| `collected_at` | 캐시 파일을 저장한 시각 |
| `bars[].date`, `bars[].start` | 일봉의 날짜, 10분봉의 시작 시각 |
| `bars[].confirmed` | `false`면 봉이 끝나기 전의 값이다 |

1분봉 캐시의 거래량은 그날의 누적값이라 직전 분봉과의 차이로 되돌린다. 장 초반 분봉이 없어 차이를 알 수 없으면 그 봉의 `volume`은 `null`이다. 10분봉의 경계에서 분봉이 끊겨 두 봉의 거래가 섞이면 섞인 봉도 `null`이다. 거래가 없던 분과 누락된 분을 구별할 수 없으므로 거래가 드문 종목에서는 `null`이 많을 수 있다. 개수는 `missing`의 `stock.candles.volume`에 남긴다.

기준 시각에 알 수 없던 봉은 넣지 않고 개수를 `missing`의 `stock.candles`에 남긴다. 기준 시각 뒤의 봉과, 진행 중이었지만 기준 시각 뒤에 저장한 봉이 여기에 해당한다. 기준 시각 전에 끝난 봉은 나중에 저장했어도 값이 같으므로 쓴다. 60개가 안 되면 그 사유도 남긴다. 지수 봉도 같은 규칙을 따른다.

### 재무 산출 기준

`schema_version` 1.2부터 `stock.fundamentals`에 원시 재무를 구조화해 넣는다. 규칙 판정과 같은
`core/judge_data/convert.py`의 `parse_finance`를 쓰며, 시장 스냅샷의 별도 `fundamentals`와 섞지 않는다.
성장률·연속 흑자 같은 서버 파생 판단은 넣지 않는다.

| 항목 | 산출 근거 |
|---|---|
| `per`, `pbr`, `eps`, `dividend_yield` | integration 응답의 원천값 |
| `roe`, `debt_ratio`, `quick_ratio`, `op_margin`, `reserve_ratio` | 연간 재무 표의 최근 결산 기간 값(컨센서스 열 제외) |
| `latest_year` | 연간 재무 표의 최근 결산 기간 |
| `as_of` | integration·연간 재무 캐시 중 늦은 수집 시각 |

원본 응답이 없거나 오래됐거나 값이 전혀 없으면 키를 만들지 않고 `missing`에 `stock.fundamentals`를 남긴다.
일부 값만 없으면 그 항목만 `null`이다. `input_hash`에는 재무 수치와 `latest_year`를 포함하고 `as_of`는
제외한다. 재무가 없는 구형 입력의 해시는 그대로다. 수신한 판정의 `state`에 실제 재무 수치가 있으면
서버가 `fundamentals_injected`를 확정해 저장하고, 대표 색인에도 남긴다.

### 금지 필드 검사

상태의 키는 `ALLOWED_KEYS`에 있는 이름만 쓸 수 있다. 재무 키는 `stock.fundamentals` 아래 허용된 원시값 구조로만 쓸 수 있고, 다른 위치에 넣으면 거부한다. `find_forbidden_fields(state)`는 목록에 없는 키의 경로를 모든 깊이에서 찾는다. `ensure_raw_state(state)`는 하나라도 있으면 `ForbiddenFieldError`를 낸다. ATR, 손절폭, 손익비, 전략 점수, 감성, 보유 정보는 허용 목록에 없다.

이 검사는 키만 본다. 뉴스와 공시 원문에 들어 있는 단어는 검사하지 않는다.
