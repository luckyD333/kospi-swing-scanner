---
id: sigbora-analysis-holiday-fill
title: sigbora 종목 분석 휴장일 채움
enabled: true
owner: goal:goal-6
mode: task
schedule:
  kind: daily
  timezone: Asia/Seoul
  time: 08:20:00
timeout_secs: 7200
delivery:
  - chat_id: 63c0a022-6c4d-45ed-8ac6-c601335f771b
metadata:
  tags: [cron:exact-time]
  originating_chat_context_json: '{"chat_id":"16cbc3e5-9c84-4689-8c35-47d1297d595e","origin_provider":"main","chat_kind":"direct","event_kind":"message","require_mention":false,"device_id":"88f092cd-509e-479e-858c-109465154bc7"}'
  presentation_locale: ko-KR
---
sigbora.com 종목 상세 AI 분석(거장 12명·전문가 12명) 휴장일 채움 작업. 매일 08:20 KST에 실행되지만, 실제 채움은 한국 증시 휴장일(주말·공휴일)에만 한다. 장중 작업(jusig-panjeongdan-hourly-report 매시 30분, muse-final-top10-send 매시 45분)과 시간대를 분리해 같은 종목을 동시에 보내지 않는다.

실행 조건 확인(가장 먼저):
- 주말이면 휴장일로 확정하고 아래 채움을 진행한다.
- 평일이면 앱 데이터의 marketStatus와 시세 시각, 한국거래소 휴장일 여부를 확인한다. 거래일이면 아무것도 하지 않고 조용히 종료한다(장중 작업이 담당). 휴장일임이 확정될 때만 채움을 진행한다. 거래일/휴장일 판단이 불확실하면 전송하지 않고 종료하되, 그 사실만 짧게 보고한다.

채움 범위: 축소 분석 대상(핵심 조건 R1/R5/R3/R4 핵심조합 matched 또는 점수 60 이상인 종목과 AI 최종 10 포함 종목의 합집합) 중 분석이 없는(누락) 종목만 채운다. 대상 외 종목은 분석을 채우거나 갱신하지 않고 기존 분석을 그대로 둔다. 휴장일에는 1시간 신선도 갱신은 하지 않는다. 회당 최대 30종목.

접속 규격: 기본 주소 https://sigbora.com, 헤더 X-Sig-Bora-Token, 본문이 있으면 Content-Type: application/json. 토큰은 환경변수 SIG_BORA_INGEST_TOKEN 또는 파일 ~/workspace/private/sig-bora-ingest-token.txt에서 읽는다(값 출력 금지, 브라우저에 보내지 않는다).

