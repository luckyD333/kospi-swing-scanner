#!/usr/bin/env bash
# 프로젝트 루트에서 cron의 공용 flock을 잡은 상태로 실행한다.
set -euo pipefail
export JUDGE_SCREEN_PATH=data/judge_screen.json

"$VENV_PYTHON" scripts/collect.py --market KOSPI --cache-root .cache >> "$LOG_DIR/collect.log" 2>&1

judge_ok=1
if ! "$VENV_PYTHON" scripts/build_judge.py --data-dir data --cache-root .cache >> "$LOG_DIR/judge.log" 2>&1; then
  judge_ok=0
  echo '[ERROR] build_judge 실패, 스캔 후 정산 차단' >> "$LOG_DIR/judge.log"
fi

if [[ ! -f weights.yml ]]; then
  echo '[WARNING] weights.yml 없음 → 후회값 미계산' >> "$LOG_DIR/signals.log"
fi
"$VENV_PYTHON" cli.py --strategy all --cache-root .cache --output-dir data --format signals_ui >> "$LOG_DIR/signals.log" 2>&1

# 이전 실행의 당일 파일이 남아 있어도 이번 판정 실패를 무시하지 않는다.
[[ "$judge_ok" == 1 ]] || exit 1
"$VENV_PYTHON" - >> "$LOG_DIR/judge.log" 2>&1 <<'PY'
from datetime import datetime
from zoneinfo import ZoneInfo

from core.judge_screen_file import load_judge_screen

today = datetime.now(ZoneInfo("Asia/Seoul")).strftime("%Y%m%d")
if load_judge_screen(target_date=today) is None:
    raise SystemExit("당일 판정 검증 실패, 정산 차단")
PY

"$VENV_PYTHON" scripts/paper_trade.py --data-dir data --cache-root .cache >> "$LOG_DIR/paper_trade.log" 2>&1
