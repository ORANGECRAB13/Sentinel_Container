"""Callback booking tool.

Stores booking data in Redis and returns a confirmation string.
Key pattern: booking:{call_sid}, TTL 86400s (24 hours).
"""

from __future__ import annotations

import os

import redis.asyncio as redis

from shared.models import BookingData

from app.logging_config import logger

REDIS_URL = os.environ.get("REDIS_URL", "redis://redis:6379/0")
BOOKING_TTL = 86400  # 24 hours

_pool: redis.Redis | None = None


async def _get_redis() -> redis.Redis:
    global _pool
    if _pool is None:
        _pool = redis.from_url(REDIS_URL, decode_responses=True)
    return _pool


async def book_callback(
    *,
    name: str,
    reason: str,
    date: str | None = None,
    time: str | None = None,
    call_sid: str = "",
) -> str:
    """Book a callback and store the booking in Redis.

    Args:
        name: Caller's full name.
        reason: Brief description of the callback reason.
        date: Preferred callback date (YYYY-MM-DD), optional.
        time: Preferred callback time (HH:MM), optional.
        call_sid: Current call session ID.

    Returns:
        Human-readable confirmation string.
    """
    booking = BookingData(
        call_sid=call_sid,
        name=name,
        date=date,
        time=time,
        reason=reason,
    )

    r = await _get_redis()
    key = f"booking:{call_sid}"

    try:
        await r.set(key, booking.model_dump_json(), ex=BOOKING_TTL)
        logger.info("Booking stored for call %s: %s", call_sid, key)
    except redis.RedisError as exc:
        logger.error("Failed to store booking for call %s: %s", call_sid, exc)
        return (
            "I've noted your callback request but had trouble saving it to our system. "
            "A team member will follow up. Sorry for the inconvenience."
        )

    # Build confirmation message
    time_info = ""
    if date and time:
        time_info = f" for {date} at {time}"
    elif date:
        time_info = f" for {date}"
    elif time:
        time_info = f" at {time}"

    return (
        f"I've booked a callback for {name}{time_info}. "
        f"A staff member will call you back regarding: {reason}. "
        f"Your booking reference is {call_sid[-8:].upper()}."
    )
