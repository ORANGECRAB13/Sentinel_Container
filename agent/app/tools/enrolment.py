"""Stub enrolment status check tool.

In production this would query UNSW's student management system.
Returns mock enrolment data for development and testing.
"""

from __future__ import annotations

import re

from app.logging_config import logger


async def check_enrolment_status(*, student_id: str, call_sid: str = "") -> str:
    """Check a student's enrolment status (stub implementation).

    Args:
        student_id: The student's zID (e.g. z5123456).
        call_sid: Current call session ID.

    Returns:
        A human-readable enrolment status string.
    """
    # Validate zID format
    if not re.match(r"^z\d{7}$", student_id, re.IGNORECASE):
        logger.warning("Invalid student ID format: %s", student_id)
        return (
            f"The student ID '{student_id}' doesn't appear to be a valid zID. "
            "A zID starts with 'z' followed by 7 digits, for example z5123456. "
            "Could you please confirm the correct ID?"
        )

    logger.info("Enrolment status check for %s (call %s)", student_id, call_sid)

    # Mock response — in production, query the student management API
    return (
        f"Enrolment status for {student_id.upper()}:\n"
        f"- Program: Bachelor of Computer Science (3778)\n"
        f"- Term 1 2026: Enrolled in 3 courses (COMP3311, COMP3331, COMP3821)\n"
        f"- Academic standing: Good Standing\n"
        f"- Census date: 15 March 2026\n"
        f"- Outstanding fees: $0.00\n"
        f"- No holds on account."
    )
