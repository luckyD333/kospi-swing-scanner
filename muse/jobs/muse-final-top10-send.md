---
id: muse-final-top10-send
title: 최종 추천 10종목 선정·전송
enabled: true
owner: goal:goal-6
mode: task
schedule:
  kind: interval
  timezone: Asia/Seoul
  at: 2026-12-29T09:45:00
  every: 1h
delivery:
  - chat_id: 16cbc3e5-9c84-4689-8c35-47d1297d595e
metadata:
  originating_chat_context_json: '{"chat_id":"63c0a022-6c4d-45ed-8ac6-c601335f771b","origin_provider":"main","chat_kind":"direct","event_kind":"message","require_mention":false,"device_id":"88f092cd-509e-479e-858c-109465154bc7"}'
  presentation_locale: ko-KR
---
최종 추천 10종목 선정 후 sigbora.com으로 전송하는 작업. 자산·보유 기준이 아니라 순수 종목 추천 형식이다. POST /api/muse-results는 최종 추천 10개 전용으로 유지하고, 종목별 분석(거장·전문가 각 12명)을 이 배열(picks)에 추가하지 않는다. 종목별 분석은 아래 별도 절차로 POST /api/stocks/{code}/analysis에 한 종목씩 전송한다.

접속 규격: 기본 주소 https://sigbora.com, 헤더 X-Sig-Bora-Token, 본문이 있으면 Content-Type: application/json. 토큰은 환경변수 SIG_BORA_INGEST_TOKEN 또는 파일 ~/workspace/private/sig-bora-ingest-token.txt에서 읽는다(값 출력 금지, 브라우저에 보내지 않는다). 본문은 UTF-8 JSON, 시각은 +09:00 ISO 8601.

실행 조건: 한국 거래일 08:45부터 15:45까지 매시 45분에 작업한다. 08:45 실행분은 장전 추천(전일 마감 데이터 기준), 15:45 실행분은 마감 확정본으로 16:10 전에 도착해야 한다. 휴장일·주말·그 외 시간이면 아무것도 하지 않고 조용히 종료한다. 휴장 여부는 앱 데이터의 marketStatus와 시세 시각으로 확인한다.

0. 가상매매 LLM pending 먼저 처리: gasang-jusig-maemae-aeb에서 pending 목록을 가져와 만료 전 항목을 docs/llm-agent.md pending 절차대로 필터→가격 판정해 결과를 돌려보낸다. 전 종목 판정은 VM 스크립트(sigbora-judge-loop, 08:15 전체·09:10~15:40 30분 증분)가 담당하므로 여기서 하지 않는다. 종목별 24인 분석의 누락 확인은 delta가 아니라 판정단 시간별 작업이 축소 대상 기준(핵심 조건 R1/R5/R3/R4 matched 또는 점수 60 이상 + AI 최종 10 합집합)으로 담당한다.

후보 수집:
1. artifact.invoke_action으로 jusig-panjeongdan의 screenuniverse를 실행해 거래량500∩시총500 유니버스 판정 결과(점수 상위, 핵심조합 충족)를 얻는다.
2. gasang-jusig-maemae-aeb의 getstate로 진입 예정 신호(50% 필터 통과 여부·추정 승률), 전문가 합의 최신 회의 결정, 거장 12명 회의 결정을 얻는다. 보유·잔고 정보는 논의와 페이로드에 쓰지 않는다.
3. 후보 풀 = 점수 상위 15종목 + 핵심조합 충족 + 50% 필터 통과 신호 + 전문가·거장 매수 결정 종목의 합집합(중복 제거, 최대 20종목).

