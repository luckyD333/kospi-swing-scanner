#!/usr/bin/env python3
"""최종 추천(results), 시황(market), 종목별 분석(analysis)을 sigbora 로 전송한다.

사용법:
  python3 send.py results <payload.json>          # POST /api/muse-results (최종 10 전용)
  python3 send.py market  <payload.json>          # POST /api/muse-market
  python3 send.py analysis <code> <payload.json>  # POST /api/stocks/{code}/analysis
  python3 send.py analysis-targets                # mode=full 대상과 분석 누락/최신 상태 조회

종료 코드: 0 성공, 2 호출자가 고쳐 1회 재전송해야 함(검증 실패·422·413),
3 인증/설정 오류(401/503), 4 저장 여부 확인 불가,
5 오래된 분석(409)으로 보내지 않음.
market 은 여섯 필드만 허용하고 source="muse" 를 강제하며 body_markdown 은
200KB 이하, 공개 금지 문장이 있으면 보내지 않는다.
analysis 는 거장·전문가 각 정확히 12명, 필드 길이와 evidence 형식을 검증한다.
시세·수급·차트·공시·뉴스 원시 데이터는 서버가 직접 조회하므로 보내지 않는다.
"""
import concurrent.futures
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import client  # noqa: E402

MARKET_FIELDS = {"generated_at", "source", "kind", "title", "body_markdown", "news_items"}
MARKET_BODY_MAX_BYTES = 200 * 1024
PATHS = {"results": "/api/muse-results", "market": "/api/muse-market"}

ANALYSIS_REQUIRED = {"generated_at", "summary", "risks", "agreement",
                     "disagreement", "masters", "experts"}
ANALYSIS_OPTIONAL = {"evidence"}
ANALYSIS_TEXT_MAX = {"summary": 2000, "risks": 2000,
                     "agreement": 1500, "disagreement": 1500}
OPINION_FIELDS = {"name", "verdict", "reason"}
OPINION_MAX = {"name": 60, "verdict": 30, "reason": 1500}
EVIDENCE_FIELDS = {"kind", "title", "url", "published_at",
                   "source", "section", "clause", "impact"}
CODE_RE = re.compile(r"^[A-Za-z0-9]{6}$")


def validate_market(payload):
    """market 페이로드 검증. 문제 목록을 돌려준다(비어 있으면 통과)."""
    problems = []
    fields = set(payload)
    if fields != MARKET_FIELDS:
        problems.append(f"여섯 필드만 허용: 빠진 필드 {sorted(MARKET_FIELDS - fields)}, "
                        f"추가 필드 {sorted(fields - MARKET_FIELDS)}")
    if payload.get("source") != "muse":
        problems.append('source 는 "muse" 여야 함')
    body = payload.get("body_markdown")
    if isinstance(body, str) and len(body.encode("utf-8")) > MARKET_BODY_MAX_BYTES:
        problems.append(f"body_markdown 이 200KB 초과: {len(body.encode('utf-8'))} bytes")
    return problems


