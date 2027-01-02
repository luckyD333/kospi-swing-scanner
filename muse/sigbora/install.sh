#!/bin/bash
# VM 교체 후 복구: 이 스크립트를 한 번 실행하면 systemd 서비스가 다시 등록된다.
# /etc/systemd/system 은 VM 교체 시 사라지지만 홈(~/workspace)은 유지된다.
# 루프는 거래일 하루만 돌고 15:40 실행 후 스스로 종료하므로 부팅 시 자동
# 시작(enabled)으로 두지 않는다. 거래일 아침에 시작 명령으로 켠다:
#   sudo systemctl start sigbora-judge-loop.service
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
cp "$DIR/sigbora-judge-loop.service" /etc/systemd/system/
systemctl daemon-reload
systemctl disable sigbora-judge-loop.service 2>/dev/null || true
echo "등록 완료: sigbora-judge-loop.service (시작: sudo systemctl start sigbora-judge-loop.service)"
