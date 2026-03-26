"""FastAPI application for the Sentinel Voice Gateway service.

Provides the HTTP health endpoint and the WebSocket endpoint for
Twilio Media Streams. Manages the TTS connection pool lifecycle.
"""

from __future__ import annotations

import io
import os
import struct
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Query, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse

from app.logging_config import logger
from app.tts.pool import PoolExhaustedError, TTSPool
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

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)




def _build_wav(pcm_16k: bytes) -> bytes:
    """Wrap raw PCM 16-bit 16kHz mono data in a RIFF WAV header."""
    num_channels = 1
    sample_rate = 16000
    bits_per_sample = 16
    byte_rate = sample_rate * num_channels * bits_per_sample // 8
    block_align = num_channels * bits_per_sample // 8
    data_size = len(pcm_16k)

    buf = io.BytesIO()
    buf.write(b"RIFF")
    buf.write(struct.pack("<I", 36 + data_size))
    buf.write(b"WAVE")
    buf.write(b"fmt ")
    buf.write(struct.pack("<I", 16))           # chunk size
    buf.write(struct.pack("<H", 1))            # PCM format
    buf.write(struct.pack("<H", num_channels))
    buf.write(struct.pack("<I", sample_rate))
    buf.write(struct.pack("<I", byte_rate))
    buf.write(struct.pack("<H", block_align))
    buf.write(struct.pack("<H", bits_per_sample))
    buf.write(b"data")
    buf.write(struct.pack("<I", data_size))
    buf.write(pcm_16k)
    return buf.getvalue()


def _streaming_wav_header() -> bytes:
    """Build a WAV header for streaming (unknown data size)."""
    num_channels = 1
    sample_rate = 16000
    bits_per_sample = 16
    byte_rate = sample_rate * num_channels * bits_per_sample // 8
    block_align = num_channels * bits_per_sample // 8
    # Use max uint32 for unknown streaming size
    max_size = 0x7FFFFFFF

    buf = io.BytesIO()
    buf.write(b"RIFF")
    buf.write(struct.pack("<I", max_size))
    buf.write(b"WAVE")
    buf.write(b"fmt ")
    buf.write(struct.pack("<I", 16))
    buf.write(struct.pack("<H", 1))            # PCM format
    buf.write(struct.pack("<H", num_channels))
    buf.write(struct.pack("<I", sample_rate))
    buf.write(struct.pack("<I", byte_rate))
    buf.write(struct.pack("<H", block_align))
    buf.write(struct.pack("<H", bits_per_sample))
    buf.write(b"data")
    buf.write(struct.pack("<I", max_size - 36))
    return buf.getvalue()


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


@app.get("/tts")
async def tts_endpoint(text: str = Query(..., min_length=1)):
    """Synthesize text via ElevenLabs and stream WAV audio.

    Used by the web frontend for browser-based voice output.
    Streams audio chunks as they arrive from ElevenLabs so the browser
    can begin playback before synthesis is complete.
    """
    if not text.strip():
        raise HTTPException(status_code=400, detail="text is required")

    tts_pool: TTSPool = app.state.tts_pool
    try:
        conn = await tts_pool.acquire()
    except PoolExhaustedError:
        raise HTTPException(status_code=503, detail="TTS pool exhausted")

    async def _stream_wav():
        try:
            yield _streaming_wav_header()
            async for chunk in conn.send_text(text):
                yield chunk
        except Exception as exc:
            logger.error("TTS streaming error", extra={"error": str(exc)})
        finally:
            await tts_pool.release(conn)

    return StreamingResponse(_stream_wav(), media_type="audio/wav")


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
