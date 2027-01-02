# muse 배치 로직

sigbora.com으로 판정·추천·분석을 보내는 Muse 쪽 배치 로직 사본이다.
실제 실행은 Muse 작업 공간에서 이뤄지며, 이 폴더는 버전 관리와 복원을 위한 원본 기록이다.

## 구성

- `sigbora/` — 전송 클라이언트, LLM 판정, 판정 루프, 전송 헬퍼와 테스트
- `prompts/` — 거장 12명·전문가 12명 LLM 프롬프트
- `jobs/` — Muse 예약 작업 지시문 사본

## 예약 작업 대응표

| 파일 | 작업 ID | 주기 |
| --- | --- | --- |
| `jobs/muse-final-top10-send.md` | muse-final-top10-send | 거래일 매시 45분 (08:45~15:45) |
| `jobs/jusig-panjeongdan-hourly-report.md` | jusig-panjeongdan-hourly-report | 장중 매시 30분 |
| `jobs/muse-plan-judgments-send.md` | muse-plan-judgments-send | 평일 16:15 |
| `jobs/sigbora-analysis-holiday-fill.md` | sigbora-analysis-holiday-fill | 매일 08:20 (휴장일 채움) |
| `jobs/sigbora-judge-loop-daily-start.md` | sigbora-judge-loop-daily-start | 평일 08:00 |

## 수정 순서

1. 이 폴더를 고쳐 PR로 머지한다.
2. 머지된 내용을 실제 Muse 예약 작업과 실행 파일에 반영한다.
3. 저장소 사본과 실제 작업이 어긋나지 않게 유지한다.

토큰 값은 이 저장소에 넣지 않는다. 환경변수 `SIG_BORA_INGEST_TOKEN` 또는
Muse 작업 공간의 비공개 파일에서 읽는다. 전송 페이로드와 실패 기록 같은
실행 데이터도 저장소에 넣지 않는다.
