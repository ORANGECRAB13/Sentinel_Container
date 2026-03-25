"""Single-call end-to-end latency benchmark.

Connects via WebSocket to the Voice Gateway, sends a chunk of synthetic
u-law audio (silence), and measures the time until the first audio
response byte is received.
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import time
import uuid

import websockets

VOICE_GATEWAY_URL = os.getenv("VOICE_GATEWAY_URL", "http://voice-gateway:8080")

# Derive the WS URL from the HTTP URL
_ws_base = VOICE_GATEWAY_URL.replace("https://", "wss://").replace(
    "http://", "ws://"
)
WS_CALL_URL = f"{_ws_base}/ws/call"

# 20 ms of u-law silence (0xFF) at 8 kHz = 160 bytes
SILENCE_FRAME = bytes([0xFF] * 160)


async def _single_call() -> dict:
    """Execute one simulated Twilio-style WebSocket call.

    Returns a dict with ``latency`` (float, seconds) and ``status``
    (``"ok"`` or ``"error"``).
    """
    call_sid = f"bench-{uuid.uuid4().hex[:12]}"

    try:
        async with websockets.connect(
            WS_CALL_URL,
            additional_headers={"X-Call-Sid": call_sid},
            open_timeout=10,
            close_timeout=5,
        ) as ws:
            # -- Twilio "connected" event ----------------------------------
            connected_event = json.dumps(
                {
                    "event": "connected",
                    "protocol": "Call",
                    "version": "1.0.0",
                }
            )
            await ws.send(connected_event)

            # -- Twilio "start" event --------------------------------------
            start_event = json.dumps(
                {
                    "event": "start",
                    "sequenceNumber": "1",
                    "start": {
                        "streamSid": call_sid,
                        "accountSid": "bench",
                        "callSid": call_sid,
                        "mediaFormat": {
                            "encoding": "audio/x-mulaw",
                            "sampleRate": 8000,
                            "channels": 1,
                        },
                    },
                    "streamSid": call_sid,
                }
            )
            await ws.send(start_event)

            # -- Send silence audio frames & measure -----------------------
            t_start = time.perf_counter()

            # Send several frames to simulate ~200 ms of audio
            for seq in range(2, 12):
                media_event = json.dumps(
                    {
                        "event": "media",
                        "sequenceNumber": str(seq),
                        "media": {
                            "track": "inbound",
                            "chunk": str(seq),
                            "timestamp": str((seq - 2) * 20),
                            "payload": base64.b64encode(SILENCE_FRAME).decode(),
                        },
                        "streamSid": call_sid,
                    }
                )
                await ws.send(media_event)

            # Wait for the first audio response ----------------------------
            while True:
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=30)
                except asyncio.TimeoutError:
                    return {"latency": 30.0, "status": "timeout"}

                # Accept either binary audio or a JSON media event
                if isinstance(raw, bytes):
                    break
                try:
                    msg = json.loads(raw)
                    if msg.get("event") == "media":
                        break
                except (json.JSONDecodeError, TypeError):
                    break

            t_end = time.perf_counter()
            latency = t_end - t_start

            # Graceful close -----------------------------------------------
            stop_event = json.dumps(
                {"event": "stop", "streamSid": call_sid}
            )
            await ws.send(stop_event)

            return {"latency": latency, "status": "ok"}

    except Exception as exc:  # noqa: BLE001
        return {"latency": 0.0, "status": f"error: {exc}"}


async def run(
    *,
    concurrency: int = 1,
    total_requests: int = 1,
) -> dict:
    """Entry point called by the benchmark runner.

    For the single-call scenario we execute calls sequentially (one at a
    time), ``total_requests`` times.
    """
    latencies: list[float] = []
    statuses: list[str] = []

    for _ in range(total_requests):
        result = await _single_call()
        latencies.append(result["latency"])
        statuses.append(result["status"])

    successful = sum(1 for s in statuses if s == "ok")
    return {
        "latencies": latencies,
        "statuses": statuses,
        "total_requests": total_requests,
        "successful": successful,
        "failed": total_requests - successful,
    }
