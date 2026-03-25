"""Call transfer tool.

Returns an Action that the voice gateway interprets to transfer the call
to the appropriate UNSW department.
"""

from __future__ import annotations

from shared.models import Action

from app.logging_config import logger

# Known departments for validation / fuzzy matching
KNOWN_DEPARTMENTS = {
    "general enquiries",
    "fees office",
    "student finance",
    "it help desk",
    "it service centre",
    "student services",
    "student hub",
    "international student experience",
    "counselling",
    "health service",
    "equitable learning services",
    "graduate research school",
    "accommodation",
    "security",
    "library",
    "arc",
    "careers",
    "admissions",
    "faculty office",
}


async def transfer_call(
    *,
    department: str,
    reason: str,
    call_sid: str = "",
) -> Action:
    """Create a transfer action for the voice gateway.

    Args:
        department: Target department name.
        reason: Brief reason for the transfer.
        call_sid: Current call session ID.

    Returns:
        Action with type="transfer".
    """
    logger.info(
        "Transfer requested for call %s -> %s (reason: %s)",
        call_sid,
        department,
        reason,
    )

    return Action(
        type="transfer",
        department=department,
        reason=reason,
        metadata={"call_sid": call_sid},
    )
