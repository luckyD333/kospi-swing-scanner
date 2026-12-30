#!/usr/bin/env bash
# 프로젝트 루트에서 공용 flock을 잡고 실행한다. 판정 실패 시에도 수집은 진행한다.
set -eu
hour=$(TZ=Asia/Seoul date +%H)
status=0
"$VENV_PYTHON" scripts/build_judge.py --data-dir data --cache-root .cache >> "$LOG_DIR/judge_intraday.log" 2>&1 || status=$?

# 08시에는 스크리너만 실행한다. 이후에는 기존 수집 주기와 timeframe을 유지한다.
if [[ $hour != 08 ]]; then
  "$VENV_PYTHON" scripts/collect.py --market ALL --cache-root .cache --timeframes "$@" >> "$LOG_DIR/collect_intraday.log" 2>&1
  "$VENV_PYTHON" cli.py --market ALL --strategy all --cache-root .cache --output-dir data --format signals_ui >> "$LOG_DIR/signals_intraday.log" 2>&1
fi
exit "$status"
