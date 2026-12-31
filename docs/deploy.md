# DigitalOcean VM 배포 가이드

이 가이드는 DigitalOcean Droplet(Ubuntu 22.04)에 KOSPI Swing Scanner를 배포하는 전체 절차를 다룹니다.

---

## 배포 체크리스트

- [ ] 배치와 API가 같은 SQLite DB를 사용하는지, API 계정으로 DB와 디렉터리에 쓸 수 있는지 확인한다. 기존 DB, 계좌와 원장, 호환 파일을 보존한다.
- [ ] [운영 예시](../deploy/crontab.example)와 `crontab -l`을 대조한다. 마감 작업은 평일 16:10 KST에 한 번만 등록한다. 예시에는 메일 수신 주소가 없으므로 실행 줄보다 위에 `MAILTO=<운영자 메일 주소>`를 추가하고 메일이 오는지 테스트한다. 메일을 쓸 수 없으면 외부 모니터로 마지막 정산일이 당일인지 확인한다.
- [ ] 재배포 후 API와 웹을 확인한다. 마감 후에는 가상 계좌와 계획 원장의 마지막 정산일을 각각 확인한다.
- [ ] **최초 계좌 생성일에만** 아래 검사로 8개 계좌의 시작일과 초기 자본을 확인한다. 이후에는 `started_at`이 최초 거래일로 유지된다.

```bash
jq -e --arg day "$(TZ=Asia/Seoul date +%F)" '
  .started_at == $day and .last_run_date == $day and
  (.accounts | length == 8) and
  all(.accounts[]; .initial_capital == 50000000 and .equity_curve[0].date == $day)
' data/paper_trading.json
```

<a id="v5-recovery"></a>
### 마감 실패 알림과 수동 복구

1. 마감 체인이 실패하면 cron이 stderr 출력을 메일로 보냅니다. judge.log, collect.log, signals.log, paper_trade.log, plan_ledger.log 순으로 원인을 확인합니다. 판정 실패, 판정 파일 검증 실패 또는 개별 전략 오류가 있으면 정산 전에 실패로 종료합니다.
2. **당일 KST 자정 전**에 당일 신호와 마감 후 저장된 확정 일봉을 확인합니다. 원인을 해결한 뒤 프로젝트 루트에서 cron과 같은 VENV_PYTHON과 LOG_DIR를 export하고 `flock /tmp/kospi-scanner.lock bash deploy/close.sh`를 실행하고 last_run_date를 확인합니다. 이미 정산한 날은 변경 없이 종료합니다.
3. **기존 계좌에서 거래일을 건너뛰면 다음 거래일 실행도 중단됩니다.** 자동 실행을 중지하고 DB와 호환 파일, 입력을 백업한다. 별도 복구 환경에서 직전 정상 상태와 누락일별 신호, Muse 이력, 판정 캐시, 확정 일봉을 복원한다. `SIGBORA_DB_PATH`와 `MUSE_DATA_DIR`이 운영 경로를 가리키지 않는지 확인한 뒤 해당 날짜의 입력으로 `scripts/paper_trade.py --date YYYY-MM-DD`를 거래일 순서대로 실행한다. 계좌와 거래 내역, DB와 호환 파일의 일치를 대조한 뒤 복구본 반영과 cron 재개를 결정한다. 입력이 없으면 날짜를 임의로 바꾸거나 계좌를 삭제하지 않는다.

## 0. 데이터 흐름 (SSOT)

기본 저장 모드에서는 배치가 `data/sigbora.sqlite3`에 판정·시장 스냅샷·신호 문서를 쓰고, signal-api가 요청 시 문서를 조합한다. 봉은 `.cache/`에 Parquet으로 보관한다. 전체 [저장 구조와 운영 주기](architecture.md)를 참고한다.

```text
판정 → 시장 수집 → 스캔 → 당일 판정 검증 → 가상 계좌 → 계획 원장
           ↓          ↓
      시장 스냅샷    전략 신호     외부 판정·추천·수정 → 종목별 최종 값
           └──────────┴──────── SQLite ──────────────────┘
                                  ↓
                        signal-api (8000)
                                  ↓
                        signal-web (3000)
```

nginx는 `/api/`를 signal-api로, `/`를 signal-web으로 전달한다. 장중에는 최신 스냅샷의 현재가와 재무·수급 정보를 조회에 반영한다. 정산은 마감 배치에서만 실행한다.

