---
id: jusig-panjeongdan-hourly-report
title: 주식 판정단 장중 시간별 보고
enabled: true
owner: goal:goal-6
mode: task
schedule:
  kind: interval
  timezone: Asia/Seoul
  at: 2026-12-30T09:30:00
  every: 1h
delivery:
  - chat_id: 63c0a022-6c4d-45ed-8ac6-c601335f771b
metadata:
  originating_chat_context_json: '{"chat_id":"16cbc3e5-9c84-4689-8c35-47d1297d595e","origin_provider":"main","chat_kind":"direct","event_kind":"message","require_mention":false,"device_id":"88f092cd-509e-479e-858c-109465154bc7"}'
  presentation_locale: ko-KR
---
주식 판정단 앱(slug: jusig-panjeongdan) 시간별 확인 보고. 매시 30분에 실행된다(최종 10종목 전송 45분과 번갈아 갱신).

실행 조건: 한국 거래일 장중(평일 09:00~15:30 KST)에만 작업하고 보고한다. 휴장일·주말·장외 시간이면 아무것도 하지 않고 조용히 종료한다(휴장일 분석 채움은 별도 작업 sigbora-analysis-holiday-fill이 담당한다). 휴장 여부는 앱 데이터의 marketStatus와 시세 시각으로 확인하고, 오래된 종가 기준이면 보고하지 않는다.

작업:
1. artifact.invoke_action으로 jusig-panjeongdan의 getstate를 호출해 켜진 조건식, 관심종목, 보유를 확인한다.
2. screenwatchlist로 관심종목 스크리닝을 실행한다. 공통 제외 조건(당일 +8%↑ 급등, 20일선 이격 +10%↑, RSI 70↑, 동전주 1,000원 미만, 거래대금 부족, 악재 공시)을 적용하고, 관리종목·투자주의환기·스팩·우선주는 확인 불가로 표시한다.
3. screenuniverse로 거래량 상위 500 ∩ 시가총액 상위 500 유니버스 전종목 판정을 실행한다.
4. getmarket으로 시황 지표·헤드라인을 최신화한다. 야간선물은 조회 불가로 표시한다.
5. 관심종목이 있으면 analyzestock으로 판정을 갱신한다.
6. 시황을 sigbora.com으로 전송한다. 접속 규격: 기본 주소 https://sigbora.com, 헤더 X-Sig-Bora-Token, 본문이 있으면 Content-Type: application/json. 토큰은 환경변수 SIG_BORA_INGEST_TOKEN 또는 파일 ~/workspace/private/sig-bora-ingest-token.txt에서 읽는다(값 출력 금지, 브라우저에 보내지 않는다). 페이로드를 ~/workspace/stock-judge/market-payload-latest.json에 쓰고 python3 ~/workspace/stock-judge/sigbora/send.py market ~/workspace/stock-judge/market-payload-latest.json 으로 POST /api/muse-market에 전송한다. 형식은 여섯 필드만: generated_at(+09:00 ISO 8601), source="muse", kind(premarket 장전/intraday 장중/close 마감), title, body_markdown(200KB 이하), news_items([{title,url}], 없으면 []). 다른 필드는 넣지 않는다. 장중에는 직전 전송 뒤에 새로 나온 내용만 보내고, 새 내용이 없으면 보내지 않는다. 본문은 공통 소제목 "시장 해석", "주요 뉴스", "다가오는 일정"을 쓰고 핵심 지표 표는 넣지 않는다. 주요 뉴스는 신규 뉴스만 개별 기사 주소와 함께 싣는다. 보유 종목·평단·잔고·매수 수량·투표 수·2차 목표가를 본문에 쓰지 않는다. 시황 본문은 서버가 검사하지 않으므로 보내기 전에 직접 확인한다. 오류 처리: 401 또는 503 muse_ingest_not_configured면 전송을 멈추고 알린다. 422면 원인을 고쳐 한 번만 다시 보낸다. 응답 없음·5xx면 GET /api/muse-market으로 저장 여부를 먼저 확인한다.

