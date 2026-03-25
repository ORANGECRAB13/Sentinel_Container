"""SSE streaming /infer endpoint for the Sentinel agent.

Accepts an InferRequest, manages session state, streams LLM responses,
handles tool calls (up to 3 iterations), and returns InferEvent SSE messages.
"""

from __future__ import annotations

import json
import re
from typing import AsyncIterator

from fastapi import APIRouter, HTTPException
from sse_starlette.sse import EventSourceResponse

from shared.models import Action, CallSession, InferEvent, InferRequest

from app import cache, session
from app.llm_client import stream_complete, complete, CANNED_TRANSFER_RESPONSE
from app.logging_config import logger
from app.prompt import SYSTEM_PROMPT, TOOL_DEFINITIONS, build_messages_with_system
from app.tools import dispatch

router = APIRouter()

MAX_TOOL_ITERATIONS = 3

# Regex to detect Hermes-2-Pro style tool calls in assistant output
_TOOL_CALL_PATTERN = re.compile(
    r"<tool_call>\s*(\{.*?\})\s*</tool_call>",
    re.DOTALL,
)


def _parse_tool_call(text: str) -> tuple[str, dict] | None:
    """Extract the first tool call from assistant output.

    Returns (tool_name, args_dict) or None.
    """
    match = _TOOL_CALL_PATTERN.search(text)
    if not match:
        return None

    try:
        payload = json.loads(match.group(1))
        name = payload.get("name")
        arguments = payload.get("arguments", {})
        if isinstance(arguments, str):
            arguments = json.loads(arguments)
        if name:
            return name, arguments
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        logger.warning("Failed to parse tool call: %s", exc)

    return None


def _strip_tool_calls(text: str) -> str:
    """Remove <tool_call>...</tool_call> blocks from text."""
    return _TOOL_CALL_PATTERN.sub("", text).strip()


async def _run_inference_loop(
    call_sid: str,
    sess: CallSession,
) -> AsyncIterator[str]:
    """Core inference loop with tool-call handling.

    Yields SSE-formatted event strings (JSON-encoded InferEvent).
    """
    for iteration in range(MAX_TOOL_ITERATIONS + 1):
        messages = build_messages_with_system(sess.messages)

        # Try cache for non-streaming full responses
        cached = await cache.get_cached(messages)
        if cached is not None:
            logger.info("Cache hit for call %s", call_sid)
            event = InferEvent(delta=cached, done=True)
            yield event.model_dump_json()

            sess.messages.append({"role": "assistant", "content": cached})
            await session.save_session(sess)
            return

        # Stream from LLM
        full_response = ""
        async for delta in stream_complete(messages, tools=TOOL_DEFINITIONS):
            full_response += delta
            event = InferEvent(delta=delta, done=False)
            yield event.model_dump_json()

        # Check for tool calls in the accumulated response
        tool_call = _parse_tool_call(full_response)

        if tool_call is None:
            # No tool call — we're done
            # Cache the full response
            await cache.set_cached(messages, full_response)

            sess.messages.append({"role": "assistant", "content": full_response})
            await session.save_session(sess)

            event = InferEvent(delta="", done=True)
            yield event.model_dump_json()
            return

        # Tool call detected
        tool_name, tool_args = tool_call
        logger.info(
            "Tool call detected in iteration %d for call %s: %s",
            iteration,
            call_sid,
            tool_name,
        )

        # Store the assistant message (including tool call)
        sess.messages.append({"role": "assistant", "content": full_response})

        if iteration >= MAX_TOOL_ITERATIONS:
            logger.warning(
                "Max tool iterations (%d) reached for call %s",
                MAX_TOOL_ITERATIONS,
                call_sid,
            )
            # Send final done event without further LLM calls
            sess.messages.append({
                "role": "tool",
                "content": "Maximum tool call depth reached. Please provide a direct answer.",
            })
            await session.save_session(sess)

            event = InferEvent(delta="", done=True)
            yield event.model_dump_json()
            return

        # Execute the tool
        try:
            result = await dispatch(tool_name, call_sid, tool_args)
        except ValueError:
            result = f"Unknown tool: {tool_name}. Please answer directly."
        except Exception as exc:
            logger.error("Tool execution failed: %s", exc)
            result = "The tool encountered an error. Please answer based on your knowledge."

        # Check if result is an Action (e.g., transfer)
        action: Action | None = None
        if isinstance(result, Action):
            action = result
            tool_result_str = f"Action queued: {result.type} to {result.department}. Reason: {result.reason}"
        else:
            tool_result_str = str(result)

        # Append tool result to session
        sess.messages.append({
            "role": "tool",
            "content": tool_result_str,
        })

        if action is not None:
            # For actions like transfer, do one more LLM call to get a goodbye message,
            # then include the action in the final event
            goodbye_messages = build_messages_with_system(sess.messages)
            goodbye = ""
            async for delta in stream_complete(goodbye_messages):
                goodbye += delta
                event = InferEvent(delta=delta, done=False)
                yield event.model_dump_json()

            sess.messages.append({"role": "assistant", "content": goodbye})
            await session.save_session(sess)

            event = InferEvent(delta="", done=True, action=action)
            yield event.model_dump_json()
            return

        # Otherwise loop: the tool result is appended and we re-call the LLM

    # Fallback if we somehow exit the loop
    event = InferEvent(delta="", done=True)
    yield event.model_dump_json()
    await session.save_session(sess)


@router.post("/infer")
async def infer(request: InferRequest) -> EventSourceResponse:
    """SSE streaming inference endpoint.

    Accepts an InferRequest with call_sid, transcript, and stream flag.
    Returns a Server-Sent Events stream of InferEvent JSON objects.
    """
    call_sid = request.call_sid
    logger.info("Infer request for call %s (stream=%s)", call_sid, request.stream)

    # Get or create session
    sess = await session.get_session(call_sid)
    if sess is None:
        sess = CallSession(call_sid=call_sid)
        logger.info("Created new session for call %s", call_sid)

    # Add user message
    sess.messages.append({"role": "user", "content": request.transcript})
    await session.save_session(sess)

    async def event_generator() -> AsyncIterator[dict]:
        """Wrap the inference loop as SSE events."""
        try:
            async for data in _run_inference_loop(call_sid, sess):
                yield {"event": "message", "data": data}
        except Exception as exc:
            logger.error("Inference loop failed for call %s: %s", call_sid, exc)
            error_event = InferEvent(
                delta=CANNED_TRANSFER_RESPONSE,
                done=True,
                action=Action(
                    type="transfer",
                    department="General Enquiries",
                    reason="Inference error — automatic transfer",
                ),
            )
            yield {"event": "message", "data": error_event.model_dump_json()}

    return EventSourceResponse(event_generator())
