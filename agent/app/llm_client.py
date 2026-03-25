"""SGLang / OpenAI-compatible LLM client with streaming support.

Connects to the local SGLang server via its /v1/chat/completions endpoint.
Supports constrained decoding via the response_format parameter.
On timeout, yields a canned transfer response so the caller is never left hanging.
"""

from __future__ import annotations

import json
import os
from typing import Any, AsyncIterator

import httpx

from app.logging_config import logger

SGLANG_HOST = os.environ.get("SGLANG_HOST", "llm")
SGLANG_PORT = int(os.environ.get("SGLANG_PORT", "8000"))
LLM_TIMEOUT_SECS = float(os.environ.get("LLM_TIMEOUT_SECS", "8"))
LLM_MAX_TOKENS = int(os.environ.get("LLM_MAX_TOKENS", "512"))
LLM_TEMPERATURE = float(os.environ.get("LLM_TEMPERATURE", "0.3"))

BASE_URL = f"http://{SGLANG_HOST}:{SGLANG_PORT}"
COMPLETIONS_URL = f"{BASE_URL}/v1/chat/completions"

CANNED_TRANSFER_RESPONSE = (
    "I apologise, but I'm experiencing a brief technical issue. "
    "Let me transfer you to a staff member who can help right away."
)

CANNED_TRANSFER_TOOL_CALL = json.dumps(
    {
        "name": "transfer_call",
        "arguments": json.dumps(
            {
                "department": "General Enquiries",
                "reason": "LLM timeout — automatic transfer to human agent",
            }
        ),
    }
)

# Reusable client — created lazily to avoid event-loop issues at import time.
_client: httpx.AsyncClient | None = None


async def _get_client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(LLM_TIMEOUT_SECS, connect=5.0))
    return _client


async def check_health() -> bool:
    """Return True if the SGLang server is reachable."""
    try:
        client = await _get_client()
        resp = await client.get(f"{BASE_URL}/health", timeout=3.0)
        return resp.status_code == 200
    except Exception:
        return False


async def complete(
    messages: list[dict[str, str]],
    *,
    tools: list[dict[str, Any]] | None = None,
    stream: bool = False,
    response_format: dict[str, Any] | None = None,
) -> str:
    """Non-streaming completion. Returns the full assistant content string."""
    client = await _get_client()

    payload: dict[str, Any] = {
        "model": "default",
        "messages": messages,
        "max_tokens": LLM_MAX_TOKENS,
        "temperature": LLM_TEMPERATURE,
        "stream": False,
    }
    if tools:
        payload["tools"] = tools
    if response_format:
        payload["response_format"] = response_format

    try:
        resp = await client.post(COMPLETIONS_URL, json=payload)
        resp.raise_for_status()
        data = resp.json()
        choice = data["choices"][0]
        message = choice.get("message", {})
        return message.get("content", "") or ""
    except httpx.TimeoutException:
        logger.warning("LLM non-streaming request timed out after %ss", LLM_TIMEOUT_SECS)
        return CANNED_TRANSFER_RESPONSE
    except Exception as exc:
        logger.error("LLM completion failed: %s", exc)
        return CANNED_TRANSFER_RESPONSE


async def stream_complete(
    messages: list[dict[str, str]],
    *,
    tools: list[dict[str, Any]] | None = None,
    response_format: dict[str, Any] | None = None,
) -> AsyncIterator[str]:
    """Streaming completion. Yields delta-token strings as they arrive.

    On timeout, yields the canned transfer response as a single chunk.
    """
    client = await _get_client()

    payload: dict[str, Any] = {
        "model": "default",
        "messages": messages,
        "max_tokens": LLM_MAX_TOKENS,
        "temperature": LLM_TEMPERATURE,
        "stream": True,
    }
    if tools:
        payload["tools"] = tools
    if response_format:
        payload["response_format"] = response_format

    try:
        async with client.stream("POST", COMPLETIONS_URL, json=payload) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line.startswith("data: "):
                    continue
                data_str = line[len("data: "):]
                if data_str.strip() == "[DONE]":
                    return
                try:
                    chunk = json.loads(data_str)
                    delta = chunk["choices"][0].get("delta", {})
                    content = delta.get("content")
                    if content:
                        yield content
                except (json.JSONDecodeError, KeyError, IndexError):
                    continue
    except httpx.TimeoutException:
        logger.warning("LLM streaming request timed out after %ss", LLM_TIMEOUT_SECS)
        yield CANNED_TRANSFER_RESPONSE
    except Exception as exc:
        logger.error("LLM streaming failed: %s", exc)
        yield CANNED_TRANSFER_RESPONSE


async def close_client() -> None:
    """Gracefully close the HTTP client."""
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None
