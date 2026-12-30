import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api.judge_screen import router as judge_screen_router
from .api.llm_judgments import router as llm_judgments_router
from .api.llm_state import router as llm_state_router
from .api.llm_targets import router as llm_targets_router
from .api.market import router as market_router
from .api.muse_market import router as muse_market_router
from .api.muse_results import router as muse_results_router
from .api.paper_trading import router as paper_trading_router
from .api.plan_judgments import router as plan_judgments_router
from .api.plan_performance import router as plan_performance_router
from .api.signals import router as signals_router

app = FastAPI(title="Signal API", version="1.0.0")

_origins = os.getenv("SIGNAL_API_CORS_ORIGINS", "http://localhost:3000")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in _origins.split(",") if o.strip()],
    allow_methods=["GET"],
    allow_headers=["*"],
)

app.include_router(signals_router, prefix="/api")
app.include_router(market_router, prefix="/api")
app.include_router(paper_trading_router, prefix="/api")
app.include_router(plan_performance_router, prefix="/api")
app.include_router(plan_judgments_router, prefix="/api")
app.include_router(llm_targets_router, prefix="/api")  # /llm-judgments/{ticker} 보다 먼저 등록해야 한다
app.include_router(llm_judgments_router, prefix="/api")
app.include_router(llm_state_router, prefix="/api")
app.include_router(muse_results_router, prefix="/api")
app.include_router(judge_screen_router, prefix="/api")
app.include_router(muse_market_router, prefix="/api")
