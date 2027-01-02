# sigbora 전송 패키지

sigbora.com 으로 종목별 LLM 판정, 최종 추천, 시황을 전송하는 코드다.

## 구조

| 파일 | 역할 |
| --- | --- |
| `client.py` | 공통 HTTP 클라이언트. 기본 주소 `https://sigbora.com`, 헤더 `X-Sig-Bora-Token`, 본문이 있으면 `Content-Type: application/json`, `User-Agent: Muse/1.0`. 401/503 `muse_ingest_not_configured` 는 중단 예외, 413/422 는 호출자 처리. 공개 금지 문장 검사 헬퍼 포함 |
| `judge.py` | 종목별 LLM 판정. 대상 조회 → 종목별 상태 조회 → 필터 호출 → 필터 결과와 관계없이 전 종목 가격 호출(skip 이어도 세 가격 기재, price null 금지) → batch 전송 |
| `loop.py` | 거래일 하루 루프. 08:15 full, 09:10~15:40 30분마다 delta, 15:40 실행 후 종료 |
| `send.py` | 최종 추천(`results`)·시황(`market`) 페이로드 전송 CLI |
| `install.sh` + `sigbora-judge-loop.service` | systemd 단위 등록(서비스명 `sigbora-judge-loop`) |

## 환경변수

| 이름 | 설명 |
| --- | --- |
| `SIG_BORA_INGEST_TOKEN` | 인증 토큰. 우선 사용. 없으면 `~/workspace/private/sig-bora-ingest-token.txt` 에서 읽는다. 토큰 값은 로그에 남기지 않는다 |
| `SIG_BORA_BASE_URL` | 기본 주소 교체(기본 `https://sigbora.com`) |

LLM 호출은 Claude Code(`~/.local/bin/claude -p --model sonnet`)를 먼저 쓰고,
실패·한도 소진 시 Codex(`~/.local/bin/codex exec`, stdin 닫기)로 대체한다.

## 주기

- 거래일만 동작한다. 거래일 확인은 llm-state 의 `calendar.is_trading_day`
  (확인 불가 시 targets 응답의 calendar)로 하며, 휴장일이면 즉시 종료한다.
- 08:15 첫 실행 `full`, 이후 09:10부터 15:40까지 30분마다 `delta`
  (09:10, 09:40, …, 15:40). 이미 지난 시각은 건너뛴다.
- 루프는 하루만 돌고 종료하므로 거래일 아침에 다시 시작해야 한다.

## 실행법

```bash
cd ~/workspace/stock-judge/sigbora

# 판정 1회 (전체 / 증분 / 종목 1개 / 개수 제한)
python3 judge.py --mode full
python3 judge.py --mode delta
python3 judge.py --mode delta --code 005930
python3 judge.py --mode full --limit 20

# 하루 루프 직접 실행 / 1회만
python3 loop.py
python3 loop.py --once --mode delta

# 최종 추천·시황 전송
python3 send.py results payload.json
python3 send.py market payload.json

# systemd 등록 후 시작 (VM 교체 후에는 install.sh 를 다시 실행)
sudo bash install.sh
sudo systemctl start sigbora-judge-loop.service
```

`judge.py` 는 판정·전송 후 결과 요약 JSON 을 출력한다(토큰·state 원문 제외).
판정 항목은 batch 10건씩, 전체 1MB·항목 256KB 이하로 나눠 보내며,
200 응답도 항목별로 확인해 rejected/failed 는 같은 id·본문으로 1회
재전송하고, 413 은 더 작게 나눠 보내고, 401/503 설정 오류는 중단한다.

`send.py` 종료 코드: 0 성공, 2 검증 실패·422·413(호출자가 고쳐 1회 재전송),
3 인증/설정 오류(401/503), 4 저장 여부 확인 불가. market 은 여섯 필드만
허용하고 `source="muse"` 를 강제하며 body 200KB 이하와 공개 금지 문장을
검사한다. 5xx/응답 없음이면 market 은 GET 으로 저장 여부를 확인해 보고하고,
results 는 같은 본문을 1회 재전송한다.
