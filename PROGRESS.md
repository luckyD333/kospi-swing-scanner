# PROGRESS

## 끝난 단계
- 2026-12-28: 저장소 클론(~/workspace/apps/kospi-swing-scanner), 구조 확인. 서버 sigbora.com 응답 확인(/api/health ok, signals 2026-12-28 16:41 생성분).
- 2026-12-28: TASK.md 요구사항·설계 재작성(유니버스 500∩500, 규칙+LLM 논의, 전송 API). 승인 대기.

## 다음 할 일
- 사용자 승인 후 작업 브랜치 생성, 단위 0(Muse 앱 유니버스 변경)부터 진행.
- 2026-12-28: TASK v3 재작성(최종 추천 10종목 전송·표시, 50% 필터). 승인 대기.
- 2026-12-28: K1 수신 API 완료(커밋 6446ccd). Claude Code 작성, Codex 검토 지적 4건 재현 후 수정. signal-api pytest 116개 통과(기존 56+신규 60).
- 2026-12-28: K2 /judge 페이지 완료(커밋 55002bc). Codex 작성, Claude Code 검토 지적 5건 수정. vitest 75개·tsc·next build 통과, 로컬 API+웹 스모크(POST 401/201, GET /judge 200, 추천 렌더) 확인.
- 다음: PR 생성(부모, GitHub 커넥터), 병합·배포·서버 env(MUSE_INGEST_TOKEN, data/ 쓰기 권한)는 사용자. M3/M4 주기 작업 등록과 첫 전송은 배포 후.
