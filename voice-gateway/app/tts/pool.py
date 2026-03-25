"""Warm WebSocket connection pool for ElevenLabs TTS.

Maintains a set of pre-opened WebSocket connections to minimize latency
on the first TTS request of a call. Handles keepalive, reconnection with
exponential backoff, and connection lifecycle management.
"""

from __future__ import annotations

import asyncio
import os
import time

from app.logging_config import logger
from app.tts.elevenlabs import TTSConnection

TTS_POOL_SIZE = int(os.environ.get("TTS_POOL_SIZE", "5"))
TTS_ACQUIRE_TIMEOUT_SECS = float(os.environ.get("TTS_ACQUIRE_TIMEOUT_SECS", "10.0"))
TTS_KEEPALIVE_INTERVAL_SECS = float(os.environ.get("TTS_KEEPALIVE_INTERVAL_SECS", "10.0"))
TTS_MAX_LIFETIME_SECS = float(os.environ.get("TTS_MAX_LIFETIME_SECS", "300.0"))
TTS_RECONNECT_MAX_BACKOFF_SECS = float(os.environ.get("TTS_RECONNECT_MAX_BACKOFF_SECS", "30.0"))
TTS_RECONNECT_BASE_DELAY_SECS = 1.0


class PoolExhaustedError(Exception):
    """Raised when no TTS connection is available within the timeout."""