**저장 위치와 누락 시 동작**

- `data/sigbora.sqlite3` — 배치가 만드는 저장소. signal-api 는 신호·시장 스냅샷·판정 세 문서를 여기서만 읽습니다. 없거나 비면 아래 세 호환 파일이 남아 있어도 그 파일이 없을 때와 같은 응답입니다. 조회는 이 파일을 만들지 않으므로 배치를 먼저 실행해야 합니다(`deploy/deploy.sh` 와 `deploy/close.sh` 가 그 순서입니다).
- `data/signals.json` — Job B 산출물의 호환 파일. 신호 문서가 없으면 `/api/signals` 가 `503 signals_not_generated` 반환.
- `data/market_snapshot.json` — Job A 산출물의 호환 파일. 시장 스냅샷 문서가 없으면 fundamentals/flow overlay skip(stale 데이터 노출).
- `data/paper_trading.json` — 8계좌의 누적 상태. `/api/performance`로 조회하며 재배포 시 보존합니다.
- `data/judge_screen.json` — Job H 산출물의 호환 파일. 판정 문서가 없으면 `/api/judge-screen` 이 `status: "empty"` 를 반환. 스키마는 [judge-screen-api.md](./judge-screen-api.md).
- `data/judge_cache/` — Job H 의 종목별 네이버 응답 캐시. 지워도 다음 실행에서 다시 받는다.
- `weights.yml` (프로젝트 루트) — `--decide` 와 ranking.decision 채움. 없으면 FACTOR BREAKDOWN 미노출.
- `.cache/regime_analysis.json` — `core.decision.market_regime.save_regime_analysis` 산출물. 없으면 TopNav 국면 뱃지 누락.
- `data/holding_recommendations.json` — 상황별 최적 보유기간 표. git 미추적. 토요일 WF 집계에서 만든다.
- `.cache_wf/1D/*.parquet` — WF 검증 전용 장기 일봉. git 미추적. 토요일 WF 수집에서 만든다.

**SQLite 저장**: 판정·신호·스냅샷·수신·정산 문서는 `data/sigbora.sqlite3`와 기존 JSON 호환 파일에 함께 기록됩니다. signal-api는 `deploy/signal-api.service`의 `SIGBORA_DB_PATH`로 배치와 같은 DB를 봅니다. WAL 때문에 조회에도 `-shm`·`-wal` 파일을 만들 수 있으므로 API 사용자(`www-data`)가 DB 파일과 그 디렉터리에 쓸 수 있어야 합니다. `deploy/deploy.sh` 가 `data/` 소유권을 맞춥니다. 최초 전환 시 배치·API 쓰기를 멈추고 백업한 뒤 아래를 실행하고, 대조가 깨끗할 때 서비스를 재시작합니다. 롤백은 `export` 후 `SIGBORA_STORE_MODE=file`로 되돌립니다. 기존 파일과 DB는 지우지 않습니다.

```bash
.venv/bin/python scripts/migrate_store.py import --data-dir data
.venv/bin/python scripts/migrate_store.py verify --data-dir data
# 롤백 전 동기화: .venv/bin/python scripts/migrate_store.py export --data-dir data
```

**중요**: `signal-web/src/data/` 디렉토리는 사용하지 않아요(레거시). `.gitignore`에 등재되어 있어요. 데이터 갱신은 cli.py 실행 또는 cron Job B 트리거가 유일한 경로예요.

---

## 1. 사전 준비

### 1-1. Droplet 생성

DigitalOcean 콘솔에서 Droplet을 생성하세요:

- **Image**: Ubuntu 22.04 LTS
- **Plan**: Basic / Regular (최소 2 GB RAM 권장 — Next.js 빌드 중 메모리 사용량 고려)
- **Region**: SGP1 (Singapore) 또는 TYO1 (Tokyo) — 한국 레이턴시 최소화
- **Authentication**: SSH Key 등록 권장

Droplet 생성 후 **IP 주소**를 메모해 두세요.

### 1-2. SSH 접속

root로 접속하더라도 설치 경로는 반드시 **`/opt/apps/kospi-scanner`**를 사용하세요. root 홈(`/root`)은 기본 권한이 `700`이라 `www-data`가 파일을 읽지 못해요. `/opt`는 world-executable이므로 서비스 계정이 정상 접근할 수 있어요.

