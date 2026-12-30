"""API 계층 분리: web용과 외부 서비스 연동용.

- web API: 브라우저(signal-web)가 토큰 없이 읽는 공개 GET. 공개 가공 규칙
  (수식 가격·보유 정보·투표 수 제거)이 적용된다.
- 외부 API: 외부 서비스(뮤즈·피클 등)가 X-Muse-Token 인증으로 종목을
  제공받고(인증 GET) 종목별 추가 정보를 저장하는(POST) 연동 API.

일부 라우터는 한 파일에 web GET과 외부 POST가 함께 있다(muse-results 등).
경로는 기존과 동일하게 유지하고, 아래 표가 엔드포인트별 계층을 고정한다.
새 엔드포인트를 추가하면 이 표와 docs/architecture.md를 함께 갱신해야 하며,
테스트가 표와 실제 라우트의 일치를 강제한다.
"""
from __future__ import annotations

# (method, path) -> "web" | "external"
ENDPOINT_LAYERS: dict[tuple[str, str], str] = {
    # web: 공개 조회
    ("GET", "/api/health"): "web",
    ("GET", "/api/signals"): "web",
    ("GET", "/api/signals/{ticker}"): "web",
    ("GET", "/api/market"): "web",
    ("GET", "/api/judge-screen"): "web",
    ("GET", "/api/muse-results"): "web",
    ("GET", "/api/muse-market"): "web",
    ("GET", "/api/performance"): "web",
    ("GET", "/api/plan-performance"): "web",
    ("GET", "/api/plan-judgments"): "web",
    ("GET", "/api/llm-judgments/summary"): "web",
    ("GET", "/api/llm-judgments/{ticker}"): "web",
    # external: 외부 서비스 제공(인증 GET)
    ("GET", "/api/llm-state/{ticker}"): "external",
    ("GET", "/api/llm-judgments/targets"): "external",
    ("GET", "/api/plan-candidates"): "external",
    # external: 외부 서비스 수신(인증 POST)
    ("POST", "/api/muse-results"): "external",
    ("POST", "/api/muse-market"): "external",
    ("POST", "/api/plan-judgments"): "external",
    ("POST", "/api/llm-judgments"): "external",
    ("POST", "/api/llm-judgments/batch"): "external",
}
