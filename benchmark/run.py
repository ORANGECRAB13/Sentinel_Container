"""Sentinel Benchmark Runner.

Reads configuration from environment variables and dispatches to the
appropriate scenario module.  Results are printed as a Rich table and
exported to JSON + CSV.
"""

from __future__ import annotations

import asyncio
import csv
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
from rich.console import Console
from rich.table import Table

# ---------------------------------------------------------------------------
# Scenario registry – lazy imports so we only load what we need
# ---------------------------------------------------------------------------

SCENARIO_REGISTRY: dict[str, str] = {
    "single_call": "scenarios.single_call",
    "concurrent_calls": "scenarios.concurrent_calls",
    "tts_isolation": "scenarios.tts_isolation",
    "tool_calling": "scenarios.tool_calling",
}

console = Console()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _latency_percentiles(latencies: list[float]) -> dict[str, float]:
    """Return p50 / p95 / p99 from a list of latency values (seconds)."""
    if not latencies:
        return {"p50": 0.0, "p95": 0.0, "p99": 0.0}
    arr = np.array(latencies)
    return {
        "p50": float(np.percentile(arr, 50)),
        "p95": float(np.percentile(arr, 95)),
        "p99": float(np.percentile(arr, 99)),
    }


def _print_results(scenario: str, results: dict) -> None:
    """Render a Rich table for the benchmark results."""
    table = Table(title=f"Benchmark Results – {scenario}")
    table.add_column("Metric", style="cyan", no_wrap=True)
    table.add_column("Value", style="green")

    latencies = results.get("latencies", [])
    pcts = _latency_percentiles(latencies)

    table.add_row("Total requests", str(results.get("total_requests", len(latencies))))
    table.add_row("Successful", str(results.get("successful", len(latencies))))
    table.add_row("Failed", str(results.get("failed", 0)))
    table.add_row("p50 latency (s)", f"{pcts['p50']:.4f}")
    table.add_row("p95 latency (s)", f"{pcts['p95']:.4f}")
    table.add_row("p99 latency (s)", f"{pcts['p99']:.4f}")

    if "throughput_rps" in results:
        table.add_row("Throughput (req/s)", f"{results['throughput_rps']:.2f}")
    if "accuracy_pct" in results:
        table.add_row("Accuracy (%)", f"{results['accuracy_pct']:.1f}")

    # Scenario-specific extras
    for key, val in results.items():
        if key not in {
            "latencies",
            "total_requests",
            "successful",
            "failed",
            "throughput_rps",
            "accuracy_pct",
        }:
            table.add_row(key, str(val))

    console.print(table)


def _export_results(scenario: str, results: dict) -> None:
    """Write results to JSON and CSV files in /app/results/."""
    out_dir = Path(os.getenv("BENCH_OUTPUT_DIR", "/app/results"))
    out_dir.mkdir(parents=True, exist_ok=True)

    ts = int(time.time())
    base = f"{scenario}_{ts}"

    # JSON -----------------------------------------------------------------
    json_path = out_dir / f"{base}.json"
    with open(json_path, "w") as fh:
        json.dump(
            {
                "scenario": scenario,
                "timestamp": ts,
                **results,
                **_latency_percentiles(results.get("latencies", [])),
            },
            fh,
            indent=2,
            default=str,
        )
    console.print(f"[dim]JSON  -> {json_path}[/dim]")

    # CSV ------------------------------------------------------------------
    csv_path = out_dir / f"{base}.csv"
    latencies = results.get("latencies", [])
    with open(csv_path, "w", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["request_index", "latency_s", "status"])
        statuses = results.get("statuses", ["ok"] * len(latencies))
        for idx, (lat, st) in enumerate(zip(latencies, statuses)):
            writer.writerow([idx, f"{lat:.6f}", st])
    console.print(f"[dim]CSV   -> {csv_path}[/dim]")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------


async def main() -> None:
    scenario = os.getenv("BENCH_SCENARIO", "single_call")
    concurrency = int(os.getenv("BENCH_CONCURRENCY", "1"))
    total_requests = int(os.getenv("BENCH_TOTAL_REQUESTS", "10"))

    console.rule(f"[bold]Sentinel Benchmark – {scenario}[/bold]")
    console.print(
        f"concurrency={concurrency}  total_requests={total_requests}"
    )

    if scenario not in SCENARIO_REGISTRY:
        console.print(
            f"[red]Unknown scenario '{scenario}'. "
            f"Available: {', '.join(SCENARIO_REGISTRY)}[/red]"
        )
        sys.exit(1)

    # Dynamic import --------------------------------------------------------
    import importlib

    mod = importlib.import_module(SCENARIO_REGISTRY[scenario])

    results: dict = await mod.run(
        concurrency=concurrency,
        total_requests=total_requests,
    )

    _print_results(scenario, results)
    _export_results(scenario, results)


if __name__ == "__main__":
    asyncio.run(main())
