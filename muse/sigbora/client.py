#!/usr/bin/env python3
"""sigbora 전송 공통 클라이언트.

기본 주소는 https://sigbora.com 이고 SIG_BORA_BASE_URL 로 바꿀 수 있다.
인증 헤더는 X-Sig-Bora-Token 이며 토큰은 환경변수 SIG_BORA_INGEST_TOKEN 을
우선하고, 없으면 ~/workspace/private/sig-bora-ingest-token.txt 에서 읽는다.
토큰 값은 로그·예외 메시지 어디에도 넣지 않는다.
"""
import json
import os
import re
import subprocess
from pathlib import Path

BASE_URL = os.environ.get("SIG_BORA_BASE_URL", "https://sigbora.com").rstrip("/")
TOKEN_FILE = Path.home() / "workspace/private/sig-bora-ingest-token.txt"
USER_AGENT = "Muse/1.0"  # Cloudflare 기본 차단 회피용


class SigboraError(Exception):
    """sigbora 전송 오류의 기본 예외."""


class SigboraAbortError(SigboraError):
    """401 또는 503 muse_ingest_not_configured: 실행을 중단해야 하는 신호."""

    def __init__(self, status, body):
        self.status = status
        self.body = body
        super().__init__(f"sigbora 인증/설정 오류로 중단: HTTP {status} {body!r}"[:300])


def load_token():
    """토큰을 환경변수 우선으로 읽는다. 값은 반환만 하고 출력하지 않는다."""
    token = os.environ.get("SIG_BORA_INGEST_TOKEN", "").strip()
    if token:
        return token
    try:
        token = TOKEN_FILE.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise SigboraError(
            "SIG_BORA_INGEST_TOKEN 환경변수도 없고 토큰 파일도 읽을 수 없음: "
            f"{TOKEN_FILE} ({exc.__class__.__name__})"
        ) from None
    if not token:
        raise SigboraError(f"토큰 파일이 비어 있음: {TOKEN_FILE}")
    return token


def request(method, path, body=None, auth=True, timeout=120):
    """HTTP 요청을 보내고 (status, parsed_or_text) 를 돌려준다.

    body 가 dict/list 면 UTF-8 JSON 으로 직렬화하고 Content-Type 을 붙인다.
    응답 본문이 JSON 이면 파싱한 값을, 아니면 원문 문자열을 돌려준다.
    응답 자체를 받지 못하면 status 0 과 오류 설명 문자열을 돌려준다.
    401/503 같은 상태 코드도 예외 없이 그대로 돌려주며, 중단 판단은
    check_abort() 를 호출하는 쪽이 한다. 413/422 는 호출자가 처리한다.
    """
    url = path if path.startswith("http") else BASE_URL + path
    # urllib 응답이 Cloudflare 경유에서 잘리는 사례가 있어 curl 로 보낸다.
    cmd = ["curl", "-sS", "-w", "\n%{http_code}", "-H", f"User-Agent: {USER_AGENT}",
           "-X", method]
    data = None
    if body is not None:
        if isinstance(body, (dict, list)):
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        elif isinstance(body, str):
            data = body.encode("utf-8")
        else:
            data = body
        cmd += ["-H", "Content-Type: application/json", "--data-binary", "@-"]
    if auth:
        cmd += ["-H", f"X-Sig-Bora-Token: {load_token()}"]
    cmd.append(url)
    try:
        proc = subprocess.run(cmd, input=data, capture_output=True, timeout=timeout)
    except Exception as exc:
        return 0, f"no_response: {exc.__class__.__name__}: {exc}"[:300]
    out = proc.stdout.decode("utf-8", "replace")
    text, _, code = out.rpartition("\n")
    try:
        status = int(code)
    except ValueError:
        return 0, f"no_response: curl rc={proc.returncode} {proc.stderr.decode('utf-8', 'replace')[:200]}"
    if status == 0:
        return 0, f"no_response: curl rc={proc.returncode} {proc.stderr.decode('utf-8', 'replace')[:200]}"
    try:
        return status, json.loads(text)
    except (ValueError, TypeError):
        return status, text


def is_abort(status, body):
    """401, 또는 503 이면서 muse_ingest_not_configured 인 경우 True."""
    if status == 401:
        return True
    if status == 503:
        text = body if isinstance(body, str) else json.dumps(body, ensure_ascii=False)
        return "muse_ingest_not_configured" in text
    return False


def check_abort(status, body):
    """중단 신호면 SigboraAbortError 를 던지고, 아니면 그대로 통과시킨다.

    413/422 등 나머지 상태는 호출자가 처리하도록 예외를 던지지 않는다.
    """
    if is_abort(status, body):
        raise SigboraAbortError(status, body)
    return status, body


# 공개 금지 문장: 보유 사실·평단·잔고·매수 수량·투표 수·2차 목표가.
# "외국인 보유율" 같은 시장 지표 표현은 걸리지 않도록 보유는 사실 표현만 잡는다.
FORBIDDEN_PATTERNS = [
    ("보유", re.compile(r"보유\s*(수량|종목|중|유지|사실|내역|하고|한\s*상태)|들고\s*있는\s*종목|이미\s*매수한|매수한\s*상태")),
    ("평단", re.compile(r"평단|평균\s*(매수\s*)?단가|매수\s*단가|매입\s*단가|내\s*매수가")),
    ("잔고", re.compile(r"잔고|계좌\s*(잔액|수익률|정보)")),
    ("매수 수량", re.compile(r"매수\s*수량|\d+\s*주를?\s*(매수|보유|샀)")),
    ("투표 수", re.compile(r"투표\s*(수|결과)|찬성\s*\d|\d+\s*/\s*\d+\s*(찬성|표)|\d+\s*표\s*(찬성|반대|득표)|찬반\s*\d")),
    ("2차 목표가", re.compile(r"2\s*차\s*목표|두\s*번째\s*목표가")),
]


def find_forbidden(value, path="$"):
    """문자열 또는 중첩 구조에서 공개 금지 문장을 찾아 [(위치, 분류)] 로 돌려준다."""
    hits = []
    if isinstance(value, str):
        for label, pattern in FORBIDDEN_PATTERNS:
            if pattern.search(value):
                hits.append((path, label))
    elif isinstance(value, dict):
        for key, item in value.items():
            hits.extend(find_forbidden(item, f"{path}.{key}"))
    elif isinstance(value, (list, tuple)):
        for idx, item in enumerate(value):
            hits.extend(find_forbidden(item, f"{path}[{idx}]"))
    return hits


def has_forbidden(text):
    """단일 문자열에 공개 금지 문장이 있으면 True."""
    return bool(find_forbidden(text))
