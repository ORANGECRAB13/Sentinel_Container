"""Concurrent-calls benchmark scenario.

Runs N simultaneous WebSocket calls via asyncio.gather and measures
per-call latency as well as overall throughput.  Reports a degradation
curve by comparing single-call baseline latency to latency under load.
"""

from __future__ import annotations

import asyncio
import math
import os
import time

from scenarios.single_call import _single_call


async def _run_batch(batch_size: int) -> list[dict]:
    """Fire *batch_size* calls concurrently and return their results."""
    tasks = [asyncio.create_task(_single_call()) for _ in range(batch_size)]
    return await asyncio.gather(*tasks)


async def run(
    *,
    concurrency: int = 5,
    total_requests: int = 20,
) -> dict:
    """Entry point called by the benchmark runner.

    Sends *total_requests* calls in batches of *concurrency*.  Measures
    per-call latency, overall throughput, and degradation relative to
    the first batch.
    """
    latencies: list[float] = []
    statuses: list[str] = []
    batch_avg_latencies: list[float] = []

    num_batches = math.ceil(total_requests / concurrency)
    remaining = total_requests

    wall_start = time.perf_counter()

    for _ in range(num_batches):
        batch_size = min(concurrency, remaining)
        remaining -= batch_size

        results = await _run_batch(batch_size)

        batch_lats: list[float] = []
        for r in results:
            latencies.append(r["latency"])
            statuses.append(r["status"])
            batch_lats.append(r["latency"])

        batch_avg_latencies.append(
            sum(batch_lats) / len(batch_lats) if batch_lats else 0.0
        )

    wall_end = time.perf_counter()
    wall_elapsed = wall_end - wall_start

    successful = sum(1 for s in statuses if s == "ok")
    throughput = successful / wall_elapsed if wall_elapsed > 0 else 0.0

    # Degradation: compare first batch avg to last batch avg
    baseline = batch_avg_latencies[0] if batch_avg_latencies else 0.0
    final = batch_avg_latencies[-1] if batch_avg_latencies else 0.0
    degradation_pct = (
        ((final - baseline) / baseline * 100.0) if baseline > 0 else 0.0
    )

    return {
        "latencies": latencies,
        "statuses": statuses,
        "total_requests": total_requests,
        "successful": successful,
        "failed": total_requests - successful,
        "throughput_rps": throughput,
        "wall_time_s": round(wall_elapsed, 4),
        "concurrency": concurrency,
        "batch_avg_latencies": [round(b, 6) for b in batch_avg_latencies],
        "degradation_pct": round(degradation_pct, 2),
    }
