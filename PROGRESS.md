# PROGRESS

## v14 로딩 개선 전후 (로컬 측정)

| 항목 | 개선 전 | 개선 후 |
| --- | ---: | ---: |
| judge-screen 재조회 응답 본문 | 993,473B | 0B (304) |
| judge-screen 재조회 시간 | 21.64ms | 0.73ms |
| muse-results 홈용 | 113,173B | 1,694B |
| muse-results 시각용 | 113,173B | 93B |
| First Load JS 홈 | 126kB | 123kB |
| First Load JS 상세 | 125kB | 122kB |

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

## v8 PR1~PR5 (2026-12-29)
- PR1 표시 개선, PR2 ETF 스캔, PR3 AI 추천 이름표·채팅·보유정보 정리 준비, PR4 시황 합치기·30일 보관, PR5 논의 대화 턴 완료. 브랜치 feat/spec-pr1-pr4, push·배포·데이터 정리 실행은 부모 처리.
- ETF mock 측정: 206개 기준 최대 4.9분(요청당 200ms 가정), 운영 실측은 docs/intraday_measurement.md 명령으로.

## origin/main 병합 충돌 해결 (2026-12-29)
- 충돌 42건을 스냅샷 커밋 09721f8(로컬 ccce7c7과 같은 내용) 기준 3-way로 해결했다. PR1~PR5와 main 신규 4커밋(500∩500 공통 적용, 16:10 배치, F&G 추세·5일 평균, 타 사이트 지수)을 모두 유지한다. 주식은 판정 목록 전체를 쓰고 ETF는 `--market ALL`에서도 별도로 더하며, 시장 지표는 주식만으로 계산한다. 전략 2~5는 삭제 상태다. 해결 파일은 stage만 했고 커밋·push·배포는 하지 않았다.

## 2026-12-29 시황 페이지 색상

/market 전용 CSS로 네 섹션 제목, 날짜 선택·hover·focus, 뉴스 출처와 종류 배지, 브리핑 기준 일정 날짜를 구분했다. 본문과 표의 부호 있는 등락률을 상승 빨강·하락 파랑으로 표시하고 날짜·범위·코드 오탐 방지 테스트를 추가했다. WCAG 상대 휘도로 색상 대비를 확인했고 signal-web의 npm test 164개, npx tsc --noEmit, npm run build가 통과했다. Chromium에서 mock 데이터로 1440px와 390px 화면을 확인하고 ~/workspace/stock-judge/spec-pr/에 market-color-1440.png와 market-color-390.png를 저장했다.

### 2026-12-29 /market 색상 검토 후속 수정

코드 펜스 안의 원문을 보존하고 ▲·▼ 등락률에 공용 --gain·--loss를 적용했다. --canvas 대비는 각각 5.10:1, 5.38:1로 AA를 충족한다. 링크 없는 뉴스는 출처 배지를 생략한다. 연도 없는 점 표기는 괄호 또는 일 접미사가 있을 때만 날짜로 인식하고, 기준일과 가장 가까운 연도의 날짜로 정렬과 색상을 함께 결정한다.

회귀 테스트 7건에 지난달·연말연초 정렬과 일정 4구분 경계를 포함했다. signal-web npm test 171개, npx tsc --noEmit, npm run build 통과. 기존 Chromium mock으로 ~/workspace/stock-judge/spec-pr/의 market-color-1440.png와 market-color-390.png를 갱신하고 화면 넘침, 날짜 focus·hover, 해석 펼침과 모바일 표 스크롤을 확인했다.

## 2026-12-29 v9 첫 페이지 단계 후보
브랜치 feat/home-candidates. core_parts 노출(Claude 작성), 단계 후보 UI(Codex 작성), Claude 검토 지적 7건 수정(Codex). 확정 신호 아래 핵심조합 충족·신호 임박(조건 1개 부족)·준비 후보(2개 부족, 충족 0개 제외)·일반 관심 종목(임박·준비 없을 때 점수 상위) 표시, 단계별 최대 5개, 현황 요약 카드 위, 판정 시각·오래됨 경고, 조회 실패 시 후보 영역만 안내. 테스트: Python 전체 2,685 passed·8 skipped, signal-api 209, signal-web vitest 182·tsc·build 통과. 스크린샷 ~/workspace/stock-judge/spec-pr/home-candidates-{1440,390}.png (mock). push·배포는 부모 처리. 배포 시 signal-web 재빌드·재시작, core_parts는 다음 build_judge 배치부터 생성(즉시 보려면 배치 수동 실행), signal-api 재시작 불필요(파일 패스스루).

