"""Redis-backed session CRUD for call sessions.

Key pattern: session:{call_sid}
TTL: MAX_CALL_DURATION + 300 seconds (buffer for post-call processing).
"""

from __future__ import annotations

import json
import os

import redis.asyncio as redis

from shared.models import CallSession

from app.logging_config import logger

MAX_CALL_DURATION = int(os.environ.get("MAX_CALL_DURATION", "3600"))
SESSION_TTL = MAX_CALL_DURATION + 300

REDIS_URL = os.environ.get("REDIS_URL", "redis://redis:6379/0")

_pool: redis.Redis | None = None


async def _get_redis() -> redis.Redis:
    """Return a shared async Redis connection (lazy-initialised)."""
    global _pool
    if _pool is None:
        _pool = redis.from_url(REDIS_URL, decode_responses=True)
    return _pool


def _key(call_sid: str) -> str:
    return f"session:{call_sid}"


async def get_session(call_sid: str) -> CallSession | None:
    """Retrieve a call session from Redis, or None if it does not exist."""
    r = await _get_redis()
    try:
        raw = await r.get(_key(call_sid))
    except redis.RedisError as exc:
        logger.error("Redis GET failed for session %s: %s", call_sid, exc)
        return None

    if raw is None:
        return None

    try:
        return CallSession.model_validate_json(raw)
    except Exception as exc:
        logger.error("Failed to deserialise session %s: %s", call_sid, exc)
        return None


async def save_session(session: CallSession) -> None:
    """Persist a call session to Redis with TTL."""
    r = await _get_redis()
    try:
        await r.set(
            _key(session.call_sid),
            session.model_dump_json(),
            ex=SESSION_TTL,
        )
    except redis.RedisError as exc:
        logger.error("Redis SET failed for session %s: %s", session.call_sid, exc)
        raise


async def delete_session(call_sid: str) -> None:
    """Remove a call session from Redis."""
    r = await _get_redis()
    try:
        await r.delete(_key(call_sid))
    except redis.RedisError as exc:
        logger.warning("Redis DELETE failed for session %s: %s", call_sid, exc)


async def add_message(call_sid: str, role: str, content: str) -> CallSession:
    """Append a message to an existing session (or create a new one).

    Returns the updated session.
    """
    session = await get_session(call_sid)
    if session is None:
        session = CallSession(call_sid=call_sid)

    session.messages.append({"role": role, "content": content})
    await save_session(session)
    return session


async def close_pool() -> None:
    """Gracefully close the Redis connection pool."""
    global _pool
    if _pool is not None:
        await _pool.aclose()
        _pool = None
