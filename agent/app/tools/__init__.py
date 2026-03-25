"""Tool registry for Sentinel agent.

Maps tool names to their async handler functions.
"""

from __future__ import annotations

from typing import Any, Callable, Coroutine

from app.tools.faq import faq_lookup
from app.tools.enrolment import check_enrolment_status
from app.tools.transfer import transfer_call
from app.tools.calendar import book_callback

from app.logging_config import logger

# Registry: tool name -> async handler(call_sid, **kwargs) -> dict | str
TOOLS: dict[str, Callable[..., Coroutine[Any, Any, Any]]] = {
    "faq_lookup": faq_lookup,
    "check_enrolment_status": check_enrolment_status,
    "transfer_call": transfer_call,
    "book_callback": book_callback,
}


async def dispatch(tool_name: str, call_sid: str, args: dict[str, Any]) -> Any:
    """Execute a tool by name with the given arguments.

    Args:
        tool_name: The registered tool name.
        call_sid: Current call session ID (passed to tools that need it).
        args: Tool-specific keyword arguments.

    Returns:
        The tool's return value (string, dict, or Action).

    Raises:
        ValueError: If the tool name is not registered.
    """
    handler = TOOLS.get(tool_name)
    if handler is None:
        logger.warning("Unknown tool requested: %s", tool_name)
        raise ValueError(f"Unknown tool: {tool_name}")

    logger.info("Dispatching tool %s for call %s", tool_name, call_sid)
    try:
        return await handler(call_sid=call_sid, **args)
    except Exception as exc:
        logger.error("Tool %s failed for call %s: %s", tool_name, call_sid, exc)
        raise
