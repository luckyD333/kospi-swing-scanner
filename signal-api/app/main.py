import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api.external import EXTERNAL_ROUTERS
from .api.web import WEB_ROUTERS

app = FastAPI(title="Signal API", version="1.0.0")

_origins = os.getenv("SIGNAL_API_CORS_ORIGINS", "http://localhost:3000")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in _origins.split(",") if o.strip()],
    allow_methods=["GET"],
    allow_headers=["*"],
)

# web용 API와 외부 연동용 API를 분리해 등록한다. 경로는 기존과 동일하다.
for _router in WEB_ROUTERS:
    app.include_router(_router, prefix="/api")
for _router in EXTERNAL_ROUTERS:
    app.include_router(_router, prefix="/api")