def _parse_time(value):
    """시간대 포함 ISO 8601 문자열이면 datetime, 아니면 None."""
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def validate_analysis(code, payload, now=None):
    """종목별 분석 페이로드 검증. 문제 목록을 돌려준다(비어 있으면 통과)."""
    problems = []
    if not isinstance(code, str) or not CODE_RE.match(code):
        problems.append(f"code 는 영문·숫자 6자리여야 함: {code!r}")
    fields = set(payload)
    missing = ANALYSIS_REQUIRED - fields
    extra = fields - ANALYSIS_REQUIRED - ANALYSIS_OPTIONAL
    if missing:
        problems.append(f"빠진 필드 {sorted(missing)}")
    if extra:
        problems.append(f"추가 필드 {sorted(extra)} (원시 시세·수급·차트·공시·뉴스는 보내지 않음)")

    generated = _parse_time(payload.get("generated_at"))
    if generated is None:
        problems.append("generated_at 은 시간대 포함 ISO 8601 이어야 함")
    elif generated > (now or datetime.now(timezone.utc)):
        problems.append("generated_at 이 미래 시각임")

    for field, limit in ANALYSIS_TEXT_MAX.items():
        value = payload.get(field)
        if not isinstance(value, str) or not value.strip():
            problems.append(f"{field} 는 비어 있지 않은 문자열이어야 함")
        elif len(value) > limit:
            problems.append(f"{field} 가 {limit}자 초과: {len(value)}자")

    seen_names = {}
    for group in ("masters", "experts"):
        opinions = payload.get(group)
        if not isinstance(opinions, list) or len(opinions) != 12:
            count = len(opinions) if isinstance(opinions, list) else "목록 아님"
            problems.append(f"{group} 는 정확히 12개여야 함: {count}")
            continue
        for index, opinion in enumerate(opinions):
            where = f"{group}[{index}]"
            if not isinstance(opinion, dict) or set(opinion) != OPINION_FIELDS:
                problems.append(f"{where} 필드는 name/verdict/reason 만 허용")
                continue
            for field, limit in OPINION_MAX.items():
                value = opinion[field]
                if not isinstance(value, str) or not value.strip():
                    problems.append(f"{where}.{field} 는 비어 있지 않은 문자열이어야 함")
                elif len(value) > limit:
                    problems.append(f"{where}.{field} 가 {limit}자 초과: {len(value)}자")
            name = opinion.get("name")
            if isinstance(name, str):
                if name in seen_names:
                    problems.append(f"같은 사람 중복 전송: {name} ({seen_names[name]}와 {where})")
                seen_names[name] = where

    evidence = payload.get("evidence", [])
    if not isinstance(evidence, list) or len(evidence) > 20:
        problems.append("evidence 는 최대 20건 목록이어야 함")
    else:
        for index, item in enumerate(evidence):
            where = f"evidence[{index}]"
            if not isinstance(item, dict) or set(item) != EVIDENCE_FIELDS:
                problems.append(f"{where} 필드는 {sorted(EVIDENCE_FIELDS)} 만 허용")
                continue
            if item["kind"] not in ("disclosure", "news"):
                problems.append(f"{where}.kind 는 disclosure 또는 news 여야 함")
            if not isinstance(item["url"], str) or not item["url"].startswith("https://"):
                problems.append(f"{where}.url 은 HTTPS 원문 주소여야 함")
            if _parse_time(item["published_at"]) is None:
                problems.append(f"{where}.published_at 은 시간대 포함 ISO 8601 이어야 함")
            for field in ("title", "source", "section", "clause", "impact"):
                if not isinstance(item[field], str) or not item[field].strip():
                    problems.append(f"{where}.{field} 는 비어 있지 않은 문자열이어야 함")
    return problems


def report(status, body, **extra):
    out = {"http_status": status, "response": body}
    out.update(extra)
    print(json.dumps(out, ensure_ascii=False))


def check_market_stored(payload):
    """5xx/응답 없음 뒤 GET /api/muse-market 으로 저장 여부를 확인한다."""
    status, body = client.request("GET", "/api/muse-market", auth=False)
    if status != 200 or not isinstance(body, dict):
        return False, {"check_http_status": status, "check_response": body}
    latest = body.get("latest") or {}
    stored = (latest.get("generated_at") == payload.get("generated_at")
              and latest.get("title") == payload.get("title")
              and latest.get("source") == payload.get("source")
              and latest.get("kind") == payload.get("kind"))
    return stored, {"check_http_status": status,
                    "latest_generated_at": latest.get("generated_at"),
                    "latest_title": latest.get("title")}


def send(kind, payload):
    path = PATHS[kind]
    status, body = client.request("POST", path, payload)
    if status in (200, 201):
        report(status, body, sent=kind)
        return 0
    if status == 422:
        report(status, body, sent=kind, action="본문을 고쳐 1회 재전송")
        return 2
    if status == 413:
        report(status, body, sent=kind, action="본문을 줄여 1회 재전송")
        return 2
    if status in (401, 503):
        report(status, body, sent=kind, action="인증/설정 오류로 중단")
        return 3
    if status == 0 or status >= 500:
        if kind == "market":
            stored, check = check_market_stored(payload)
            report(status, body, sent=kind, stored_confirmed=stored, **check)
            return 0 if stored else 4
        # results 는 같은 본문으로 1회 재전송한다.
        status, body = client.request("POST", path, payload)
        if status in (200, 201):
            report(status, body, sent=kind, retried=True)
            return 0
        if status == 422:
            report(status, body, sent=kind, retried=True, action="본문을 고쳐 1회 재전송")
            return 2
        if status in (401, 503):
            report(status, body, sent=kind, retried=True, action="인증/설정 오류로 중단")
            return 3
        report(status, body, sent=kind, retried=True, action="저장 여부 확인 불가")
        return 4
    report(status, body, sent=kind)
    return 2


def check_analysis_stored(code, payload):
    """공개 GET 으로 같은 generated_at 분석이 저장됐는지 확인한다."""
    status, body = client.request("GET", f"/api/stocks/{code}/analysis", auth=False)
    stored = (status == 200 and isinstance(body, dict)
              and body.get("generated_at") == payload.get("generated_at"))
    return stored, {"check_http_status": status,
                    "stored_generated_at": body.get("generated_at")
                    if isinstance(body, dict) else None}


