"""web용 API 라우터 모음. 공개 GET만 제공한다."""
from .candidates import router as candidates_router
from .catalog import router as catalog_router
from .information import router as information_router
from .judge_screen import router as judge_screen_router
from .market import router as market_router
from .paper_trading import router as paper_trading_router
from .plan_performance import router as plan_performance_router
from .signals import router as signals_router

WEB_ROUTERS = [
    signals_router,
    market_router,
    paper_trading_router,
    plan_performance_router,
    judge_screen_router,
    catalog_router,
    candidates_router,
    information_router,
]
