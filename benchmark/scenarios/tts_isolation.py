"""TTS isolation benchmark scenario.

Sends 10-20 concurrent text-to-speech requests to the agent's /infer
endpoint (SSE) and measures the queue wait time — defined as the elapsed
time from the moment the request is sent to the moment the first SSE
event arrives.
"""

from __future__ import annotations

import asyncio
import os
import time

import httpx
from httpx_sse import aconnect_sse

AGENT_URL = os.getenv("AGENT_URL", "http://agent:8081")
TTS_ENDPOINT = f"{AGENT_URL}/infer"

# Sample phrases of varying length for realistic testing
_SAMPLE_TEXTS = [
    "Welcome to Sentinel, how may I help you today?",
    "Your account balance is four hundred and twenty-three rand and fifteen cents.",
    "I have scheduled your appointment for next Tuesday at ten a.m.",
    "Please hold while I transfer you to a specialist.",
    "Thank you for calling, have a wonderful day.",
    "Let me look up your policy details, one moment please.",
    "Your claim has been approved and payment will be processed within five business days.",
    "I can see you have two active policies on your account.",
    "Is there anything else I can assist you with?",
    "For security purposes, could you please verify your identity number?",
    "Our office hours are Monday to Friday, eight a.m. to five p.m.",
    "I understand your frustration and I am here to help resolve this.",
    "The premium for the gold plan is nine hundred and ninety-nine rand per month.",
    "Your reference number for this interaction is Sierra November four two seven.",
    "I will send a confirmation SMS to the number on file.",
    "The next available appointment is on Thursday the eighteenth of April.",
    "Your policy renewal date is the first of July two thousand and twenty-six.",
    "I have updated your contact details as requested.",
    "Please note that this call may be recorded for quality assurance.",
    "Thank you for your patience, I have all the information I need.",
]


async def _tts_request(
    client: httpx.AsyncClient,
    text: str,
) -> dict:
    """Send a single TTS inference request and measure queue wait time."""
    payload = {"call_sid": f"bench-tts-{id(text)}", "transcript": text, "stream": True}

    t_start = time.perf_counter()
    status = "ok"
    latency = 0.0

    try:
        async with aconnect_sse(
            client, "POST", TTS_ENDPOINT, json=payload, timeout=30.0
        ) as event_source:
            async for _event in event_source:
                # First SSE event received — record latency and break
                latency = time.perf_counter() - t_start
                break
            else:
                # Stream ended without any events
                latency = time.perf_counter() - t_start
                status = "empty_stream"
    except httpx.TimeoutException:
        latency = 30.0
        status = "timeout"
    except Exception as exc:  # noqa: BLE001
        latency = time.perf_counter() - t_start
        status = f"error: {exc}"

    return {"latency": latency, "status": status}


async def run(
    *,
    concurrency: int = 15,
    total_requests: int = 20,
) -> dict:
    """Entry point called by the benchmark runner.

    Fires *total_requests* concurrent SSE requests (capped to the number
    of sample texts available) and collects queue-wait-time latencies.
    """
    # Clamp to available sample texts, cycling if needed
    texts = [_SAMPLE_TEXTS[i % len(_SAMPLE_TEXTS)] for i in range(total_requests)]

    latencies: list[float] = []
    statuses: list[str] = []

    async with httpx.AsyncClient() as client:
        # Send requests in a single concurrent burst
        sem = asyncio.Semaphore(concurrency)

        async def _guarded(text: str) -> dict:
            async with sem:
                return await _tts_request(client, text)

        tasks = [asyncio.create_task(_guarded(t)) for t in texts]
        results = await asyncio.gather(*tasks)

    for r in results:
        latencies.append(r["latency"])
        statuses.append(r["status"])

    successful = sum(1 for s in statuses if s == "ok")
    return {
        "latencies": latencies,
        "statuses": statuses,
        "total_requests": total_requests,
        "successful": successful,
        "failed": total_requests - successful,
    }
