---
id: sigbora-judge-loop-daily-start
title: sigbora 종목별 LLM 판정 스크립트 거래일 시작
enabled: true
owner: goal:goal-6
mode: task
schedule:
  kind: weekly
  timezone: Asia/Seoul
  time: 08:00:00
  dow: [Mon, Tue, Wed, Thu, Fri]
delivery:
  - chat_id: 16cbc3e5-9c84-4689-8c35-47d1297d595e
metadata:
  tags: [cron:exact-time]
  originating_chat_context_json: '{"chat_id":"16cbc3e5-9c84-4689-8c35-47d1297d595e","origin_provider":"main","chat_kind":"direct","event_kind":"message","require_mention":false,"device_id":"88f092cd-509e-479e-858c-109465154bc7"}'
  presentation_locale: ko-KR
---
sigbora 종목별 LLM 판정 스크립트 시작 작업. 실제 주문 금지.

접속 규격: 기본 주소 https://sigbora.com, 헤더 X-Sig-Bora-Token, 토큰은 환경변수 SIG_BORA_INGEST_TOKEN 또는 파일 ~/workspace/private/sig-bora-ingest-token.txt에서 읽는다(값 출력 금지, 브라우저에 보내지 않는다).

1. 거래일 확인: GET https://sigbora.com/api/llm-state/005930?timeframe=1D 의 calendar.is_trading_day를 확인한다. 휴장일·주말이면 아무것도 하지 않고 조용히 종료한다.
2. 거래일이면 VM 스크립트를 켠다: bash ~/workspace/stock-judge/sigbora/install.sh 실행(systemd 단위 재등록, VM 교체 복구 겸용) 후 systemctl start sigbora-judge-loop.service. 이미 실행 중이면 그대로 둔다.
3. systemctl is-active와 ~/workspace/stock-judge/sigbora/service.log 마지막 줄로 시작을 확인한다. 스크립트가 08:15 전체(mode=full), 이후 09:10부터 15:40까지 30분마다 증분(mode=delta) 판정·전송을 담당하고 15:40 실행 후 스스로 종료하므로 이후 개입하지 않는다.
4. 가상매매 LLM pending 처리는 이 스크립트가 하지 않는다(Space 액션 필요). 최종 추천 작업에서 처리한다.
5. 종목별 24인 분석(거장·전문가 각 12명, POST /api/stocks/{code}/analysis)은 이 스크립트가 하지 않는다. delta만으로는 분석 누락을 알 수 없으므로, 누락·갱신은 주식 판정단 시간별 작업이 GET /api/llm-judgments/targets?mode=full 기준으로 맡고, 최종 추천 종목은 최종 10종목 작업이 함께 전송한다. POST /api/muse-results는 최종 추천 10개 전용으로 유지한다.
보고: 시작 실패 시에만 짧게, 그 외 보고하지 않는다.
