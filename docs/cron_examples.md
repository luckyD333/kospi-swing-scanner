# Cron 예시 — 수집 및 스캔 Job 자동화

KOSPI 스윙 스캐너의 수집(collect) 및 전략 스캔(strategy scan)을 cron으로 자동화하기 위한 예시 모음입니다.

## 1. 개요

### 왜 수집과 스캔을 분리하나

- **수집(collect)**: 네이버 금융에서 OHLCV 데이터를 가져와 `.cache/{tf}/{ticker}.parquet`에 저장
  - 네트워크 의존. 장 마감(15:30 KST) 이후 또는 장중 주기 실행
  - 증분 수집이므로 smart-skip(기본 활성화)으로 재수집 주기 회피
  
- **스캔(scan)**: 수집된 cache를 읽어 지표 계산 및 시그널 감지
  - 오프라인(cache 기반) 실행 가능. 매우 빠름 (수초 내)
  - `data/signals.json` + `data/market_snapshot.json` 갱신

### 의존성 흐름

```
[장중]
  Job H30 (1,31 8-15): build_judge.py → judge_screen.json
  Job C (*/2 9-14): collect_live.py → market_snapshot.json 현재가만 패치 (경량)
  Job D (1,31 9-15): collect.py (1m 포함) → cli.py → signals.json + market_snapshot.json 전체 재빌드

[장 마감 후]
  Job H (16:10): build_judge.py --save-history → judge_screen.json + judge_history/YYYY-MM-DD.json
  Job A: collect.py (1D 1W 1h) → cache 채우기
  Job B: cli.py --strategy all → signals.json
  Job P: paper_trade.py → paper_trading.json
  Job L: plan_ledger.py → plan_ledger.json
```

수집이 먼저 완료되어야 스캔이 최신 데이터를 사용합니다.

---

## 2. 운영 Crontab (전체)

```crontab
SHELL=/bin/bash
LANG=ko_KR.UTF-8
LC_ALL=ko_KR.UTF-8
TZ=Asia/Seoul
PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
APP_DIR=/opt/apps/kospi-scanner
VENV_PYTHON=/opt/apps/kospi-scanner/.venv/bin/python
LOG_DIR=/opt/apps/logs/kospi-scanner/
LOCK=/tmp/kospi-scanner.lock

# 마감 배치 (평일 16:10 KST) Job H 판정 → A 수집 → B 신호 → P 모의매매
# 판정 또는 수집 실패 시 중단한다. 판정 성공·KST 당일 파일 검증·전략 오류 없는 스캔이 모두 충족돼야 정산한다.
# 마감 체인 실패 시 cron 메일로 알림. 당일 복구 절차는 docs/deploy.md 참조.
10 16 * * 1-5 cd "$APP_DIR" && flock "$LOCK" bash deploy/close.sh || { echo "마감 배치 실패: $LOG_DIR 로그 확인 및 당일 복구 필요" >&2; exit 1; }

# Job C: 장중 현재가 경량 갱신 (2분 주기, 09:00-14:58 KST)
*/2 9-14 * * 1-5 cd /opt/apps/kospi-scanner && .venv/bin/python scripts/collect_live.py >> /opt/apps/logs/kospi-scanner/live.log 2>&1

# 평일 08:01~15:31 스크리너 재생성 (judge_intraday.log). 기존 09시부터의 수집 줄을 대체한다.
# 공용 잠금이 바쁘면 건너뛴다. 09시부터 build_judge.py 실행 후 수집 → 스캔한다.
1,31 8-15 * * 1-5 cd "$APP_DIR" && flock -n "$LOCK" bash deploy/intraday.sh 1D 1h 1m
```

### Job 실행 시간표

