"""web/외부 API 계층 표와 실제 라우트 일치 테스트. 경로 불변 보장."""
from app.api.layers import ENDPOINT_LAYERS
from app.main import app


def _actual():
    out = set()
    for path, ops in app.openapi()["paths"].items():
        if not path.startswith("/api/"):
            continue
        for method in ops:
            if method.upper() in ("GET", "POST", "PATCH", "DELETE"):
                out.add((method.upper(), path))
    return out


def test_계층표와_라우트_일치():
    assert _actual() == set(ENDPOINT_LAYERS)


def test_외부_post는_전부_external():
    for (method, _path), layer in ENDPOINT_LAYERS.items():
        if method in ("POST", "PATCH", "DELETE"):
            assert layer == "external"


def test_web_get_목록():
    web = {p for (m, p), layer in ENDPOINT_LAYERS.items() if layer == "web"}
    assert "/api/signals" in web
    assert "/api/judge-screen" in web
    assert "/api/llm-judgments/summary" in web