LLM 필터·가격 판정 (후보 풀 확정 직후, 논의 전):
3-1. 후보마다 style=swing으로 LLM 필터·가격 판정을 호출한다. 절차와 지시문은 ~/workspace/apps/kospi-swing-scanner/docs/llm-agent.md, 계약은 docs/llm-judgments.md, API는 docs/llm-judgments-api.md를 따른다. 원시 상태는 GET https://sigbora.com/api/llm-state/{ticker}?timeframe=1D 로 받는다. 입력에 ATR·손절폭·손익비 등 가공 수치를 넣지 않는다. 없는 정보는 missing 사유로 표시된 그대로 두고 추정해 채우지 않는다.
3-2. 필터 판정(passed, win_prob, reason)을 먼저 호출하고, 결과와 관계없이 모든 후보에 가격 판정(action enter_now/limit_pullback/skip, entryPrice, chaseLimit, stopPrice, targetPrice, excludeCode, reason, win_prob)을 호출한다. 필터 탈락이거나 win_prob가 50 미만이어도 가격을 null로 보내지 않는다. skip이어도 진입한다면 쓸 entryPrice·chaseLimit·stopPrice·targetPrice와 excludeCode를 채우고, stopPrice < entryPrice < targetPrice를 지키며, 통과시키려고 win_prob를 올리지 않는다. 가능하면 Claude Code(~/.local/bin/claude)와 Codex(~/.local/bin/codex) CLI 세션에 나눠 맡기고, 한도·실패 시 Muse LLM 서브에이전트로 대체한다.
3-3. 후보마다 판정 결과를 POST https://sigbora.com/api/llm-judgments 로 전송한다(source="final", 통과와 탈락 모두, state 전체와 state_summary 포함, 인증은 X-Sig-Bora-Token 헤더, 토큰 값 출력 금지). 전송은 ~/workspace/stock-judge/sigbora/client.py의 request를 쓴다. 서버가 호가 보정·하드 캡·손익비 1.5·두 win_prob 50 이상을 다시 검증한다.
3-4. 응답의 passed가 true인 종목만 최종 논의에 넘긴다. 통과 종목이 10개 미만이면 통과분만으로 진행하고 탈락 종목을 채워 넣지 않는다. 통과 종목이 없으면 추천을 전송하지 않고 사유를 기록한다(빈 picks 전송 금지).
3-5. LLM 가격은 llm-judgments에만 넣는다. 추천 페이로드 picks[]의 entry/stop/target은 기존 방법으로 정하고 LLM 가격으로 바꾸지 않는다. picks[]의 win_prob에는 가격 판정의 win_prob를, filter_passed에는 true를 넣는다.

역할 agent 분석과 논의:
4. 전문가 12명(~/workspace/stock-judge/prompts/experts.md의 제목 그대로: 뉴스·이벤트, 퀀트·기술적 분석, 펀더멘털·재무, 수급·시장 흐름, 섹터·매크로, 리스크·반대 의견, 시장 분석가, 뉴스 분석가, 여론 분석가, 리서치 매니저, 중립형, 트레이더)과 거장 12명(~/workspace/stock-judge/prompts/masters.md의 제목 그대로: 마틴 럭, 고베르단 가잘라, 제이 로(J Law), 마크 미너비니, 제시 리버모어, 니콜라스 다바스, 윌리엄 오닐, 스탠리 드러켄밀러, 피터 린치, 벤저민 그레이엄, 찰리 멍거, 워런 버핏) 역할을 agent에 할당해 각 프롬프트를 그대로 적용하고 LLM 판정 통과 종목을 분석시킨다. 판정단은 규칙 판정 데이터로만 표시하므로 LLM 논의에 넣지 않는다. 가능하면 Claude Code와 Codex CLI 세션에 역할 그룹을 나눠 맡기고, 한도·실패 시 Muse LLM 서브에이전트로 대체한다. 각 agent는 종목별 입장과 근거를 낸다. 자료가 부족한 관점은 verdict를 "확인 불가"로 하고 reason에 부족한 자료와 이유를 적는다. 같은 사람을 중복으로 만들지 않는다.
5. 논의는 서로 대화하는 형식으로 구성한다: 발언 순서를 섞어 한 명씩 의견을 내고, 다음 발언자는 앞사람의 말을 이어받아 동의·반박·보완하며, 라운드를 반복한 뒤 의장이 최종 회의 결론으로 마무리한다. 전문가와 거장 판정은 분리해 각각의 논의와 최종 결론을 남긴다. 대화 턴은 실제 agent 분석 결과만으로 구성하고 지어내지 않는다.

