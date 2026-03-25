"""Redis response cache for LLM completions.

Key pattern: llm_cache:{sha256(messages_json)}
TTL: CACHE_TTL env var (default 300 seconds).
"""

from __future__ import annotations

import hashlib
import json
import os

import redis.asyncio as redis

from app.logging_config import logger

CACHE_TTL = int(os.environ.get("CACHE_TTL", "300"))
REDIS_URL = os.environ.get("REDIS_URL", "redis://redis:6379/0")

_pool: redis.Redis | None = None


async def _get_redis() -> redis.Redis:
    global _pool
    if _pool is None:
        _pool = redis.from_url(REDIS_URL, decode_responses=True)
    return _pool


def _cache_key(messages: list[dict[str, str]]) -> str:
    """Deterministic cache key from a message list."""
    serialised = json.dumps(messages, sort_keys=True, ensure_ascii=True)
    digest = hashlib.sha256(serialised.encode()).hexdigest()
    return f"llm_cache:{digest}"


async def get_cached(messages: list[dict[str, str]]) -> str | None:
    """Return cached LLM response for the given messages, or None."""
    r = await _get_redis()
    try:
        return await r.get(_cache_key(messages))
    except redis.RedisError as exc:
        logger.warning("Cache GET failed: %s", exc)
        return None


async def set_cached(messages: list[dict[str, str]], response: str) -> None:
    """Store an LLM response in the cache."""
    r = await _get_redis()
    try:
        await r.set(_cache_key(messages), response, ex=CACHE_TTL)
    except redis.RedisError as exc:
        logger.warning("Cache SET failed: %s", exc)


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.aclose()
        _pool = None