```bash
ssh root@YOUR_VM_IP
```

### 1-3. 시간대 설정 (KST)

cron이 KST 기준으로 실행되려면 반드시 설정:

```bash
timedatectl set-timezone Asia/Seoul
timedatectl status  # Asia/Seoul 확인
```

---

## 2. 초기 VM 설치

로컬에서 이미 `scripts/vm_setup.sh`가 저장소에 포함되어 있어요.
VM에서 직접 실행하거나, 아래 명령어를 단계별로 실행하세요.

### 방법 A: 스크립트 한 번에 실행

`scripts/vm_setup.sh`를 그대로 실행하면 `/opt/apps/kospi-scanner`에 설치돼요. 이 문서와 경로가 일치하므로 방법 A를 사용해도 됩니다.

```bash
bash scripts/vm_setup.sh
```

### 방법 B: 단계별 수동 설치

```bash
# 설치 경로
export APP_DIR="/opt/apps/kospi-scanner"
export VM_IP="YOUR_VM_IP"

# 패키지 설치
apt-get update -y
apt-get install -y python3.12 python3.12-venv python3-pip git nginx curl

# Node.js 22 (LTS)
curl -fsSL https://deb.nodesource.com/setup_22.x | bash -
apt-get install -y nodejs

# 프로젝트 클론
git clone https://github.com/luckyD333/kospi-swing-scanner "$APP_DIR"
cd "$APP_DIR"

# Python 가상환경
python3.12 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt
.venv/bin/pip install -r signal-api/requirements.txt

# Next.js 빌드
cd signal-web
npm ci
NEXT_PUBLIC_API_URL="http://${VM_IP}" npm run build
# standalone 모드는 정적 파일을 자동 포함하지 않으므로 수동 복사 필수
cp -r .next/static .next/standalone/.next/static
cp -r public .next/standalone/public
cd ..

# 런타임 디렉토리
mkdir -p data .cache log

# 서비스 계정이 읽을 수 있게 권한 부여 (/opt는 기본 world-executable이지만 명시 설정)
chmod -R o+rX "$APP_DIR"
```

---

## 3. systemd 서비스 등록

### signal-api (FastAPI)

`deploy/signal-api.service` 템플릿은 `/opt/apps/kospi-scanner` 기준이에요. CORS origin(VM IP)만 치환하면 됩니다.

```bash
export APP_DIR="/opt/apps/kospi-scanner"
export VM_IP="YOUR_VM_IP"
cp "$APP_DIR/deploy/signal-api.service" /tmp/signal-api.service
sed -i \
  -e "s|YOUR_VM_IP|$VM_IP|g" \
  /tmp/signal-api.service

sudo cp /tmp/signal-api.service /etc/systemd/system/signal-api.service
sudo systemctl daemon-reload
sudo systemctl enable signal-api
sudo systemctl start signal-api
sudo systemctl status signal-api   # Active: active (running) 확인
```

### 외부 서비스 등록

signal-api 배포 후 저장소 루트에서 API 실행 계정으로 `python scripts/register_external_service.py <이름>`을 실행한다. DB가 없을 때 root로 먼저 실행하면 API 계정이 DB에 쓰지 못할 수 있다. systemd와 같은 `SIGBORA_DB_PATH`를 지정한다. 이 변수를 쓰지 않으면 `SIGNAL_API_DATA_DIR`을 같은 폴더로 맞춘다.

```bash
cd /opt/apps/kospi-scanner
TOKEN=$(sudo -u www-data env SIGBORA_DB_PATH="$PWD/data/sigbora.sqlite3" \
    .venv/bin/python scripts/register_external_service.py example-reader)
```

표준 오류에서 DB 경로를 확인하고 한 번만 발급한 토큰을 비밀 저장소에 보관한다. 같은 이름을 다시 등록하면 기존 토큰이 즉시 만료되고 읽기·쓰기 권한이 모두 활성화된다. [외부 서비스 API](./external-service-api.md)에서 헤더와 호출 예시를 확인한다.

### signal-web (Next.js)