## 2026-12-29 v10 첫 페이지 재구성과 후보 탭 분리
signal-web의 현황 요약과 단계 목록을 /candidates로 이동하고 확정 종목 제외를 유지했다. 첫 페이지는 전략 신호 아래 AI 추천 상위 10개와 스크리너 70점 이상 전체를 표시한다. 종목 코드로 다른 출처 배지를 표시하고 조회 실패와 스캔 지연 시에도 독립적인 목록은 유지한다. 후보는 확정 종목 확인 실패 시 안내만 표시한다.
검증: signal-web npm test 194개 통과(mock), npx tsc --noEmit 통과, npm run build 통과(제한 환경에서 webpack 오류 후 네트워크 허용 재실행). API·Python·의존성 변경 없음.

## 2026-12-29 v11 첫 페이지 전략 신호 빈 상태 복구
브랜치 feat/home-empty-state. 활성 신호 0건일 때 필터 아래 AI 추천 앞에 조건 미충족 안내와 후보 탭 링크를 표시한다. 필터 결과만 0건인 경우 기존 문구와 초기화 동작을 유지했다.
검증: signal-web npm test -- --run 221개 통과(mock), npx tsc --noEmit --incremental false 통과.

## 2026-12-29 v12 sigbora 탭 메뉴
공통 MenuRow 맨 앞에 홈을 추가하고 FilterBar와 홈 조회 실패·지연 분기에 current="/"를 지정했다. 다른 다섯 탭에는 FilterBar가 없어 자체 필터를 그대로 유지했다. 상세 페이지는 활성 탭 없이 홈 링크를 표시한다.
signal-web에서 npm test -- --run 226개 통과(mock), npx tsc --noEmit --incremental false 통과. 메뉴 순서, 활성 표시, 홈 전용 필터와 오류 화면을 검증했다.

## 2026-12-29 v13 sigbora 홈 단일 그리드
HomeSections를 제거하고 page에서 홈에 필요한 muse·screen 필드만 CatalogClient에 전달한다. 표시 가능한 신호를 먼저 선별한 뒤 종목 코드의 대소문자를 통일해 병합한다. 대표 데이터와 클릭 경로는 신호(/signals/{ticker}), AI(/judge), 스크리너(/screen) 순이다.
자산·전략·시간축이 모두 전체일 때만 AI·스크리너 단독 카드를 추가한다. 가격은 진입가 오름차순이며 정렬 지표가 없는 카드는 뒤에서 기존 순서를 유지한다. 신호 조회 실패·지연에도 다른 출처의 카드는 유지한다.
검증 결과 signal-web npm test -- --run 19개 파일 226개 테스트 통과(mock), npx tsc --noEmit --incremental false 및 git diff --check 통과.

### 2026-12-29 Claude Code 검토 후속 수정
- catalog에서 선택 시간축의 대표 신호로 숨김을 판단한다. 전체 필터에서 전부 숨김이면 후보 링크를 제공하고 필터 적용 시 초기화를 유지한다.
- home-grid에서 필터와 무관하게 출처와 제외 경고를 병합한다. AI와 스크리너가 겹치면 AI 이동 경로와 매매 계획을 유지하고 점수는 스크리너 값을 사용한다.
- 스크리너 목표가 추정 표시, 현재가 단위 통일, 최신·오래된 데이터의 기준 시각 안내를 적용했다.
- display와 home-grid에 7건의 회귀 검증을 추가·보강했다. signal-web npm test -- --run 19개 파일 232건 통과(mock). TypeScript 검사와 git diff --check 통과.
