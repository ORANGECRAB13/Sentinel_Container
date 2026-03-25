"""FastAPI application for the Sentinel Voice Gateway service.

Provides the HTTP health endpoint and the WebSocket endpoint for
Twilio Media Streams. Manages the TTS connection pool lifecycle.
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, WebSocket

from app.logging_config import logger
from app.tts.pool import TTSPool
from app.ws_manager import handle_call

AGENT_SERVICE_URL = os.environ.get("AGENT_SERVICE_URL", "http://agent:8081")
HEALTH_CHECK_TIMEOUT_SECS = float(os.environ.get("HEALTH_CHECK_TIMEOUT_SECS", "5.0"))


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage startup and shutdown of long-lived resources."""
    # --- Startup ---
    logger.info("Voice Gateway starting up")

    tts_pool = TTSPool()
    try:
        await tts_pool.start()
    except Exception:
        logger.exception("Failed to start TTS pool (continuing with degraded mode)")

    app.state.tts_pool = tts_pool
    logger.info("Voice Gateway startup complete")

    yield

    # --- Shutdown ---
    logger.info("Voice Gateway shutting down")
    await tts_pool.close()
    logger.info("Voice Gateway shutdown complete")


app = FastAPI(
    title="Sentinel Voice Gateway",
    version="1.0.0",
    lifespan=lifespan,
)


@app.get("/health")
async def health_check():
    """Health check endpoint.

    Verifies that:
    - The service itself is running
    - The agent service is reachable
    - The TTS pool has available connections
    """
    status = {"service": "voice-gateway", "status": "healthy", "checks": {}}

    # Check agent service connectivity
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(HEALTH_CHECK_TIMEOUT_SECS)
        ) as client:
            resp = await client.get(f"{AGENT_SERVICE_URL}/health")
            agent_healthy = resp.status_code == 200
    except Exception as exc:
        agent_healthy = False
        logger.warning(
            "Agent service health check failed",
            extra={"error": str(exc)},
        )

    status["checks"]["agent_service"] = "healthy" if agent_healthy else "unhealthy"

    # Check TTS pool
    tts_pool: TTSPool = app.state.tts_pool
    pool_ok = tts_pool.idle_count > 0 or tts_pool.active_count > 0
    status["checks"]["tts_pool"] = {
        "status": "healthy" if pool_ok else "degraded",
        "idle": tts_pool.idle_count,
        "active": tts_pool.active_count,
    }

    # Overall status
    if not agent_healthy:
        status["status"] = "degraded"

    return status


@app.websocket("/ws/call")
async def websocket_call(websocket: WebSocket):
    """Twilio Media Stream WebSocket endpoint.

    Each connection handles one phone call through the full
    audio -> STT -> Agent -> TTS -> audio pipeline.
    """
    await handle_call(
        websocket=websocket,
        app_state={"tts_pool": app.state.tts_pool},
    )
