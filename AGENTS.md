# kospi-swing-scanner 작업 규칙

- 실행/구조/명령은 CLAUDE.md와 README.md, 배포는 docs/deploy.md 참조.
- 테스트: `.venv/bin/python -m pytest backtest_engine/tests/ tests/ -q` (날짜 의존 기존 실패 3건 제외 1313개 이상 통과), signal-web은 `npm test`(vitest), signal-api는 `pytest`.
- 정적 분석: `.venv/bin/ruff check . --exclude .venv`.
- 외부 네트워크 의존 코드는 mock 테스트 작성(실제 네이버 호출 금지).
- 한국어 응답·주석, technical term은 영어 유지.
- 현재 작업 지시서는 TASK.md, 진행 상태는 PROGRESS.md, 사용자 결정은 DECISIONS.md.

- 테스트 명령: .venv/bin/python -m pytest tests/test_llm_judgment.py tests/test_llm_state.py -q
