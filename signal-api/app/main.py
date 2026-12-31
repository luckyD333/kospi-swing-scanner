import os

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .api.external import EXTERNAL_ROUTERS
from .api.web import WEB_ROUTERS
from .services.external_auth import TokenRejected

app = FastAPI(title="Signal API", version="1.0.0")

_origins = os.getenv("SIGNAL_API_CORS_ORIGINS", "http://localhost:3000")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in _origins.split(",") if o.strip()],
    allow_methods=["GET"],
    allow_headers=["*"],
)


@app.exception_handler(TokenRejected)
def token_rejected(request: Request, exc: TokenRejected) -> JSONResponse:
    return exc.response


# web용 API와 외부 연동용 API를 분리해 등록한다. 경로는 기존과 동일하다.
for _router in WEB_ROUTERS:
    app.include_router(_router, prefix="/api")
for _router in EXTERNAL_ROUTERS:
    app.include_router(_router, prefix="/api")
