# 기계적 매매 성과 API

[마감 배치](../deploy/close.sh)가 판정 → 수집 → 신호 생성 → 당일 판정 검증을 마친 뒤 실행한다. 계좌를 정산하고 나면 [계획 원장](plan-ledger.md)을 별도로 정산한다. Muse 계좌는 원본 추천을 사용한다. 종목별 최종 가격을 수정해도 정산 가격은 바뀌지 않는다.

```bash
.venv/bin/python scripts/paper_trade.py
.venv/bin/python scripts/paper_trade.py --date 2026-06-02 --data-dir /tmp/example/data --cache-root /tmp/example/.cache
```

기본값은 KST 오늘, `data`, `.cache`다. 두 번째 명령은 별도 fixture 디렉터리 사용 예다. API의 `SIGNAL_API_DATA_DIR`은 배치의 data 디렉터리와 일치해야 한다.

- 첫 거래일에 8계좌를 함께 시작한다. 백필과 리셋은 없다. XKRX 휴장일과 같은 날짜 재실행은 건너뛴다. 날짜 역행, 거래일 누락, 당일 신호 문서 부재 또는 기준일 불일치 시 저장 전에 중단한다. 누락된 거래일부터 해당 날짜의 입력으로 순서대로 실행한다.
- 기본 모드에서 계좌 상태는 SQLite의 `paper_trading` 문서에 저장한다. 호환 파일 `paper_trading.json`은 임시 파일을 쓴 뒤 원자적으로 교체한다. `schema_version`은 `"1.0"`이며 `accounts`는 ID를 키로 하는 객체다. `consumed_muse_generated_at`은 소비한 시각 문자열 배열이다. API에서 추가하는 계산 필드는 저장하지 않는다.
- 계좌당 최초 50,000,000원, 주문당 10,000,000원 고정, 보유와 대기 합계 최대 5종목이다. 전략 1 일·주·1시간봉과 r1/r2 fallback은 한 계좌, 전략 6 일·주봉도 한 계좌다. 통합 신호 all은 제외한다.
- 다음 거래일 시가 × 1.001로 매수한다. 수량은 고정 주문액을 매수 체결가로 나눈 몫이며 현금이 부족하거나 0주면 취소한다. 매도는 기준가 × 0.999다. 양쪽 각각 0.1%(왕복 약 0.2%)는 수수료·세금·슬리피지를 합친 비용이다. 스크리너 계획 원장은 왕복 0.3%를 쓰므로 두 성과를 직접 비교하지 않는다([비용 비교](./plan-ledger.md#4-비용-가정-비교)).
- 매수일부터 1일로 센다. 저가가 손절가 이하이면 시가와 손절가 중 낮은 값, 고가가 목표가 이상이면 시가와 목표가 중 높은 값을 적용한다. 동시 도달은 손절 우선이다. 이어서 R3 종가가 돌파선의 97% 미만인지, 만기인지 순서대로 평가하며 둘 다 종가 기준이다.
- 핵심 조합과 뮤즈는 10거래일, 전략 1·6·7은 trade_plan의 권장 기간이나 ranking.decision.recommended_holding_bars를 쓰며 기본 7거래일이다. 보유·대기 종목 중 하나라도 확정 일봉이 없거나 parquet 저장 시각이 당일 15시 30분 KST 전이면 정산을 중단하고 상태 파일을 유지한다.
- 일봉과 1h는 KST 기준 당일 신호만, 주봉은 W-FRI 라벨 당일 또는 금요일 휴장 후 첫 거래일에만 받는다. 계좌별 같은 종목은 한 번만 주문한다.
- 체결 단가와 잔액은 Decimal로 계산하고 0.000001원 단위로 반올림한다. 배치와 API가 계좌 ID 집합, 초기 자본, 곡선 날짜와 금액, 마감 현금과 보유 평가액을 검증한다. 불일치 시 배치는 저장 전 중단하고 API는 503을 반환한다.
- 청산 후 남은 자리에 당일 신호를 ranking.score 내림차순으로 예약한다. 보유·중복 종목은 제외한다. 뮤즈는 muse_results.json의 history에서 KST 당일 생성된 최신 `edition=close` 항목의 rank 상위 5개만 검토하고 generated_at별로 한 번 소비한다. 당일 확정본이 없으면 신규 뮤즈 주문을 보류한다. 주문은 당일 `judge_screen.json`의 stocks·failed에 있는 주식 코드만 허용하므로 ETF·ETN은 제외되며, 제외된 자리를 6위 이하로 채우지 않는다. 당일 판정 파일이 없거나 손상되면 경고 후 뮤즈 주문을 모두 보류하고 추천을 소비하지 않는다. 다음 거래일에는 지난 추천을 주문하지 않는다. 다른 계좌는 그대로 정산한다. 탈락은 청산 사유가 아니다. stop 또는 target이 없으면 각각 매수 체결가의 96%, 108%를 사용한다.
- KOSPI는 build_judge가 수집한 지수봉의 종가를 `judge_cache/KOSPI.json`에서 읽는다. 해당 날짜가 없으면 경고 후 그 점을 생략하며 기록이 없으면 빈 배열이다. 배치에서 네트워크를 호출하지 않는다.

## GET /api/performance

모든 응답에 `Cache-Control: no-cache`를 보낸다. 계좌 파일이 없으면 HTTP 200으로 아래 값을 반환한다.

```json
{"status":"empty","started_at":null,"last_run_date":null,"accounts":[],"benchmark_curve":[]}
```

읽기 실패, JSON 손상 또는 스키마 오류는 HTTP 503과 `{"error":"paper_trading_malformed"}`를 반환한다.

정상 응답은 HTTP 200이며 status는 ok다. started_at과 last_run_date는 첫 실행일과 마지막 정산일이다. 날짜는 YYYY-MM-DD, 금액은 원, 비율은 % 단위다. benchmark_curve는 {date, close, normalized} 배열이며 첫 유효 종가를 100으로 환산한다.

### accounts 배열

id는 strategy_one_d_v2, strategy_six_channel_grid, strategy_seven_cfi, strategy_core_r1, strategy_core_r5, strategy_core_r3, strategy_core_r4, muse_recommendation 순이다.

| 필드 | 의미 |
|---|---|
| id, label | 계좌 ID와 표시명 |
| initial_capital, cash | 초기 자본과 현금 |
| positions_value, equity | 현재가 기준 보유 평가액과 현금 포함 총자산 |
| return_pct | (총자산 / 초기 자본 − 1) × 100 |
| mdd_pct | 초기 자본을 첫 고점으로 포함한 마감 자산의 최대 낙폭, 0 이하 |
| trade_count, win_rate_pct | 청산 거래 수와 그중 pnl 양수 비율. 청산 전 승률은 null |
| pending_orders | 대기 주문 배열 |
| positions | 보유 종목 배열 |
| trades | 청산 거래 배열 |
| equity_curve | 마감 시점 {date, equity, cash, positions_value} 배열 |

주문은 ticker, name, signal_date, entry(신호 기준가), stop, target, holding_limit(만기 거래일 수), breakout_line과 전략 score 또는 뮤즈 rank를 담는다. 뮤즈의 entry, stop, target과 돌파선이 없는 경우 해당 값은 null이다.

보유분은 주문에 quantity, avg_price(비용 포함), entry_date, holding_days, close(최근 종가), current_price, unrealized_pnl을 추가한다. 평가손익은 (현재가 − 평균단가) × 수량이다. DB의 market_snapshot 문서에 있는 generated_at이 정산일 직후 첫 XKRX 거래일인 경우에만 tickers[ticker].current_price를 적용한다. offset이 없으면 KST로 해석한다. 시각이 없거나 잘못된 경우, 다른 날짜이거나 유효한 양수 가격이 없으면 close를 쓴다. 마감 곡선은 변경하지 않는다.

거래는 보유분의 저장 필드(current_price와 unrealized_pnl 제외)에 exit_date, exit_price, reason(stop, target, breakout, expiry), pnl(비용 반영 실현손익)을 추가한다.

위 설명은 계좌 파일 기준이다. 공개 응답에서는 entry, stop, target, breakout_line, exit_price가 항상 null이다.
