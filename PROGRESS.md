# PROGRESS

## 끝난 단계
- 2026-12-28: 저장소 클론(~/workspace/apps/kospi-swing-scanner), 구조 확인. 서버 sigbora.com 응답 확인(/api/health ok, signals 2026-12-28 16:41 생성분).
- 2026-12-28: TASK.md 요구사항·설계 재작성(유니버스 500∩500, 규칙+LLM 논의, 전송 API). 승인 대기.

## 이전 진행 기록
- 사용자 승인 후 작업 브랜치 생성, 단위 0(Muse 앱 유니버스 변경)부터 진행.
- 2026-12-28: TASK v3 재작성(최종 추천 10종목 전송·표시, 50% 필터). 승인 대기.
- 2026-12-28: K1 수신 API 완료(커밋 6446ccd). Claude Code 작성, Codex 검토 지적 4건 재현 후 수정. signal-api pytest 116개 통과(기존 56+신규 60).
- 2026-12-28: K2 /judge 페이지 완료(커밋 55002bc). Codex 작성, Claude Code 검토 지적 5건 수정. vitest 75개·tsc·next build 통과, 로컬 API+웹 스모크(POST 401/201, GET /judge 200, 추천 렌더) 확인.
- 다음: PR 생성(부모, GitHub 커넥터), 병합·배포·서버 env(MUSE_INGEST_TOKEN, data/ 쓰기 권한)는 사용자. M3/M4 주기 작업 등록과 첫 전송은 배포 후.
- 2026-12-29: TASK v4 규칙 알고리즘 전체 이식 완료(브랜치 feat/judge-engine). U1 지표+조건50(809e7b0, 대조 160개), U2 조건식23·핵심4·개별조건50·점수·단계·계획·판정단24 규칙투표(6d66eb3, 대조 포함 952개), U3 수집·build_judge 배치·GET /api/judge-screen(73537ac, 검토 H1·M1~M4·L1·L2 수정, 판정 테스트 1059개·signal-api 133개), U4 /screen 스크리너(cbc7770, vitest 95개·tsc·build). 각 단위 Claude Code/Codex 작성·상호 검토, 테스트 직접 재실행.
- 다음: 부모가 push·PR·병합·배포. 서버 cron에 build_judge 등록(deploy/crontab.example 예시 추가됨), 실데이터 배치 1회 실행으로 /screen 표시 확인 필요(실호출 스모크 미실행).

## 2026-12-29 v5 V1~V5 완료

- V1 `5cb27a1` 전략 2·3·4·5 삭제
- V2 `316f6fe` 핵심 조합 4종 편입 및 500∩500 통일
- V3 `8488bd6` 모의매매 8계좌와 /api/performance
- V4 `90446ef` /performance 신설 및 ABOUT 차트 제거
- V5 미커밋(사용자 지시) 구 집계·API·테스트 제거, 마감 cron과 배포·복구 문서 정리
- 검증 결과는 전체 pytest 2,438 통과·8 skip·2 실패다. tests/test_signals_builder.py의 timeframe 필터와 1h fallback 중복 검사 실패는 V4 HEAD에서도 재현했다. signal-api pytest 144 통과, signal-web vitest 104 통과, tsc 통과. Ruff는 V4 400건에서 395건으로 감소했다.

## 다음 할 일

- [v5 배포 체크리스트](docs/deploy.md)에 따라 구 파일 삭제, cron 교체와 알림 설정, web 재빌드 및 두 서비스 재시작 후 첫 거래일 마감 순서·8계좌 동시 시작·/performance 표시를 확인한다.

## v6 시황·뉴스 페이지 (2026-12-29, feat/market-briefing)
- W1 `a138ee0`: POST/GET /api/muse-market, 이력 100건, dedup duplicate_news 메타 기록, docs/muse-market-api.md·guide.md. signal-api 163 passed.
- W2 `7a120ba`: /market 페이지(날짜 그룹 이력, 배지, 자체 마크다운 렌더러 HTML 차단), MenuRow 시황, /judge 상단 링크. vitest 124, tsc, build 통과.
- 작성·검토 모두 Codex(Claude 한도 소진, 검토 새 세션). push·병합·배포 미실행.
