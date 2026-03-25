"""FastAPI application for the Sentinel Agent service.

Provides:
- /health endpoint (checks Redis and LLM connectivity)
- /infer SSE streaming endpoint (via infer router)
"""

from __future__ import annotations

from contextlib import asynccontextmanager

import redis.asyncio as redis_lib
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app import cache, session
from app.chat import router as chat_router
from app.infer import router as infer_router
from app.llm_client import check_health as llm_health_check, close_client
from app.logging_config import logger


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage startup and shutdown lifecycle events."""
    logger.info("Agent service starting up")
    yield
    logger.info("Agent service shutting down")
    await session.close_pool()
    await cache.close_pool()
    await close_client()
    # Close calendar tool's Redis pool
    try:
        from app.tools.calendar import _pool as cal_pool
        if cal_pool is not None:
            await cal_pool.aclose()
    except Exception:
        pass


app = FastAPI(
    title="Sentinel Agent",
    description="AI inference agent for the Sentinel UNSW call centre",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(infer_router)
app.include_router(chat_router)


@app.get("/health")
async def health():
    """Health check endpoint.

    Verifies connectivity to:
    - Redis (session store and cache)
    - LLM server (SGLang)

    Returns 200 with component statuses, or 503 if any component is down.
    """
    redis_ok = False
    llm_ok = False

    # Check Redis
    try:
        r = redis_lib.from_url(session.REDIS_URL, decode_responses=True)
        await r.ping()
        redis_ok = True
        await r.aclose()
    except Exception as exc:
        logger.warning("Redis health check failed: %s", exc)

    # Check LLM
    llm_ok = await llm_health_check()

    healthy = redis_ok and llm_ok
    status = "healthy" if healthy else "degraded"
    code = 200 if healthy else 503

    return JSONResponse(
        status_code=code,
        content={
            "status": status,
            "components": {
                "redis": "ok" if redis_ok else "unavailable",
                "llm": "ok" if llm_ok else "unavailable",
            },
        },
    )