종목별 24인 분석 누락·갱신 (sigbora 종목 상세 연동):
분석 대상은 핵심 조건(R1/R5/R3/R4 핵심조합 matched) 또는 점수 60 이상인 종목과 AI 최종 10 포함 종목의 합집합만으로 축소한다. 그 외 종목은 분석을 갱신하지 않고 기존 분석을 그대로 둔다.
보장 목표: 위 축소 대상 전 종목에 분석이 존재하고, 장중에는 generated_at 기준 1시간 이내 신선도를 유지한다.
7. 대상 선별은 판정 데이터로 한다. GET https://sigbora.com/api/judge-screen 에서 stocks[] 중 matched에 R1/R5/R3/R4 중 하나가 있거나 score>=60인 종목을 고르고, GET https://sigbora.com/api/muse-results 최신(latest) picks 10종목과 합집합(중복 제거)을 이번 실행의 분석 대상으로 확정한다. python3 ~/workspace/stock-judge/sigbora/send.py analysis-targets(mode=full)는 분석 존재 여부와 generated_at 확인용으로만 쓰고, 그 결과(universe/final/strategy/holding 전체)를 대상으로 삼지 않는다. 대상 종목 중 analysis-targets 결과에 없는 종목은 공개 GET /api/stocks/{code}/analysis 로 분석 존재 여부와 generated_at을 직접 확인한다. 기존 LLM 판정의 delta만으로는 24인 분석 누락을 알 수 없으므로 이 단계에서는 delta를 쓰지 않는다. sources는 내부 우선순위 판단에만 쓰고, 공개 페이로드와 채팅 보고에 보유 출처나 보유 사실을 옮기지 않는다. 보유·전략·유니버스에 속한다는 이유만으로는 대상에 넣지 않는다.
8. 이번 실행 대상은 최대 30종목으로 제한한다. 우선순위는 (0) 직전 회차 전송 실패 종목 중 이번 축소 대상에 포함된 종목(아래 실패 기록 파일 기준, 다음 회차 최우선 재시도), (1) 분석이 없는 누락 종목 전부(점수 높은 순, 최종 10 포함 종목 우선), (2) generated_at이 1시간보다 오래된 종목 중 가장 오래된 순이다. generated_at이 1시간 이내인 종목은 다시 보내지 않는다. 실패 기록에 있는 종목이라도 이미 분석이 존재하고 1시간 이내로 신선하면 재전송하지 않고 실패 기록에서 지운다. 대상 외 종목은 실패 기록에 있어도 분석을 갱신하지 않는다(기존 분석 그대로). 해당 종목이 없으면 분석 전송을 하지 않는다. POST /api/muse-results는 최종 추천 10개 전용이므로 종목별 분석을 그 배열에 추가하지 않는다.
8-1. 전송 실패 기록은 ~/workspace/stock-judge/sigbora/analysis-failures.json 파일로 회차 간 유지한다. 형식은 {종목코드: {consecutive_failures, last_failed_at, last_error}}만 쓰고, 보유 출처·보유 사실·평단·수량·잔고·투표 수·2차 목표가는 기록하지 않는다. 종목 전송이 최종 실패하면 consecutive_failures를 1 늘리고, 성공(201)하거나 409(더 새로운 분석 존재)면 그 종목 기록을 지운다. 401 또는 503 muse_ingest_not_configured로 전송을 멈춘 경우는 종목별 실패로 세지 않고 즉시 보고한다. 같은 종목이 연속 2회 이상 실패하면 채팅 보고에 종목코드·종목명·실패 사유를 명시한다.
9. 대상 종목마다 GET https://sigbora.com/api/llm-state/{code}?timeframe=1D 로 원시 상태를 받아 분석 입력으로 쓴다(인증은 X-Sig-Bora-Token, 토큰 값 출력 금지). 없는 정보는 missing 사유 그대로 두고 추정해 채우지 않는다. 시세·5거래일 수급·최대 60개 일봉·공시·뉴스는 서버가 GET /api/stocks/{code}/snapshot과 화면의 GET /api/stocks/{code}/analysis/{section}(quote/flow/chart/disclosure/news)으로 직접 조회하므로, 이 원시 데이터를 분석 페이로드에 중복 전송하지 않는다.
10. 종목별로 거장 12명(~/workspace/stock-judge/prompts/masters.md)과 전문가 12명(~/workspace/stock-judge/prompts/experts.md) 각각의 의견을 생성한다. 이름은 각 프롬프트 파일의 제목을 그대로 쓴다. 역할별로 묶어 Claude Code(~/.local/bin/claude)와 Codex(~/.local/bin/codex) CLI 세션에 나눠 맡기고, 한도·실패 시 Muse LLM 서브에이전트로 대체한다. 자료가 부족한 관점은 verdict를 "확인 불가"로 하고 reason에 부족한 자료와 이유를 적는다. 같은 사람을 중복 전송하지 않고, 의견을 지어내지 않는다.
11. 페이로드 필드는 generated_at(시간대 포함 분석 완료 시각, 미래 금지), summary·risks(각 최대 2,000자), agreement·disagreement(각 최대 1,500자), masters·experts(각 정확히 12개, 항목마다 name 60자·verdict 30자·reason 1,500자 이내), 선택 evidence(분석에 사용한 공시·뉴스 원문 근거 합쳐 최대 20건)만 쓴다. summary는 종합 판단, risks는 위험요인, agreement는 공통 의견, disagreement는 이견이다.
12. evidence 한 건은 {kind: disclosure|news, title, url, published_at, source, section, clause, impact} 형식이다. 실제 원문에서 확인한 항목만 보내고, url은 공시 접수번호나 기사 ID가 드러나는 HTTPS 원문 주소, section은 공시 조항 위치 또는 뉴스 문단·소제목, clause는 해당 조항의 짧은 발췌, impact는 별도 해석으로 쓴다. 원문을 확인하지 못했으면 그 항목을 생략한다. 전문, 비공개 데이터, 계좌 정보, 내부 프롬프트, 보유 사실·평단·잔고·매수 수량·투표 수·2차 목표가는 보내지 않는다. 전송된 분석은 공개된다.
13. 종목마다 페이로드를 파일로 쓰고 python3 ~/workspace/stock-judge/sigbora/send.py analysis <code> <payload.json> 으로 POST /api/stocks/{code}/analysis에 한 종목씩 JSON 전송한다(code는 영문·숫자 6자리). 성공은 201이다. 같은 generated_at 재전송은 교체이며 evidence도 함께 보낸다. 409(오래된 분석)면 더 새로운 분석이 있는 것이므로 재전송하지 않는다. 422면 원인을 고쳐 한 번만 다시 보낸다. 401 또는 503 muse_ingest_not_configured면 전송을 멈추고 알린다. 응답 없음·5xx면 스크립트가 공개 GET /api/stocks/{code}/analysis로 저장 여부를 먼저 확인하고, 저장되지 않았을 때만 같은 본문을 다시 보낸다. 종목별 최종 성공/실패는 8-1의 실패 기록 파일에 반영한다(실패 종목은 다음 회차 최우선 재시도 대상이 된다). 상세 화면은 분석이 null이면 대기 중으로 표시하고, 이 전송은 기존 주문과 정산에 영향을 주지 않는다.

보고: 채팅으로 핵심만 짧게. 조회 시각, 유니버스 크기·판정 완료 수, 타점 점수 상위 5종목(종목명·현재가·등락률·점수·판정·진입·손절·목표·손익비), 핵심 조합 R1/R5/R3/R4 충족 종목, 관심종목 판정 변화, 시황 3줄, 시황 전송 성공 여부, 종목별 분석 축소 대상 수·누락 수·1시간 초과 수·이번 전송 성공/실패 개수(개수만, 보유 출처 종목은 따로 표시하지 않는다). 같은 종목이 연속 2회 이상 분석 전송에 실패했으면 종목코드·종목명·실패 사유를 보고에 명시한다. 변화가 없으면 짧게 보고한다. 실제 주문은 하지 않는다.