최종 선정:
6. 의장이 LLM 판정 통과 종목에서 최대 10종목을 순위대로 확정한다. 근거는 규칙 점수·핵심조합, LLM 필터·가격 판정 통과와 win_prob, 전문가·거장 입장을 종합한다. 데이터가 없는 항목은 null로 두고 지어내지 않는다.
7. 종목마다 선정 이유(reason)와 반대 근거(counter)를 한국어로 쓴다. reason·counter·votes_detail·discussion·group_conclusions의 모든 문장에 보유 종목·평단·잔고·매수 수량·투표 수·2차 목표가를 쓰지 않는다. 공개 페이지에 실리는 문장이다.
8. 종목마다 votes_detail을 채운다: expert1(전문가 12명 이름, stance=for/against/neutral/hold), masters(거장 12명 이름, style=short/mid/long, stance 동일 체계), judges24는 빈 배열로 둔다. 각자 reason은 수집한 의견을 자르지 않고 그대로 쓴다. 회의 안건에 없던 그룹은 빈 배열로 두고 집계 필드는 null로 유지한다. 개인별 의견을 실제로 수집하지 못한 항목은 지어내지 말고 빈 배열로 둔다.
9. 종목마다 group_conclusions를 채운다: {expert, masters} 각각 해당 그룹 논의의 최종 결론 문장(한국어 1~3문장). judges는 null로 둔다. 보유 정보·투표 수·2차 목표가를 쓰지 않는다.
10. discussion 턴 목록을 페이로드에 넣는다(스키마는 docs/muse-results-api.md를 따르고, 스키마에 없으면 생략한다): [{speaker, role, stance, text, code}]. 마지막 턴은 의장의 최종 회의 결론으로 한다.

전송:
11. 페이로드를 ~/workspace/stock-judge/payload-latest.json에 쓰고, 스키마는 ~/workspace/apps/kospi-swing-scanner/docs/muse-results-api.md를 따른다(generated_at은 +09:00 ISO 8601, 숫자 필드는 JSON 숫자, 필수 generated_at과 picks[].rank/code/name/reason, 선택 price/entry/stop/target/score/win_prob/filter_passed/counter 등, picks는 LLM 판정 통과분 최대 10개, rank 1부터 중복 없음). edition 필드를 반드시 넣는다: 장중은 "intraday", 15:45 마감 확정본만 "close".
12. python3 ~/workspace/stock-judge/sigbora/send.py results ~/workspace/stock-judge/payload-latest.json 을 실행해 POST /api/muse-results로 전송한다. 오류 처리: 401 또는 503 muse_ingest_not_configured면 전송을 멈추고 알린다. 422면 원인을 고쳐 한 번만 다시 보낸다(forbidden_public_text는 걸린 문장만 고친다). 413이면 나눠서 보낸다. 응답 없음·5xx면 같은 본문을 다시 보낸다.
13. 전송 실패면 실패 사유만 기록하고 다음 주기에 최신본으로 재전송한다. 과거본 소급 전송은 하지 않는다.