def send_analysis(code, payload):
    """POST /api/stocks/{code}/analysis 한 종목 전송. 성공은 201."""
    path = f"/api/stocks/{code}/analysis"
    status, body = client.request("POST", path, payload)
    if status == 201:
        report(status, body, sent="analysis", code=code)
        return 0
    if status == 409:
        # 더 새로운 분석이 이미 있음. 오래된 본문으로 덮지 않는다.
        report(status, body, sent="analysis", code=code,
               action="더 새로운 분석이 있어 재전송하지 않음")
        return 5
    if status == 422:
        report(status, body, sent="analysis", code=code, action="본문을 고쳐 1회 재전송")
        return 2
    if status == 413:
        report(status, body, sent="analysis", code=code, action="본문을 줄여 1회 재전송")
        return 2
    if client.is_abort(status, body):
        report(status, body, sent="analysis", code=code, action="인증/설정 오류로 중단")
        return 3
    if status == 0 or status >= 500:
        stored, check = check_analysis_stored(code, payload)
        if stored:
            report(status, body, sent="analysis", code=code,
                   stored_confirmed=True, **check)
            return 0
        # 저장되지 않았을 때만 같은 본문(evidence 포함)을 1회 재전송한다.
        status, body = client.request("POST", path, payload)
        if status == 201:
            report(status, body, sent="analysis", code=code, retried=True)
            return 0
        if status == 409:
            report(status, body, sent="analysis", code=code, retried=True,
                   action="더 새로운 분석이 있어 재전송하지 않음")
            return 5
        if status == 422:
            report(status, body, sent="analysis", code=code, retried=True,
                   action="본문을 고쳐 1회 재전송")
            return 2
        if client.is_abort(status, body):
            report(status, body, sent="analysis", code=code, retried=True,
                   action="인증/설정 오류로 중단")
            return 3
        report(status, body, sent="analysis", code=code, retried=True,
               stored_confirmed=False, **check)
        return 4
    report(status, body, sent="analysis", code=code)
    return 2


def analysis_targets():
    """mode=full 대상 전체와 종목별 분석 존재 여부·생성 시각을 조회한다.

    delta 만으로는 24인 분석 누락을 알 수 없으므로 항상 full 을 쓴다.
    출력은 내부 작업용이다. sources 를 공개 문장이나 보고에 그대로 옮기지 않는다.
    """
    status, body = client.request("GET", "/api/llm-judgments/targets?mode=full")
    if client.is_abort(status, body):
        report(status, body, action="인증/설정 오류로 중단")
        return 3
    if status != 200 or not isinstance(body, dict) or not isinstance(body.get("targets"), list):
        report(status, body, action="대상 조회 실패")
        return 4

    def check(target):
        code = target.get("code")
        check_status, analysis = client.request(
            "GET", f"/api/stocks/{code}/analysis", auth=False)
        return {
            "code": code,
            "name": target.get("name"),
            "sources": target.get("sources") or [],
            "analysis_http_status": check_status,
            "analysis_generated_at": analysis.get("generated_at")
            if isinstance(analysis, dict) else None,
        }

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        rows = list(pool.map(check, body["targets"]))
    missing = [row for row in rows if row["analysis_generated_at"] is None]
    print(json.dumps({
        "targets_generated_at": body.get("generated_at"),
        "count": len(rows),
        "missing_count": len(missing),
        "unavailable_sources": body.get("unavailable_sources") or [],
        "targets": rows,
    }, ensure_ascii=False))
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv == ["analysis-targets"]:
        return analysis_targets()
    if len(argv) == 3 and argv[0] == "analysis":
        kind, code, payload_path = argv
    elif len(argv) == 2 and argv[0] in PATHS:
        kind, payload_path = argv
        code = None
    else:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        payload = json.loads(Path(payload_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(json.dumps({"error": "payload_read_failed", "detail": str(exc)[:300]},
                         ensure_ascii=False))
        return 2
    if not isinstance(payload, dict):
        print(json.dumps({"error": "payload_not_object"}, ensure_ascii=False))
        return 2

    if kind == "market":
        problems = validate_market(payload)
    elif kind == "analysis":
        problems = validate_analysis(code, payload)
    else:
        problems = []
    forbidden = client.find_forbidden(payload)
    if forbidden:
        problems.append("공개 금지 문장: "
                        + ", ".join(f"{path}({label})" for path, label in forbidden))
    if problems:
        print(json.dumps({"error": "validation_failed", "problems": problems},
                         ensure_ascii=False))
        return 2
    if kind == "analysis":
        return send_analysis(code, payload)
    return send(kind, payload)


if __name__ == "__main__":
    sys.exit(main())
