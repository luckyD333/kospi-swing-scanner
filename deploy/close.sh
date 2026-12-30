#!/usr/bin/env bash
# 프로젝트 루트에서 cron의 공용 flock을 잡은 상태로 실행한다.
set -euo pipefail
export JUDGE_SCREEN_PATH=data/judge_screen.json

# --save-history: 마감 판정·입력·계획을 data/judge_history/YYYY-MM-DD.json 에 보존한다. 장중 배치와 배포는 쓰지 않는다.
"$VENV_PYTHON" scripts/build_judge.py --data-dir data --cache-root .cache --save-history >> "$LOG_DIR/judge.log" 2>&1
"$VENV_PYTHON" scripts/collect.py --market ALL --cache-root .cache >> "$LOG_DIR/collect.log" 2>&1

if [[ ! -f weights.yml ]]; then
  echo '[WARNING] weights.yml 없음 → 후회값 미계산' >> "$LOG_DIR/signals.log"
fi
"$VENV_PYTHON" cli.py --market ALL --strategy all --cache-root .cache --output-dir data --format signals_ui >> "$LOG_DIR/signals.log" 2>&1

"$VENV_PYTHON" - >> "$LOG_DIR/judge.log" 2>&1 <<'PY'
from datetime import datetime
from zoneinfo import ZoneInfo

from core.judge_screen_file import load_judge_screen

today = datetime.now(ZoneInfo("Asia/Seoul")).strftime("%Y%m%d")
if load_judge_screen(target_date=today) is None:
    raise SystemExit("당일 판정 검증 실패, 정산 차단")
PY

"$VENV_PYTHON" scripts/paper_trade.py --data-dir data --cache-root .cache >> "$LOG_DIR/paper_trade.log" 2>&1
# 스크리너 계획 원장. 실패해도 위의 계좌 정산은 끝난 상태이고, 다음 실행에서 빠진 날부터 이어서 정산한다.
"$VENV_PYTHON" scripts/plan_ledger.py --data-dir data --cache-root .cache >> "$LOG_DIR/plan_ledger.log" 2>&1
