"""Action handler for agent-directed call control.

Processes actions returned by the agent service (e.g. call transfers)
and executes them via the Twilio REST API.
"""

from __future__ import annotations

import os

import httpx

from shared.models import Action
from app.logging_config import logger

TWILIO_ACCOUNT_SID = os.environ.get("TWILIO_ACCOUNT_SID", "")
TWILIO_AUTH_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN", "")
TWILIO_API_BASE = os.environ.get(
    "TWILIO_API_BASE", "https://api.twilio.com/2010-04-01"
)

# Mapping of department names to transfer phone numbers / SIP URIs.
# In production this would come from a configuration service.
TRANSFER_DESTINATIONS: dict[str, str] = {
    "billing": os.environ.get("TRANSFER_BILLING", "+15551000001"),
    "support": os.environ.get("TRANSFER_SUPPORT", "+15551000002"),
    "sales": os.environ.get("TRANSFER_SALES", "+15551000003"),
    "default": os.environ.get("TRANSFER_DEFAULT", "+15551000000"),
}


async def handle_action(
    action: Action,
    call_sid: str,
    http_client: httpx.AsyncClient | None = None,
) -> None:
    """Execute a call-control action returned by the agent.

    Args:
        action: The action model from the agent SSE stream.
        call_sid: The Twilio Call SID for the active call.
        http_client: Optional shared httpx client. A temporary one is
            created if not provided.
    """
    logger.info(
        "Handling action",
        extra={
            "action_type": action.type,
            "call_sid": call_sid,
            "department": action.department,
        },
    )

    if action.type == "transfer":
        await _execute_transfer(action, call_sid, http_client)
    elif action.type == "hold":
        logger.info("Hold action received (no-op in current version)", extra={"call_sid": call_sid})
    else:
        logger.warning(
            "Unknown action type",
            extra={"action_type": action.type, "call_sid": call_sid},
        )


async def _execute_transfer(
    action: Action,
    call_sid: str,
    http_client: httpx.AsyncClient | None = None,
) -> None:
    """Transfer the call by updating the Twilio call resource with TwiML.

    Uses the Twilio REST API to redirect the call to a <Dial> TwiML
    that connects to the target department number.
    """
    department = action.department or "default"
    destination = TRANSFER_DESTINATIONS.get(department, TRANSFER_DESTINATIONS["default"])

    twiml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<Response>"
        f"<Say>Transferring you to {department}. Please hold.</Say>"
        f"<Dial>{destination}</Dial>"
        "</Response>"
    )

    url = f"{TWILIO_API_BASE}/Accounts/{TWILIO_ACCOUNT_SID}/Calls/{call_sid}.json"

    should_close = http_client is None
    client = http_client or httpx.AsyncClient()

    try:
        response = await client.post(
            url,
            auth=(TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN),
            data={"Twiml": twiml},
            timeout=10.0,
        )
        response.raise_for_status()
        logger.info(
            "Transfer initiated",
            extra={
                "call_sid": call_sid,
                "department": department,
                "destination": destination,
            },
        )
    except httpx.HTTPStatusError as exc:
        logger.error(
            "Twilio API error during transfer",
            extra={
                "call_sid": call_sid,
                "status_code": exc.response.status_code,
                "response_body": exc.response.text[:500],
            },
        )
        raise
    except httpx.RequestError as exc:
        logger.error(
            "Network error during transfer",
            extra={"call_sid": call_sid, "error": str(exc)},
        )
        raise
    finally:
        if should_close:
            await client.aclose()