| Job | 스케줄 | 역할 |
|-----|--------|------|
| A | H 성공 직후 | 장 마감 후 전체 OHLCV 수집 (1D 1W 1h) |
| H30 | 평일 08:01~15:31, 30분 간격 | 스크리너 재생성. 15:30 전 또는 marketStatus가 OPEN이면 미확정 당일봉 제외 |
| H | 평일 16:10 | 판정 파일 생성 |
| B | A 종료 직후 | 전체 전략 스캔 → signals.json |
| P | H·B 성공 및 당일 판정 검증 후 | 8계좌 정산 → paper_trading.json |
| L | P 성공 직후 | 스크리너 계획 가상 원장 정산 → plan_ledger.json ([규칙](plan-ledger.md)). 실패해도 P는 끝난 상태이며 다음 실행에서 빠진 날부터 이어서 정산. 로그는 plan_ledger.log |
| C | 평일 09:00-14:58, 2분 주기 | 시그널 종목 현재가만 경량 패치 |
| D | 평일 09:01-15:31, 30분 주기 | 1m 분봉 포함 전체 수집 + 전략 재스캔 |

**Job C vs D 역할 분리:**
- Job C: `collect_live.py` — 네트워크 호출 최소화. 시그널 종목의 현재가·등락률만 갱신
- Job D: `collect.py` + `cli.py` — 1m 분봉 수집으로 `minute_close` 설정 → `current_price ≠ entry_price` 보장. 30분 주기로 전략 시그널 전체 재계산