종목별 분석 전송 (최종 종목만, muse-results 전송 뒤):
14. 최종 선정 종목마다 4번에서 실제로 생성한 거장 12명·전문가 12명 의견을 재사용해 분석 페이로드를 만든다. 의견을 새로 지어내거나 같은 사람을 중복 전송하지 않는다. 어느 한 그룹이라도 12명을 실제로 수집하지 못한 종목은 분석을 보내지 않고 누락으로 기록한다(판정단 시간별 작업이 축소 대상 기준으로 채운다). 최종 종목은 축소 분석 대상(핵심 조건 또는 점수 60 이상 + AI 최종 10)에 포함되므로, 최종 종목 분석은 매 회차 최신 의견으로 전송하며 시간별 작업의 장중 1시간 신선도 규칙과 충돌하지 않는다(시간별 작업은 generated_at 1시간 이내 종목을 다시 보내지 않는다).
15. 페이로드 필드는 generated_at(시간대 포함 분석 완료 시각, 미래 금지), summary·risks(각 최대 2,000자), agreement·disagreement(각 최대 1,500자), masters·experts(각 정확히 12개, 항목마다 name 60자·verdict 30자·reason 1,500자 이내), 선택 evidence(분석에 사용한 공시·뉴스 원문 근거 합쳐 최대 20건)만 쓴다. verdict는 매수/관망/매도/확인 불가처럼 30자 이내로 쓴다. 시세·5거래일 수급·일봉 차트·공시·뉴스 원시 데이터는 서버가 GET /api/stocks/{code}/snapshot과 /api/stocks/{code}/analysis/{section}(quote/flow/chart/disclosure/news)으로 직접 조회하므로 중복 전송하지 않는다.
16. evidence 한 건은 {kind: disclosure|news, title, url, published_at, source, section, clause, impact} 형식이다. 실제 원문에서 확인한 항목만 보내고, url은 공시 접수번호나 기사 ID가 드러나는 HTTPS 원문 주소, section은 공시 조항 위치 또는 뉴스 문단·소제목, clause는 해당 조항의 짧은 발췌, impact는 별도 해석으로 쓴다. 원문을 확인하지 못했으면 그 항목을 생략한다. 전문, 비공개 데이터, 계좌 정보, 내부 프롬프트, 보유 사실·평단·잔고·매수 수량·투표 수·2차 목표가는 보내지 않는다. 전송된 분석은 공개된다.
17. 종목마다 페이로드를 파일로 쓰고 python3 ~/workspace/stock-judge/sigbora/send.py analysis <code> <payload.json> 으로 POST /api/stocks/{code}/analysis에 한 종목씩 전송한다(code는 영문·숫자 6자리). 성공은 201이다. 같은 generated_at 재전송은 교체이며 evidence도 함께 보낸다. 409(오래된 분석)면 더 새로운 분석이 있는 것이므로 재전송하지 않는다. 422면 원인을 고쳐 한 번만 다시 보낸다. 401 또는 503 muse_ingest_not_configured면 전송을 멈추고 알린다. 응답 없음·5xx면 스크립트가 공개 GET /api/stocks/{code}/analysis로 저장 여부를 먼저 확인하고, 저장되지 않았을 때만 같은 본문을 다시 보낸다. 분석 전송 실패가 최종 추천 전송 결과를 바꾸지 않으며, 기존 주문과 정산에는 영향을 주지 않는다.
17-1. 종목별 분석 전송의 최종 성공/실패는 시간별 작업과 공유하는 ~/workspace/stock-judge/sigbora/analysis-failures.json 파일에 반영한다. 형식은 {종목코드: {consecutive_failures, last_failed_at, last_error}}만 쓰고, 보유 출처·보유 사실·평단·수량·잔고·투표 수·2차 목표가는 기록하지 않는다. 실패하면 consecutive_failures를 1 늘려 판정단 시간별 작업이 다음 회차 최우선으로 재시도하게 하고, 성공(201)하거나 409(더 새로운 분석 존재)면 그 종목 기록을 지운다. 401 또는 503 muse_ingest_not_configured로 전송을 멈춘 경우는 종목별 실패로 세지 않는다. 같은 종목이 연속 2회 이상 실패하면 보고에 종목코드·종목명·실패 사유를 명시한다.

보고: 채팅으로 짧게. 전송 성공 여부와 시각, 최종 종목 이름·순위, LLM 판정 통과/탈락 개수, 종목별 분석 전송 성공/누락/실패 개수만. 같은 종목이 연속 2회 이상 분석 전송에 실패했으면 종목코드·종목명·실패 사유를 명시한다. 실패하면 사유 한 줄. 실제 주문은 하지 않는다.
