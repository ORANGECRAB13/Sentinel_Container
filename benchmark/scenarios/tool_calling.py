"""Tool-calling accuracy benchmark scenario.

Sends predefined prompts that should trigger specific tools (FAQ,
enrolment, transfer, calendar) and verifies that the correct tool was
invoked.  Measures both accuracy and tool-call latency.
"""

from __future__ import annotations

import asyncio
import os
import time

import httpx

AGENT_URL = os.getenv("AGENT_URL", "http://agent:8081")
INFER_ENDPOINT = f"{AGENT_URL}/infer"

# Each entry: (prompt, expected_tool)
TOOL_PROMPTS: list[tuple[str, str]] = [
    # FAQ
    ("What are your business hours?", "faq"),
    ("How do I reset my password?", "faq"),
    ("What documents do I need to submit a claim?", "faq"),
    ("Where is your nearest branch?", "faq"),
    ("Do you offer funeral cover?", "faq"),
    # Enrolment
    ("I would like to sign up for a new policy.", "enrolment"),
    ("Can you enrol me for the gold plan?", "enrolment"),
    ("I want to register as a new member.", "enrolment"),
    ("Please start the enrolment process for me.", "enrolment"),
    ("How do I enrol my dependants?", "enrolment"),
    # Transfer
    ("Can you transfer me to a human agent?", "transfer"),
    ("I need to speak to a supervisor.", "transfer"),
    ("Please put me through to the claims department.", "transfer"),
    ("Connect me with someone in billing.", "transfer"),
    ("I want to talk to a real person.", "transfer"),
    # Calendar / appointment
    ("I need to book an appointment for next week.", "calendar"),
    ("What times are available on Thursday?", "calendar"),
    ("Can you schedule a callback for tomorrow morning?", "calendar"),
    ("Please cancel my appointment on Friday.", "calendar"),
    ("Reschedule my meeting to Monday at two p.m.", "calendar"),
]


async def _tool_call_request(
    client: httpx.AsyncClient,
    prompt: str,
    expected_tool: str,
) -> dict:
    """Send a prompt and check which tool the agent invokes."""
    payload = {"call_sid": f"bench-tool-{id(prompt)}", "transcript": prompt, "stream": False}

    t_start = time.perf_counter()
    status = "ok"
    correct = False
    actual_tool = "none"

    try:
        resp = await client.post(INFER_ENDPOINT, json=payload, timeout=30.0)
        latency = time.perf_counter() - t_start
        resp.raise_for_status()

        data = resp.json()

        # The agent response is expected to include a "tool" or
        # "tool_calls" field indicating which tool was selected.
        actual_tool = _extract_tool(data)
        correct = _tool_matches(actual_tool, expected_tool)

    except httpx.TimeoutException:
        latency = 30.0
        status = "timeout"
    except Exception as exc:  # noqa: BLE001
        latency = time.perf_counter() - t_start
        status = f"error: {exc}"

    return {
        "latency": latency,
        "status": status,
        "correct": correct,
        "expected_tool": expected_tool,
        "actual_tool": actual_tool,
        "prompt": prompt,
    }


def _extract_tool(response: dict) -> str:
    """Best-effort extraction of the tool name from an agent response."""
    # Direct field
    if "tool" in response:
        return str(response["tool"]).lower()

    # OpenAI-style tool_calls list
    tool_calls = response.get("tool_calls") or response.get("tools") or []
    if isinstance(tool_calls, list) and tool_calls:
        first = tool_calls[0]
        if isinstance(first, dict):
            name = first.get("function", {}).get("name") or first.get("name", "")
            return str(name).lower()

    # Fallback: look for "action" field
    if "action" in response:
        return str(response["action"]).lower()

    return "none"


def _tool_matches(actual: str, expected: str) -> bool:
    """Fuzzy match: the expected tool name should appear in the actual."""
    if not actual or actual == "none":
        return False
    return expected in actual or actual in expected


async def run(
    *,
    concurrency: int = 5,
    total_requests: int = 20,
) -> dict:
    """Entry point called by the benchmark runner.

    Runs up to *total_requests* tool-call prompts with bounded
    concurrency and reports accuracy alongside latency.
    """
    prompts = TOOL_PROMPTS[:total_requests]
    # Cycle if total_requests > len(TOOL_PROMPTS)
    while len(prompts) < total_requests:
        prompts.extend(TOOL_PROMPTS[: total_requests - len(prompts)])

    latencies: list[float] = []
    statuses: list[str] = []
    correct_count = 0
    details: list[dict] = []

    sem = asyncio.Semaphore(concurrency)

    async with httpx.AsyncClient() as client:

        async def _guarded(prompt: str, expected: str) -> dict:
            async with sem:
                return await _tool_call_request(client, prompt, expected)

        tasks = [
            asyncio.create_task(_guarded(p, e)) for p, e in prompts
        ]
        results = await asyncio.gather(*tasks)

    for r in results:
        latencies.append(r["latency"])
        statuses.append(r["status"])
        if r["correct"]:
            correct_count += 1
        details.append(
            {
                "prompt": r["prompt"],
                "expected": r["expected_tool"],
                "actual": r["actual_tool"],
                "correct": r["correct"],
            }
        )

    total = len(prompts)
    successful = sum(1 for s in statuses if s == "ok")
    accuracy = (correct_count / total * 100.0) if total > 0 else 0.0

    return {
        "latencies": latencies,
        "statuses": statuses,
        "total_requests": total,
        "successful": successful,
        "failed": total - successful,
        "accuracy_pct": round(accuracy, 2),
        "correct_count": correct_count,
        "details": details,
    }