class TTSPool:
    """Warm pool of ElevenLabs TTS WebSocket connections.

    On startup, opens ``pool_size`` connections and keeps them warm with
    periodic pings. Connections are acquired for use by call handlers and
    returned when done.

    Args:
        pool_size: Number of connections to maintain.
    """

    def __init__(self, pool_size: int = TTS_POOL_SIZE) -> None:
        self._pool_size = pool_size
        self._idle: set[TTSConnection] = set()
        self._active: set[TTSConnection] = set()
        self._lock = asyncio.Lock()
        self._idle_available = asyncio.Event()
        self._keepalive_task: asyncio.Task | None = None
        self._closed = False

        logger.info("TTS pool created", extra={"pool_size": pool_size})

    @property
    def idle_count(self) -> int:
        return len(self._idle)

    @property
    def active_count(self) -> int:
        return len(self._active)

    async def start(self) -> None:
        """Open all connections and start the keepalive background task."""
        logger.info("Starting TTS pool", extra={"pool_size": self._pool_size})

        tasks = [self._create_connection() for _ in range(self._pool_size)]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        for result in results:
            if isinstance(result, TTSConnection):
                self._idle.add(result)
            else:
                logger.error(
                    "Failed to create TTS connection during startup",
                    extra={"error": str(result)},
                )

        if self._idle:
            self._idle_available.set()

        logger.info(
            "TTS pool started",
            extra={
                "connected": len(self._idle),
                "failed": self._pool_size - len(self._idle),
            },
        )

        self._keepalive_task = asyncio.create_task(self._keepalive_loop())

    async def _create_connection(self) -> TTSConnection:
        """Create and connect a single TTS connection."""
        conn = TTSConnection()
        await conn.connect()
        return conn

    async def _reconnect_with_backoff(self) -> TTSConnection | None:
        """Attempt to reconnect with exponential backoff.

        Returns:
            A new TTSConnection if successful, None if all retries fail.
        """
        delay = TTS_RECONNECT_BASE_DELAY_SECS

        while not self._closed:
            try:
                conn = await self._create_connection()
                logger.info("TTS connection re-established after backoff")
                return conn
            except Exception as exc:
                logger.warning(
                    "TTS reconnect attempt failed",
                    extra={"delay_secs": delay, "error": str(exc)},
                )
                await asyncio.sleep(delay)
                delay = min(delay * 2, TTS_RECONNECT_MAX_BACKOFF_SECS)

        return None

    async def acquire(self) -> TTSConnection:
        """Acquire an idle TTS connection.

        Blocks until a connection becomes available or the timeout expires.

        Returns:
            An active TTSConnection moved from idle to active set.

        Raises:
            PoolExhaustedError: If no connection is available within timeout.
        """
        deadline = time.monotonic() + TTS_ACQUIRE_TIMEOUT_SECS

        while True:
            async with self._lock:
                # Check for lifetime-expired connections and replace them
                expired = {
                    c for c in self._idle
                    if (time.monotonic() - c.created_at) > TTS_MAX_LIFETIME_SECS
                }
                for conn in expired:
                    self._idle.discard(conn)
                    asyncio.create_task(self._replace_connection(conn))

                # Try to get a healthy idle connection
                while self._idle:
                    conn = self._idle.pop()
                    if conn.is_alive:
                        self._active.add(conn)
                        if not self._idle:
                            self._idle_available.clear()
                        logger.debug(
                            "TTS connection acquired",
                            extra={
                                "idle": len(self._idle),
                                "active": len(self._active),
                            },
                        )
                        return conn
                    else:
                        # Dead connection — schedule replacement
                        asyncio.create_task(self._replace_connection(conn))

                self._idle_available.clear()

            # Wait for an idle connection to become available
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise PoolExhaustedError(
                    f"No TTS connection available within {TTS_ACQUIRE_TIMEOUT_SECS}s "
                    f"(idle={self.idle_count}, active={self.active_count})"
                )

            try:
                await asyncio.wait_for(
                    self._idle_available.wait(),
                    timeout=remaining,
                )
            except asyncio.TimeoutError:
                raise PoolExhaustedError(
                    f"No TTS connection available within {TTS_ACQUIRE_TIMEOUT_SECS}s "
                    f"(idle={self.idle_count}, active={self.active_count})"
                )

    async def release(self, conn: TTSConnection) -> None:
        """Return a connection to the idle set.

        If the connection is dead or has exceeded its max lifetime,
        it is replaced instead of returned.

        Args:
            conn: The TTSConnection to release.
        """
        async with self._lock:
            self._active.discard(conn)

            lifetime = time.monotonic() - conn.created_at
            if not conn.is_alive or lifetime > TTS_MAX_LIFETIME_SECS:
                logger.info(
                    "Replacing TTS connection on release",
                    extra={"alive": conn.is_alive, "lifetime_secs": round(lifetime, 1)},
                )
                asyncio.create_task(self._replace_connection(conn))
            else:
                self._idle.add(conn)
                self._idle_available.set()

            logger.debug(
                "TTS connection released",
                extra={"idle": len(self._idle), "active": len(self._active)},
            )

    async def _replace_connection(self, old_conn: TTSConnection) -> None:
        """Close an old connection and create a replacement."""
        try:
            await old_conn.close()
        except Exception:
            pass

        if self._closed:
            return

        new_conn = await self._reconnect_with_backoff()
        if new_conn is not None:
            async with self._lock:
                self._idle.add(new_conn)
                self._idle_available.set()

    async def _keepalive_loop(self) -> None:
        """Background task that pings all idle connections periodically."""
        while not self._closed:
            try:
                await asyncio.sleep(TTS_KEEPALIVE_INTERVAL_SECS)

                if self._closed:
                    break

                async with self._lock:
                    idle_snapshot = set(self._idle)

                for conn in idle_snapshot:
                    if self._closed:
                        break
                    try:
                        await conn.ping()
                    except Exception as exc:
                        logger.warning(
                            "TTS keepalive ping failed, replacing connection",
                            extra={"error": str(exc)},
                        )
                        async with self._lock:
                            self._idle.discard(conn)
                            if not self._idle:
                                self._idle_available.clear()
                        asyncio.create_task(self._replace_connection(conn))

            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("Unexpected error in TTS keepalive loop")

    async def close(self) -> None:
        """Shut down the pool: cancel keepalive, close all connections."""
        self._closed = True

        if self._keepalive_task is not None:
            self._keepalive_task.cancel()
            try:
                await self._keepalive_task
            except asyncio.CancelledError:
                pass

        all_conns = self._idle | self._active
        self._idle.clear()
        self._active.clear()

        close_tasks = [conn.close() for conn in all_conns]
        if close_tasks:
            await asyncio.gather(*close_tasks, return_exceptions=True)

        logger.info(
            "TTS pool closed",
            extra={"connections_closed": len(all_conns)},
        )