**마감 장애 대응** — cron 메일 수신을 설정하고 paper_trade.log를 확인합니다. deploy/close.sh는 판정 실패 시 중단합니다. 이번 판정 실패, judge_screen.json의 generated_at이 KST 당일이 아닌 경우, 파일 검증 실패 또는 개별 전략 오류가 있으면 정산을 막고 실패로 종료합니다. judge.log와 signals.log를 확인하고 당일 전체 체인을 재실행하세요. 기존 계좌에서 거래일을 건너뛰면 다음 거래일 실행도 중단되므로 [수동 복구 절차](deploy.md#v5-recovery)를 따르세요.

**장중 실행 시간 측정 (제한 30분)** — Job D와 같은 명령을 한 번 실행하고 수집·스캔 시간을 출력한다. 30분을 넘거나 실패하면 종료 코드 1이다. 다른 Job과 겹치지 않게 잠금을 잡고 실행한다.

```bash
flock -n /tmp/kospi-scanner.lock .venv/bin/python scripts/measure_intraday.py
# 네트워크 없이 주식 116개 + ETF 90개 기준 시간을 추정 (표본 외삽 + 요청 수 × 200ms, 1분 이내)
.venv/bin/python scripts/measure_intraday.py --mock --latency-ms 200
```

모의 측정 결과와 가정은 [intraday_measurement.md](intraday_measurement.md)에 기록했다.

F&G의 Volatility는 국내 1D 실현변동성이므로, 장중 30분 단위 F&G 갱신은 Job D(30분 full collect) 활성화 시에만 적용된다. Job A 단독 운영 시 F&G는 장 마감 후 1회 갱신된다.
V-KOSPI도 Job A/D의 full collect에서 증권플러스 일봉 JSON으로 갱신하며, F&G와 합산하거나 후보 순위·차단에 사용하지 않는다.

---

## 3. 옵션 설명

### collect.py

| 옵션 | 값 | 설명 |
|------|-----|------|
| `--market` | `ALL` | 판정 유니버스 500∩500 (argparse `choices` 제한) |
| `--cache-root` | `.cache` | 캐시 저장 경로 |
| `--timeframes` | `1D 1W 1h 1m` | 수집할 타임프레임. 장중 수집 시 `1m` 포함 필수 |
| `--lookback-days` | `90` | 과거 몇 일까지 수집할지 (기본: 90) |
| `--no-smart-skip` | flag | smart-skip 비활성화 (기본: 활성화) |
| `--max-universe` | `200` | 판정 파일이 없는 단일 시장 수집에서 주식 거래량 상위 N개 (기본: 200). `--market ALL` 에는 적용되지 않는다 |

운영 기본값 `--market ALL`은 판정 파일의 KOSPI·KOSDAQ 합산 목록을 사용하고 ETF를 별도로 더한다.

**smart-skip (기본 활성화) 동작:**
- 1D는 마지막 수집 이후 20시간 이상, 1h는 1시간 이상 경과 후 재수집
- 오늘 날짜 데이터는 smart-skip 무시하고 항상 재수집 (미완료 봉 갱신)
- 비활성화하려면 `--no-smart-skip` 플래그 사용

---

## 4. 신규 전략 추가 시 운영 절차

### Step 1: 전략 코드 작성

`strategies/strategy_four_xxx.py`에 새 전략 클래스를 작성합니다.

```python
# strategies/strategy_four_xxx.py
from core.strategy_base import Strategy, Candidate

class StrategyFourXxx(Strategy):
    name = "strategy_four_xxx"

    def scan(self, ohlcv: dict, ...) -> list[Candidate]:
        pass
```

### Step 2: 전략 등록

`strategies/__init__.py`에 import + registry 한 줄 추가 (기존 전략은 수정 금지):

```python
from .strategy_four_xxx import StrategyFourXxx

REGISTRY: dict[str, Callable[[], Strategy]] = {
    ...
    "strategy_four_xxx": StrategyFourXxx,  # ← 새로 추가 (한 줄)
}
```

### Step 3: 단위 테스트 작성

```bash
.venv/bin/python -m pytest backtest_engine/tests/ tests/ -q
```

`--strategy all` 로 Job B·D가 자동으로 신규 전략을 포함하므로 별도 cron entry 추가는 불필요합니다.

---

## 5. 운영 팁

### 환경 변수 설정

Crontab의 맨 위에 필수 환경 변수를 정의합니다:

```crontab
SHELL=/bin/bash
LANG=ko_KR.UTF-8
LC_ALL=ko_KR.UTF-8
TZ=Asia/Seoul
PATH=/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin
MAILTO=your-email@example.com  # 에러 시 알림 (선택)
```

- **LANG / LC_ALL**: 한글 출력 인코딩
- **TZ**: Asia/Seoul (한국 시간)
- **PATH**: Python/bash 등 실행 파일 경로
- **MAILTO**: cron 에러 메시지 받을 이메일 (생략 가능)

### 절대 경로 사용

Cron은 home 디렉토리에서 실행되므로 `cd` 필수:

```bash
cd /path/to/kospi-swing-scanner
.venv/bin/python cli.py ...
```

### 가상환경 활용

```bash
# ❌ cron에서 source가 동작하지 않을 수 있음
source .venv/bin/activate && python cli.py ...

# ✅ 권장
.venv/bin/python cli.py ...
```

### 백슬래시(`\`) 줄 연속 이식성

crontab에서 `\` 줄 연속은 cronie(RHEL/CentOS/Fedora)는 지원하지만 Vixie cron(Debian/Ubuntu 전통)은 공식 지원하지 않습니다. 이식성이 필요하면 **한 줄로 작성**하거나 별도 쉘 스크립트로 분리하세요.

```bash
# ✅ 한 줄 — 모든 cron 구현에서 동작
10 16 * * 1-5 cd /opt/apps/kospi-scanner && .venv/bin/python scripts/collect.py --market ALL --cache-root .cache >> logs/collect.log 2>&1
```

### 로그 관리

```bash
# 로그 디렉토리 생성
mkdir -p /opt/apps/logs/kospi-scanner

# 30일 이상 된 로그 삭제
find /opt/apps/logs/kospi-scanner -type f -name "*.log" -mtime +30 -delete
```

Logrotate 설정 (선택):

```
# /etc/logrotate.d/kospi-swing-scanner
/opt/apps/logs/kospi-scanner/*.log {
    monthly
    rotate 12
    compress
    delaycompress
    notifempty
    create 0640 user group
}
```

---

## 6. STALE 정책 강화 (2026-05-18)

### 배경

- `STALE_THRESHOLD_1D` **3 → 1** 거래일로 축소 (`core/decision/signal_status.py`)
- 근거: `data/stale_drift_report.md` 에서 horizon=1 |drift|≥5% 비율 **43.7%** (cutoff 30% 초과)
- 1거래일 경과 신호는 라이브 진입 시 setup 무의미

### 운영 영향

**매일 평일 수집-스캔 사이클 강제 필수:**
- Job H (16:10): `build_judge.py` 실행
- 판정 직후 같은 lock에서 collect → cli → paper_trade 순으로 실행

**cron miss 시 다음날 전체 1D 신호 STALE 마킹:**
- signal-api 응답 root `scan_freshness_warning: true` 반환
- signal-web catalog가 신호 list 대신 **"데이터 갱신 중"** 안내 페이지 표시 (stale 정보 노출 금지 정책)

### 수동 확인

```bash
# scan_freshness_warning 상태 확인
curl localhost:8000/api/signals | jq .scan_freshness_warning

# generated_at 시각 확인 (STALE_THRESHOLD 판정 기준)
curl localhost:8000/api/signals | jq .generated_at
```

수집 실패 시 운영자 개입 필요. 로그 확인: `/opt/apps/logs/kospi-scanner/collect.log`, `signals.log`

---

## 7. 트러블슈팅

### 수집 실패 시

**증상**: 스캔이 stale cache를 사용 (낡은 데이터)

**확인:**
```bash
cat .cache/manifest.json | jq '.collected_at'
tail -50 /opt/apps/logs/kospi-scanner/collect.log
```

**해결:**
- 네트워크 확인 (네이버 금융 접근 가능한지)
- `--lookback-days 7` 로 범위 축소 후 테스트
- `--max-etf 30` 으로 ETF 수집 종목 수 축소 (주식은 판정 목록 전체를 수집)

### 현재가 = 진입가 (current_price == entry_price)

**원인**: 1m 분봉 미수집 시 `minute_close`가 설정되지 않아 `current_price`가 일봉 종가(= `entry_price`)로 fallback됨.

**해결**: Job D가 정상 실행 중인지 확인. `--timeframes`에 `1m` 포함 여부 확인.

```bash
ls .cache/1m/ | head -5  # 1m parquet 존재 여부
tail -20 /opt/apps/logs/kospi-scanner/collect_intraday.log
```

### 한글 출력 깨짐

**증상**: 로그에 `\xc3\xa4` 같은 이상한 문자

**해결**: crontab 맨 위에 `LANG=ko_KR.UTF-8` / `LC_ALL=ko_KR.UTF-8` 추가.

### Cron Job이 실행되지 않음

```bash
# crontab 확인
crontab -l

# cron 데몬 로그 (Linux)
tail -100 /var/log/syslog | grep CRON
# 또는
journalctl -u cron --since "1 hour ago"
```

**흔한 원인:**
- cron daemon 미실행 → `sudo systemctl start cron`
- 절대 경로 오류 → `which python` 으로 확인
- 스크립트 권한 부재 → `chmod +x scripts/collect.py`

### 네트워크 타임아웃

**증상**: collect.py가 네이버 금융에서 hang

**해결:**
- `--lookback-days 7` (3개월 → 1주로 축소)
- `--max-etf 30` (ETF 상위 100개 → 30개로 축소)

---

## 8. 참고

- **전략 상세**: [`docs/strategy_d_v2_spec.md`](./strategy_d_v2_spec.md)
- **데이터 소스**: [`docs/korean_stock_data_sources_guide.md`](./korean_stock_data_sources_guide.md)
- **CLI 옵션**: `python cli.py --help`
- **수집 옵션**: `python scripts/collect.py --help`

---

**마지막 업데이트**: 2026-05-05