```bash
export APP_DIR="/opt/apps/kospi-scanner"
cp "$APP_DIR/deploy/signal-web.service" /tmp/signal-web.service

sudo cp /tmp/signal-web.service /etc/systemd/system/signal-web.service
sudo systemctl daemon-reload
sudo systemctl enable signal-web
sudo systemctl start signal-web
sudo systemctl status signal-web   # Active: active (running) 확인
```

---

## 4. nginx 역방향 프록시 설정

```bash
export APP_DIR="/opt/apps/kospi-scanner"
sudo cp "$APP_DIR/deploy/nginx-kospi-scanner.conf" \
        /etc/nginx/sites-available/kospi-scanner

# 기본 사이트 비활성화 (선택)
sudo rm -f /etc/nginx/sites-enabled/default

sudo ln -s /etc/nginx/sites-available/kospi-scanner \
           /etc/nginx/sites-enabled/kospi-scanner

sudo nginx -t                  # 문법 검사 (successful 확인)
sudo systemctl reload nginx
```

---

## 5. 도메인 연결 및 HTTPS 설정 (Let's Encrypt)

### 5-0. DNS A 레코드 등록

도메인 레지스트라 관리 콘솔에서 A 레코드 2개를 추가하세요:

```
sigbora.com      A  →  YOUR_VM_IP
www.sigbora.com  A  →  YOUR_VM_IP
```

TTL은 300~600초로 설정. 전파 확인:

```bash
dig sigbora.com +short  # VM IP 반환 확인
```

### 5-1. Certbot 설치 및 인증서 발급

```bash
sudo apt-get install -y certbot python3-certbot-nginx

# 인증서 발급 (nginx 설정 자동 수정 없이 certonly 사용)
sudo certbot certonly --nginx -d sigbora.com -d www.sigbora.com \
  --email your@email.com --agree-tos --no-eff-email

# 발급 경로 확인
# /etc/letsencrypt/live/sigbora.com/fullchain.pem
# /etc/letsencrypt/live/sigbora.com/privkey.pem

# 자동 갱신 타이머 확인 (설치 시 자동 등록)
sudo systemctl status certbot.timer

# 갱신 테스트
sudo certbot renew --dry-run
```

### 5-2. nginx 설정 반영

`deploy/nginx-kospi-scanner.conf`는 이미 HTTPS 설정을 포함하고 있어요 (HTTP→HTTPS 리다이렉트 + SSL).

```bash
export APP_DIR="/opt/apps/kospi-scanner"

# git pull 후 nginx 설정 교체
sudo cp "$APP_DIR/deploy/nginx-kospi-scanner.conf" \
        /etc/nginx/sites-available/kospi-scanner

sudo nginx -t                  # 문법 검사
sudo systemctl reload nginx
```

### 5-3. signal-api CORS 갱신

`deploy/signal-api.service`의 `SIGNAL_API_CORS_ORIGINS`가 `https://sigbora.com,https://www.sigbora.com`으로 이미 설정되어 있어요. VM에 반영:

```bash
export APP_DIR="/opt/apps/kospi-scanner"
sudo cp "$APP_DIR/deploy/signal-api.service" /etc/systemd/system/signal-api.service
sudo systemctl daemon-reload
sudo systemctl restart signal-api
```

### 5-4. signal-web 재빌드

`NEXT_PUBLIC_API_URL`은 빌드 타임에 번들링되므로 도메인으로 재빌드 필요:

```bash
export APP_DIR="/opt/apps/kospi-scanner"
cd "$APP_DIR/signal-web"
NEXT_PUBLIC_API_URL=https://sigbora.com npm run build
cp -r .next/static .next/standalone/.next/static
cp -r public .next/standalone/public
sudo systemctl restart signal-web
```

또는 전체 배포 스크립트를 사용합니다. 이 스크립트는 최신 코드 반영, `build_judge.py`,
`collect.py`, `cli.py --format signals_ui`, web 재빌드, api/web 재시작을 수행합니다. 판정부터 스캔까지 cron과 같은 `/tmp/kospi-scanner.lock`을 잡고 CLI에 `JUDGE_SCREEN_PATH=$OUTPUT_DIR/judge_screen.json`을 지정합니다. 정산은 마감 cron에서만 실행합니다.

```bash
cd "$APP_DIR"
NEXT_PUBLIC_API_URL=https://sigbora.com bash deploy/deploy.sh
```

### 5-5. 동작 확인

