---
id: muse-plan-judgments-send
title: sigbora 마감 계획 판정 전송
enabled: true
owner: goal:goal-6
mode: task
schedule:
  kind: weekly
  timezone: Asia/Seoul
  time: 16:15:00
  dow: [Mon, Tue, Wed, Thu, Fri]
delivery:
  - chat_id: 16cbc3e5-9c84-4689-8c35-47d1297d595e
metadata:
  tags: [cron:exact-time]
  originating_chat_context_json: '{"chat_id":"16cbc3e5-9c84-4689-8c35-47d1297d595e","origin_provider":"main","chat_kind":"direct","event_kind":"message","require_mention":false,"device_id":"88f092cd-509e-479e-858c-109465154bc7"}'
  presentation_locale: ko-KR
---
sigbora 마감 계획 판정 작업. 주문에는 반영하지 않고 승인·축소·거부 기록만 남긴다.

접속 규격: 기본 주소 https://sigbora.com, 헤더 X-Sig-Bora-Token, 본문이 있으면 Content-Type: application/json. 토큰은 환경변수 SIG_BORA_INGEST_TOKEN 또는 파일 ~/workspace/private/sig-bora-ingest-token.txt에서 읽는다(값 출력 금지). 본문은 UTF-8 JSON, 시각은 +09:00 ISO 8601.

실행 조건: 한국 거래일 16:10 이후 1회. 휴장일·주말이면 조용히 종료한다.

절차:
1. GET https://sigbora.com/api/plan-candidates 로 마감본 계획 후보와 input_hash를 읽는다. date가 오늘이 아니면 몇 분 뒤 다시 조회한다(마감본 생성 대기). 후보가 없으면 종료한다.
2. 후보 종목을 Claude Code(~/.local/bin/claude)와 Codex(~/.local/bin/codex) CLI 세션에 나눠 맡겨 판정시킨다. 한도·실패 시 Muse LLM 서브에이전트로 대체한다. 각 종목에 계획(진입·손절·목표·손익비), 단계, 점수, 핵심조합, 조건 충족, 수급 정보를 주고 decision(approve/reduce/reject)과 근거(reason)를 받는다. 새 가격을 제안하지 않는다. 보유 종목·평단·잔고·매수 수량·투표 수·2차 목표가를 근거에 쓰지 않는다.
3. POST https://sigbora.com/api/plan-judgments 에 {"date": "...", "judgments": [{code, decision, reason, judged_at, model, prompt_version, input_hash}]}로 deadline 전에 전송한다. 스키마는 ~/workspace/apps/kospi-swing-scanner/docs/plan-judgments-api.md를 따른다.
4. 오류 처리: 401 또는 503 muse_ingest_not_configured면 전송을 멈추고 알린다. 422면 원인을 고쳐 한 번만 다시 보낸다(forbidden_public_text는 걸린 문장만 고친다). 413이면 나눠서 보낸다. 응답 없음·5xx면 같은 본문을 다시 보낸다. 409면 이미 다른 판정이 접수된 것이므로 재전송하지 않는다.
5. 보고: 채팅으로 짧게. 전송 성공 여부, 판정 종목 수와 승인·축소·거부 개수만.