작업:
1. 대상 선별은 판정 데이터로 한다. GET https://sigbora.com/api/judge-screen 에서 stocks[] 중 matched에 R1/R5/R3/R4 중 하나가 있거나 score>=60인 종목을 고르고, GET https://sigbora.com/api/muse-results 최신(latest) picks 10종목과 합집합(중복 제거)을 분석 대상으로 확정한다. python3 ~/workspace/stock-judge/sigbora/send.py analysis-targets(mode=full)는 분석 존재 여부와 generated_at 확인용으로만 쓰고, 그 결과(universe/final/strategy/holding 전체)를 대상으로 삼지 않는다. 대상 종목 중 analysis-targets 결과에 없는 종목은 공개 GET /api/stocks/{code}/analysis 로 분석 존재 여부와 generated_at을 직접 확인한다. 기존 LLM 판정의 delta만으로는 분석 누락을 알 수 없으므로 delta를 쓰지 않는다. sources는 내부 우선순위 판단에만 쓰고, 공개 페이로드와 채팅 보고에 보유 출처나 보유 사실을 옮기지 않는다. 보유·전략·유니버스에 속한다는 이유만으로는 대상에 넣지 않는다.
2. 대상은 축소 대상 중 분석이 없는 종목 최대 30종목이다. 우선순위는 (0) 직전 회차 전송 실패 종목 중 이번 축소 대상에 포함된 종목(아래 실패 기록 파일 기준, 최우선 재시도), (1) 분석이 없는 누락 종목 전부(점수 높은 순, 최종 10 포함 종목 우선)이다. 실패 기록에 있는 종목이라도 이미 분석이 존재하면 재전송하지 않고 실패 기록에서 지운다. 대상 외 종목은 실패 기록에 있어도 채우지 않는다(기존 분석 그대로). 누락 종목이 없으면 전송하지 않고 조용히 종료한다. POST /api/muse-results는 최종 추천 10개 전용이므로 종목별 분석을 그 배열에 추가하지 않는다.
2-1. 전송 실패 기록은 장중 작업과 공유하는 ~/workspace/stock-judge/sigbora/analysis-failures.json 파일로 유지한다. 형식은 {종목코드: {consecutive_failures, last_failed_at, last_error}}만 쓰고, 보유 출처·보유 사실·평단·수량·잔고·투표 수·2차 목표가는 기록하지 않는다. 종목 전송이 최종 실패하면 consecutive_failures를 1 늘리고, 성공(201)하거나 409(더 새로운 분석 존재)면 그 종목 기록을 지운다. 401 또는 503 muse_ingest_not_configured로 전송을 멈춘 경우는 종목별 실패로 세지 않고 즉시 보고한다. 같은 종목이 연속 2회 이상 실패하면 채팅 보고에 종목코드·종목명·실패 사유를 명시한다.
3. 대상 종목마다 GET https://sigbora.com/api/llm-state/{code}?timeframe=1D 로 원시 상태를 받아 분석 입력으로 쓴다(인증은 X-Sig-Bora-Token, 토큰 값 출력 금지). 없는 정보는 missing 사유 그대로 두고 추정해 채우지 않는다. 시세·5거래일 수급·최대 60개 일봉·공시·뉴스는 서버가 GET /api/stocks/{code}/snapshot과 화면의 GET /api/stocks/{code}/analysis/{section}(quote/flow/chart/disclosure/news)으로 직접 조회하므로, 이 원시 데이터를 분석 페이로드에 중복 전송하지 않는다.
4. 종목별로 거장 12명(~/workspace/stock-judge/prompts/masters.md)과 전문가 12명(~/workspace/stock-judge/prompts/experts.md) 각각의 의견을 생성한다. 이름은 각 프롬프트 파일의 제목을 그대로 쓴다. 역할별로 묶어 Claude Code(~/.local/bin/claude)와 Codex(~/.local/bin/codex) CLI 세션에 나눠 맡기고, 한도·실패 시 Muse LLM 서브에이전트로 대체한다. 자료가 부족한 관점은 verdict를 "확인 불가"로 하고 reason에 부족한 자료와 이유를 적는다. 같은 사람을 중복 전송하지 않고, 의견을 지어내지 않는다.
5. 페이로드 필드는 generated_at(시간대 포함 분석 완료 시각, 미래 금지), summary·risks(각 최대 2,000자), agreement·disagreement(각 최대 1,500자), masters·experts(각 정확히 12개, 항목마다 name 60자·verdict 30자·reason 1,500자 이내), 선택 evidence(분석에 사용한 공시·뉴스 원문 근거 합쳐 최대 20건)만 쓴다. summary는 종합 판단, risks는 위험요인, agreement는 공통 의견, disagreement는 이견이다.
6. evidence 한 건은 {kind: disclosure|news, title, url, published_at, source, section, clause, impact} 형식이다. 실제 원문에서 확인한 항목만 보내고, url은 공시 접수번호나 기사 ID가 드러나는 HTTPS 원문 주소, section은 공시 조항 위치 또는 뉴스 문단·소제목, clause는 해당 조항의 짧은 발췌, impact는 별도 해석으로 쓴다. 원문을 확인하지 못했으면 그 항목을 생략한다. 전문, 비공개 데이터, 계좌 정보, 내부 프롬프트, 보유 사실·평단·잔고·매수 수량·투표 수·2차 목표가는 보내지 않는다. 전송된 분석은 공개된다.
7. 종목마다 페이로드를 파일로 쓰고 python3 ~/workspace/stock-judge/sigbora/send.py analysis <code> <payload.json> 으로 POST /api/stocks/{code}/analysis에 한 종목씩 JSON 전송한다(code는 영문·숫자 6자리). 성공은 201이다. 같은 generated_at 재전송은 교체이며 evidence도 함께 보낸다. 409(오래된 분석)면 더 새로운 분석이 있는 것이므로 재전송하지 않는다. 422면 원인을 고쳐 한 번만 다시 보낸다. 401 또는 503 muse_ingest_not_configured면 전송을 멈추고 알린다. 응답 없음·5xx면 스크립트가 공개 GET /api/stocks/{code}/analysis로 저장 여부를 먼저 확인하고, 저장되지 않았을 때만 같은 본문을 다시 보낸다. 종목별 최종 성공/실패는 2-1의 실패 기록 파일에 반영한다. 이 전송은 기존 주문과 정산에 영향을 주지 않는다.

보고: 누락이 남았거나(축소 대상 수·남은 누락 수) 전송 실패가 있을 때만 채팅으로 짧게 보고한다. 같은 종목이 연속 2회 이상 실패했으면 종목코드·종목명·실패 사유를 명시한다. 보유 출처 종목은 따로 표시하지 않는다. 누락이 모두 채워지고 실패가 없으면 보고하지 않는다. 실제 주문은 하지 않는다.