```bash
curl -I http://sigbora.com            # 301 → https://sigbora.com
curl -I https://sigbora.com           # 200 OK
curl https://sigbora.com/api/signals | head -c 100
```

---

## 6. cron 스케줄 등록

```bash
# VM 시간대가 KST인지 재확인
date   # KST 시간 출력 확인

# crontab 편집
crontab -e
```

[deploy/crontab.example](../deploy/crontab.example)의 환경변수와 실행 줄을 함께 등록한다. 기존에 등록한 같은 작업은 중복 실행되지 않도록 대조한다. 시각과 실행 순서는 [운영 주기](architecture.md#운영-주기)를 참고한다.

### 6-1. 실행 조건과 장애 확인

- [장중 배치](../deploy/intraday.sh)는 08시대에 판정만 갱신한다. 이후 판정이 실패해도 수집과 스캔을 시도하고 판정 실패 코드를 반환한다. 14시에는 별도 작업이 일봉까지 강제로 갱신한다.
- [마감 배치](../deploy/close.sh)는 공용 잠금을 기다린다. 장중 배치는 잠금이 바쁘면 건너뛰며 현재가 갱신은 잠금을 쓰지 않는다. 16:30 현재가 갱신은 2분 주기와 추가 예약이 겹친다.
- 마감 판정이나 수집·스캔 자체가 실패하면 정산하지 않는다. 신호가 0건이어도 정상 종료하고 당일 판정 검증을 통과하면 가상 계좌와 계획 원장을 정산한다. 단, 마감 이력 저장 오류만 로그에 남은 경우 가상 계좌까지 진행할 수 있다. 당일 마감본이 없으면 [계획 원장](plan-ledger.md) 정산이 실패하므로 두 정산 로그를 모두 확인한다.
- API와 마감 배치가 같은 DB를 보고 있는지 확인한다. Muse 이력 경로를 분리했다면 cron에도 같은 `MUSE_DATA_DIR`을 지정한다.

```bash
crontab -l
curl -fsS http://127.0.0.1:8000/api/signals | jq '{generated_at, scan_freshness_warning}'
tail -n 50 /opt/apps/logs/kospi-scanner/{judge,collect,signals}.log
```

`/api/health`는 프로세스 상태만 알려 준다. 신호가 오래됐으면 위 로그에서 마지막으로 성공한 단계를 확인하고 [당일 복구 절차](#마감-실패-알림과-수동-복구)를 따른다.

로그는 자동으로 지워지지 않는다. 아래 명령은 30일 넘게 쓰지 않은 로그만 지운다.

```bash
find /opt/apps/logs/kospi-scanner -type f -name '*.log' -mtime +30 -delete
```

`live.log`처럼 계속 쓰는 로그는 logrotate로 나눈다. `/etc/logrotate.d/kospi-swing-scanner`에 아래 내용을 넣고 `user group`은 cron 실행 계정과 그룹으로 바꾼다.

```
/opt/apps/logs/kospi-scanner/*.log {
    su user group
    monthly
    rotate 12
    compress
    delaycompress
    notifempty
    create 0640 user group
}
```

## 7. 동작 확인 체크리스트

```bash
# signal-api 응답 확인
curl http://localhost:8000/api/signals | head -c 200

# nginx를 통한 전체 경로 확인
curl https://sigbora.com/api/signals | head -c 200

# 브라우저에서 확인
# https://sigbora.com/  →  신호 카드 목록 표시
```

| 항목 | 명령어 | 기대 결과 |
|------|--------|----------|
| signal-api | `sudo systemctl status signal-api` | `active (running)` |
| signal-web | `sudo systemctl status signal-web` | `active (running)` |
| nginx | `sudo systemctl status nginx` | `active (running)` |
| API 응답 | `curl http://localhost:8000/api/signals` | JSON 응답 (`signals`, `generated_at` 등 포함) |
| UI 접속 | 브라우저 `https://sigbora.com/` | 신호 카드 목록 |

---

## 8. 코드 업데이트 (재배포)

로컬에서 `git push` 후 VM에서:

```bash
export APP_DIR="/opt/apps/kospi-scanner"
cd "$APP_DIR"
NEXT_PUBLIC_API_URL=https://sigbora.com bash deploy/deploy.sh
```

`deploy/deploy.sh`는 빌드 후 standalone 정적 파일 복사까지 자동으로 처리해요:
```bash
cp -r .next/static .next/standalone/.next/static
cp -r public .next/standalone/public
```

기본값은 안전한 운영 배포 기준입니다:
- `GIT_PULL=1`: 작업트리가 깨끗할 때만 `git pull --ff-only`
- `PIP_INSTALL=1`: Python 의존성 재설치
- `COLLECT_TIMEFRAMES="1D 1W 1h"`
- `COLLECT_NO_SMART_SKIP=1`: collect smart-skip 비활성화
- `NPM_INSTALL=ci`
- `NEXT_PUBLIC_API_URL=https://sigbora.com`

이미 `git pull` 또는 의존성 설치를 수동으로 끝낸 상태면
`GIT_PULL=0 PIP_INSTALL=0 bash deploy/deploy.sh`로 실행할 수 있습니다.

### 변경 종류별 반영 방법

| 변경 내용 | 필요한 작업 | 재시작 필요 여부 |
|------|------|------|
| 신호·시장·판정·계좌 파일만 갱신 | 해당 배치 실행 | 불필요. API가 요청마다 읽습니다. |
| `signal-api/app/**`, `signal-api/requirements.txt`, API 관련 Python 코드 | 의존성 재설치(필요 시) 후 `sudo systemctl restart signal-api` | **signal-api만 필요** |
| `signal-web/src/**`, `signal-web/package*.json`, `NEXT_PUBLIC_API_URL` | `cd signal-web && npm ci && npm run build` 후 `sudo systemctl restart signal-web` | **signal-web만 필요** |
| `deploy/*.service` 수정 | `/etc/systemd/system/` 재복사 후 `sudo systemctl daemon-reload` + 해당 서비스 restart | **해당 서비스 필요** |
| nginx 설정 수정 | `sudo nginx -t` 후 `sudo systemctl reload nginx` | **reload만 필요** |
| cron 수정 | `crontab -e` 저장 | **서비스 재시작 불필요** |

---

## 9. 트러블슈팅

### 로그 확인

```bash
# systemd 서비스 로그
sudo journalctl -u signal-api -n 50 --no-pager
sudo journalctl -u signal-web -n 50 --no-pager

# cron 작업 로그
tail -f /opt/apps/logs/kospi-scanner/collect.log
tail -f /opt/apps/logs/kospi-scanner/signals.log
tail -f /opt/apps/logs/kospi-scanner/paper_trade.log
tail -f /opt/apps/logs/kospi-scanner/collect_intraday.log  # Job C30·B14
tail -f /opt/apps/logs/kospi-scanner/live.log              # Job C 실시간 현재가
```

### 자주 발생하는 문제

| 증상 | 원인 | 해결 |
|------|------|------|
| `502 Bad Gateway` | signal-api 또는 signal-web 미실행 | `systemctl restart signal-api signal-web` |
| `curl /api/signals` → `503 signals_not_generated` | DB에 신호 문서 미존재 (`data/signals.json` 이 남아 있어도 503) | `cd /opt/apps/kospi-scanner && .venv/bin/python cli.py --market ALL --strategy all --cache-root .cache --output-dir data --format signals_ui` 수동 실행 |
| `/_next/static/` JS 청크 400 Bad Request | standalone 빌드 후 정적 파일 미복사 — `.next/standalone/.next/static/` 가 비어 있음 | `NEXT_PUBLIC_API_URL=https://sigbora.com bash deploy/deploy.sh` 실행 |
| Next.js 빌드 실패 (메모리 부족) | Droplet RAM 부족 | swap 추가: `fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile` |
| cron 미실행 | 시간대 불일치 | `timedatectl set-timezone Asia/Seoul` 후 재설정 |
| `permission denied` on log/ | 실행 계정이 로그 디렉토리 쓰기 불가 | `mkdir -p /opt/apps/logs/kospi-scanner && chmod -R o+rwX /opt/apps/logs/kospi-scanner` |
| 계좌 정산일 지연 | 마감 체인 실패 또는 거래일 누락 | [당일 재실행 및 수동 복구](#v5-recovery) |
| 디테일 페이지가 빈 데이터 / FACTOR BREAKDOWN 미노출 | 로컬에 signal-api 미실행 또는 신호 문서에 decision 부재 | 9번 섹션의 로컬 dev 가이드대로 둘 다 띄우고, `cli.py --format signals_ui` 재실행 |

---

## 10. 로컬 개발 모드

VM 배포 없이 로컬에서 web + api를 동시에 띄워 테스트할 때 흐름이에요. 운영과 동일한 SSOT 모델을 따라요 (data/sigbora.sqlite3의 신호 문서 → signal-api → signal-web fetch).

### 10-1. 사전 준비

```bash
# 저장소 루트에서 실행

# Python 가상환경 (최초 1회)
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/pip install -r signal-api/requirements.txt

# Next.js 의존성 (최초 1회)
cd signal-web && npm install && cd ..
```

### 10-2. 데이터 생성 (신호 문서)

signal-api는 `data/sigbora.sqlite3`에 신호 문서가 있어야 응답해요. 없으면 `503 signals_not_generated`를 반환해요. 아래 배치가 DB와 `data/signals.json` 호환 파일을 함께 만들어요.

```bash
# 판정 → 수집 → 신호 (로컬 확인용)
.venv/bin/python scripts/build_judge.py --data-dir data --cache-root .cache
.venv/bin/python scripts/collect.py --market ALL --cache-root .cache
.venv/bin/python cli.py --market ALL --strategy all --cache-root .cache --output-dir data --format signals_ui

# 호환 파일 확인
jq '(.signals | length), .market_regime' data/signals.json
```

### 10-3. 두 서비스 동시 실행 (터미널 2개)

**터미널 A — signal-api (FastAPI :8000)**:

```bash
cd signal-api

# data/ 디렉토리는 프로젝트 루트 기준 절대경로 또는 상대경로
SIGNAL_API_DATA_DIR=../data \
  ../.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

응답 확인:
```bash
curl -s http://127.0.0.1:8000/api/signals | jq '(.signals | length), .market_regime'
```

**터미널 B — signal-web (Next.js :3000)**:

```bash
cd signal-web

NEXT_PUBLIC_API_URL=http://127.0.0.1:8000 npm run dev
```

브라우저: http://localhost:3000

### 10-4. 빠른 한 줄 (참고용)

`tmux` 또는 `concurrently`로 한 번에 띄우려면:

```bash
# tmux 사용 시 (각 페인에서)
tmux new -s kospi -d
tmux send-keys -t kospi 'cd signal-api && SIGNAL_API_DATA_DIR=../data ../.venv/bin/uvicorn app.main:app --port 8000 --reload' C-m
tmux split-window -t kospi
tmux send-keys -t kospi 'cd signal-web && npm run dev' C-m
tmux attach -t kospi
```

### 10-5. 데이터 갱신 흐름 (로컬)

```
[수동/cron Job B] cli.py --format signals_ui  →  DB 신호 문서 및 호환 JSON 갱신
[수동/cron Job C] collect_live.py             →  DB 시장 스냅샷 및 호환 JSON 갱신
        ↓
[자동] uvicorn --reload는 코드만 reload (신호·시장 스냅샷 문서는 매 요청마다 DB에서 read)
        ↓
[자동] signal-web: 2분마다 router.refresh() → 서버 컴포넌트 재실행 → 최신 현재가 표시
```

cron 없이 수동으로 `collect_live.py`를 재실행하면 즉시 반영돼요. signal-api 재시작 불필요.

### 10-6. 흔한 함정

| 증상 | 원인 | 해결 |
|------|------|------|
| `/api/signals` → 503 | DB에 신호 문서 미존재 | 10-2 단계 실행 |
| 디테일 페이지 빈 화면 | `NEXT_PUBLIC_API_URL` 미설정 → 기본값 `http://localhost:8000` 사용. signal-api 미실행 | 10-3 터미널 A 실행 + 터미널 B의 `NEXT_PUBLIC_API_URL` 확인 |
| FACTOR BREAKDOWN 안 보임 | weights.yml 미로드 → ranking.decision: null | 프로젝트 루트에 weights.yml 존재 확인. cli.py 로그에 `weights.yml 로드 실패` 경고 있는지 점검 |
| market_regime null | regime_analysis.json 미존재 (1m 캐시 부족 시 1h 누락 가능) | `.venv/bin/python -c "from core.decision.market_regime import save_regime_analysis; save_regime_analysis('.cache')"` 후 cli.py 재실행 |
