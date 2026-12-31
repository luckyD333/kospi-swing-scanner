"""외부 서비스 연동용 API 라우터 모음.

외부(뮤즈·피클 등)에 종목을 제공하고 종목별 추가 정보를 받는 라우터다.
일부 라우터는 web 조회 GET도 함께 갖고 있으며, 엔드포인트별 계층은
`layers.ENDPOINT_LAYERS`가 고정한다.
"""
from .bars import router as bars_router
from .external_data import router as external_data_router
from .external_information import router as external_information_router
from .external_services import router as external_services_router
from .llm_judgments import router as llm_judgments_router
from .llm_state import router as llm_state_router
from .llm_targets import router as llm_targets_router
from .muse_market import router as muse_market_router
from .muse_results import router as muse_results_router
from .plan_judgments import router as plan_judgments_router
from .stocks import router as stocks_router

EXTERNAL_ROUTERS = [
    external_services_router,
    external_data_router,
    external_information_router,
    bars_router,
    stocks_router,
    plan_judgments_router,
    llm_targets_router,  # /llm-judgments/{ticker} 보다 먼저 등록해야 한다
    llm_judgments_router,
    llm_state_router,
    muse_results_router,
    muse_market_router,
]
