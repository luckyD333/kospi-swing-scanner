# 종목 상세 P0 — Muse 배치 지시문 변경 필요분

이 문서는 예약 작업·실행 파일을 직접 고치지 않고, `muse/` 폴더 PR로 먼저 머지한 뒤
실제 예약 작업과 실행 파일에 반영하기 위한 변경 지시문이다.
서버 계약은 `docs/llm-judgments.md`(재무 산출 기준), `docs/llm-judgments-api.md`(공시 보류·상세 계약),
`docs/muse-stock-analysis.md`(panel)를 따른다.

## 적용 순서

1. 서버 P0가 먼저 배포돼야 한다. 구형 서버는 `fundamentalsInjected`와 재무 키를 strict 검증으로
   거부(422)하므로, 서버 배포 전에 신규 필드를 전송하지 않는다.
2. 이 문서가 `muse/` PR로 머지된 뒤에만 실제 예약 작업·실행 파일에 반영한다.
3. 구형 판정·분석은 재작성하지 않는다. 신규 판정부터 적용한다.

## LLM 판정 배치

- `GET /api/llm-state/{ticker}`의 `state`를 그대로 판정 입력과 전송 본문에 쓴다.
  schema 1.2의 `stock.fundamentals`가 있으면 지우지 않는다. 재무 수치를 임의로 만들거나
  다른 위치에 옮기지 않는다.
- 재무가 `missing`에 있으면 재무 없이 판정한다. 서버는 실제 재무 수치가 든 state만
  `fundamentals_injected=true`로 기록한다.
- `input_hash`는 `targets`에서 받은 값을 그대로 복사한다. 재무 수치가 바뀌면 해시가 바뀌어
  `input_changed`로 다시 대상이 될 수 있다.
- 공시 보류(`disclosure_unreviewed`) 종목은 최신 state를 다시 받아
  `state.stock.disclosures`에 해당 공시가 포함된 상태로 재판정해야 보류가 해제된다.
  공시 입력이 없는 재판정은 보류를 유지한다.
- batch 성공 기준: HTTP 200 + `status=ok` + `failed_count=0` + 모든 항목
  `stored`/`duplicate`. `partial`이면 항목별 실패를 분리해 기록한다.
  전부 `duplicate`인 요청만으로 신규 계약 전환 성공을 선언하지 않는다.
- 단건 전송 성공은 201이며 `duplicate` 여부를 확인한다.

## 종목별 panel(거장·전문가) 배치

- 실제 재무 입력을 사용한 경우에만 `fundamentalsInjected: true`를 보낸다.
  재무를 보지 않았으면 생략하거나 `false`를 보낸다. 서버는 구형 전송본을 `false`로 정규화한다.
- 성공은 201이며, 전송 후 `GET /api/stocks/{code}/analysis`의 `fundamentalsInjected`가
  실제 주입 여부와 같은지 확인한다. 오래된 분석은 409로 기존 최신본이 유지된다.

## 보고

실제 변경 작업명, 변경 시각, panel 201/409 결과, batch 항목별 결과와 신규 판정 반영 여부를
보고한다. 예약 작업을 이 문서 머지 전에 직접 수정하지 않는다.
