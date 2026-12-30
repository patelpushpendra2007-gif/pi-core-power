"""CTF-Forge backend. Run with: uvicorn app.main:app"""
from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from .api import auth, files, misc, sessions, ws
from .sandbox.base import SandboxError
from .security import origin_ok
from .services import services

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    await services.start()
    yield
    await services.stop()


app = FastAPI(title="CTF-Forge", version="1.0.0", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")


@app.middleware("http")
async def guard(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    if request.method not in ("GET", "HEAD", "OPTIONS") and not origin_ok(request):
        return JSONResponse({"detail": "Cross-site request refused."}, 403)
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.exception_handler(SandboxError)
async def sandbox_error(_: Request, exc: SandboxError) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, 503)


for module in (auth, sessions, files, misc, ws):
    app.include_router(module.router)
